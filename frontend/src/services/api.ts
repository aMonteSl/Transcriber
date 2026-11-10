/**
 * Capa HTTP común contra la API.
 *
 * Es el único sitio del frontend que llama a `fetch`. Los servicios de dominio
 * (`subjects.ts`, `transcriptions.ts`, `trash.ts`) se construyen encima de
 * estas funciones.
 */

import { apiUrl } from '../config/env';
import type { ApiErrorBody } from '../types/api';

/** Error de API con el mensaje ya traducido a algo mostrable al usuario. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: string | null;

  constructor(message: string, status: number, code = 'ApiError', detail: string | null = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

function buildUrl(path: string): string {
  return `${apiUrl}${path.startsWith('/') ? path : `/${path}`}`;
}

async function toApiError(response: Response): Promise<ApiError> {
  let body: Partial<ApiErrorBody> | null = null;
  try {
    body = (await response.json()) as Partial<ApiErrorBody>;
  } catch {
    body = null;
  }

  const message = body?.message ?? `Error ${response.status} al llamar a la API.`;
  return new ApiError(message, response.status, body?.error ?? 'HttpError', body?.detail ?? null);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(buildUrl(path), init);
  } catch (cause) {
    throw new ApiError(
      'No se puede contactar con el servidor. Comprueba que el backend esté arrancado.',
      0,
      'NetworkError',
      cause instanceof Error ? cause.message : null,
    );
  }

  if (!response.ok) {
    throw await toApiError(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

/** Un fichero recibido en el cuerpo de la respuesta, con sus cabeceras útiles. */
export interface FileResponse<T> {
  blob: Blob;
  /** Nombre propuesto por el servidor (`Content-Disposition`). */
  filename: string;
  /** Metadatos que viajan en una cabecera JSON percent-encoded, si se piden. */
  meta: T | null;
}

/** Nombre del fichero según `Content-Disposition`, con las tildes intactas. */
function filenameFrom(disposition: string | null, fallback: string): string {
  if (!disposition) {
    return fallback;
  }
  // `filename*=UTF-8''...` (RFC 5987) tiene prioridad sobre el `filename=` ASCII.
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition)?.[1];
  if (encoded) {
    try {
      return decodeURIComponent(encoded);
    } catch {
      // Cabecera mal formada: se sigue con el nombre ASCII.
    }
  }
  return /filename="?([^";]+)"?/i.exec(disposition)?.[1] ?? fallback;
}

/**
 * Descarga de un fichero que el servidor NO guarda.
 *
 * Es el único caso del frontend en el que la respuesta no es JSON: el
 * limpiador de documentos devuelve el fichero en el cuerpo porque no existe en
 * ningún sitio del que descargarlo después. El `fetch` sigue viviendo aquí.
 */
async function requestFile<T>(
  path: string,
  init: RequestInit,
  metaHeader?: string,
): Promise<FileResponse<T>> {
  let response: Response;
  try {
    response = await fetch(buildUrl(path), init);
  } catch (cause) {
    throw new ApiError(
      'No se puede contactar con el servidor. Comprueba que el backend esté arrancado.',
      0,
      'NetworkError',
      cause instanceof Error ? cause.message : null,
    );
  }

  if (!response.ok) {
    throw await toApiError(response);
  }

  let meta: T | null = null;
  const raw = metaHeader ? response.headers.get(metaHeader) : null;
  if (raw) {
    try {
      meta = JSON.parse(decodeURIComponent(raw)) as T;
    } catch {
      meta = null;
    }
  }

  return {
    blob: await response.blob(),
    filename: filenameFrom(response.headers.get('Content-Disposition'), 'documento'),
    meta,
  };
}

/**
 * POST JSON cuya respuesta llega en streaming como NDJSON (un objeto por línea).
 *
 * Lo usa el chat: la respuesta del modelo se pinta según se genera. Los errores
 * previos al stream (404, 503...) llegan como `ApiError`, igual que en `request`.
 * Abortar la señal corta la conexión y el servidor deja de generar.
 */
async function streamJsonLines<T>(
  path: string,
  body: unknown,
  onItem: (item: T) => void,
  signal?: AbortSignal,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(buildUrl(path), jsonInit('POST', body, signal));
  } catch (cause) {
    if (signal?.aborted) {
      throw cause;
    }
    throw new ApiError(
      'No se puede contactar con el servidor. Comprueba que el backend esté arrancado.',
      0,
      'NetworkError',
      cause instanceof Error ? cause.message : null,
    );
  }

  if (!response.ok) {
    throw await toApiError(response);
  }
  if (!response.body) {
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const LINE_BREAK = String.fromCharCode(10);
  let buffer = '';
  const flush = (line: string) => {
    if (line.trim()) {
      onItem(JSON.parse(line) as T);
    }
  };
  for (;;) {
    const { done, value } = await reader.read();
    if (done) {
      break;
    }
    buffer += decoder.decode(value, { stream: true });
    let newline = buffer.indexOf(LINE_BREAK);
    while (newline !== -1) {
      flush(buffer.slice(0, newline));
      buffer = buffer.slice(newline + 1);
      newline = buffer.indexOf(LINE_BREAK);
    }
  }
  flush(buffer + decoder.decode());
}

function jsonInit(method: string, body: unknown, signal?: AbortSignal): RequestInit {
  return {
    method,
    body: JSON.stringify(body),
    headers: { 'Content-Type': 'application/json' },
    signal,
  };
}

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => request<T>(path, { method: 'GET', signal }),

  /** POST sin cuerpo (acciones como "restaurar"). */
  post: <T>(path: string, signal?: AbortSignal) => request<T>(path, { method: 'POST', signal }),

  postForm: <T>(path: string, form: FormData, signal?: AbortSignal) =>
    request<T>(path, { method: 'POST', body: form, signal }),

  /** POST multipart cuya respuesta es un fichero, no JSON (ver `requestFile`). */
  postFormFile: <T>(path: string, form: FormData, metaHeader: string, signal?: AbortSignal) =>
    requestFile<T>(path, { method: 'POST', body: form, signal }, metaHeader),

  postJson: <T>(path: string, body: unknown, signal?: AbortSignal) =>
    request<T>(path, jsonInit('POST', body, signal)),

  patchJson: <T>(path: string, body: unknown, signal?: AbortSignal) =>
    request<T>(path, jsonInit('PATCH', body, signal)),

  /** POST JSON con respuesta en streaming NDJSON (ver `streamJsonLines`). */
  streamJson: streamJsonLines,

  /** `delete` es palabra reservada; un 204 resuelve a `undefined`. */
  remove: <T = void>(path: string, signal?: AbortSignal) =>
    request<T>(path, { method: 'DELETE', signal }),

  /** Devuelve una URL absoluta, útil para descargas directas del navegador. */
  url: buildUrl,
};

/** Mensaje en español para un error de la API, según su código estable. */
export function describeApiError(cause: unknown, fallback: string): string {
  if (!(cause instanceof ApiError)) {
    return cause instanceof Error ? cause.message : fallback;
  }
  switch (cause.code) {
    case 'SUBJECT_ALREADY_EXISTS':
      return 'Ya existe una asignatura con un nombre equivalente.';
    case 'SUBJECT_IN_USE':
      return 'Hay una clase de esta asignatura en proceso. Espera a que termine.';
    case 'SUBJECT_NOT_FOUND':
      return 'Esa asignatura ya no existe.';
    case 'TRANSCRIPTION_NOT_READY':
      return 'La clase todavía se está procesando. Espera a que termine.';
    case 'TRANSCRIPTION_NOT_FOUND':
      return 'Esa clase ya no está en la biblioteca.';
    case 'TRASH_RESTORE_CONFLICT':
      return 'No se puede restaurar: ya existe algo con ese identificador.';
    case 'TRASH_ENTRY_NOT_FOUND':
      return 'Esa entrada ya no está en la papelera.';
    case 'STORAGE_BUSY':
      return 'Un archivo está en uso (¿el reproductor?). Detén la reproducción e inténtalo de nuevo.';
    case 'TRANSCRIPTION_MISSING':
      return 'Esta clase todavía no está transcrita.';
    case 'OPERATION_CONFLICT':
      return 'La clase ya tiene un trabajo en curso. Espera a que termine.';
    case 'AUDIO_EDIT_BUSY':
      return 'Hay demasiadas operaciones de audio en cola. Inténtalo en unos minutos.';
    case 'AUDIO_STREAM_BUSY':
      return 'Hay demasiadas descargas en curso. Inténtalo en unos segundos.';
    case 'INVALID_AUDIO_RANGE':
      return cause.message || 'Los tiempos indicados no son válidos.';
    case 'UNKNOWN_MODEL':
      return 'Ese modelo de Whisper no está disponible en el servidor.';
    case 'UNKNOWN_LANGUAGE':
      return 'Whisper no reconoce ese idioma.';
    case 'VERSION_NOT_FOUND':
      return 'Esa versión ya no existe.';
    case 'AUDIO_PROCESSING_FAILED':
      return cause.message || 'FFmpeg no pudo procesar la grabación.';
    case 'UNSUPPORTED_DOCUMENT':
      return cause.message || 'Ese formato de documento no se puede limpiar.';
    case 'DOCUMENT_TOO_LARGE':
      return cause.message || 'El documento es demasiado grande.';
    case 'DOCUMENT_CORRUPT':
      return 'El documento está dañado o no es del formato que indica su extensión.';
    case 'DOCUMENT_SANITIZE_FAILED':
      return 'No se ha podido limpiar el documento.';
    case 'CHAT_UNAVAILABLE':
      return 'No se puede contactar con Ollama. Comprueba que está arrancado.';
    case 'CHAT_MODEL_MISSING':
      return cause.detail
        ? `El modelo de lenguaje no está descargado. ${cause.detail}`
        : 'El modelo de lenguaje no está descargado en Ollama.';
    case 'CHAT_BUSY':
      return 'Ya se está generando otra respuesta. Espera a que termine.';
    case 'CHAT_FAILED':
      return cause.detail
        ? `El modelo de lenguaje no ha podido responder (${cause.detail}).`
        : 'El modelo de lenguaje no ha podido responder.';
    default:
      return cause.message || fallback;
  }
}
