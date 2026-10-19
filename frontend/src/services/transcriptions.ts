/** Servicio de clases (grabaciones + transcripciones) y biblioteca. */

import { api } from './api';
import type {
  ClassDetail,
  CreateTranscriptionInput,
  DownloadFormat,
  ExportFormat,
  Job,
  LibraryListResponse,
  TranscribeInput,
  TranscriptView,
  TranscriptionUpdateInput,
  TrashEntry,
  Version,
  VersionListResponse,
  Waveform,
} from '../types/api';

/** Sube la grabación: crea la clase y, si se pide, encola su transcripción (202). */
export async function createTranscription(
  input: CreateTranscriptionInput,
  signal?: AbortSignal,
): Promise<ClassDetail> {
  const form = new FormData();
  form.append('file', input.file);
  if (input.title) {
    form.append('title', input.title);
  }
  if (input.subject) {
    form.append('subject', input.subject);
  }
  if (input.lecture) {
    form.append('lecture', input.lecture);
  }
  if (input.professorOnly !== undefined) {
    form.append('professor_only', input.professorOnly ? 'true' : 'false');
  }
  if (input.fileModified !== undefined && Number.isFinite(input.fileModified)) {
    // Pista para la fecha de la clase; el backend la ignora si es implausible.
    form.append('file_modified', String(Math.round(input.fileModified)));
  }
  if (input.transcribe !== undefined) {
    form.append('transcribe', input.transcribe ? 'true' : 'false');
  }
  if (input.inbox) {
    form.append('inbox', 'true');
  }
  if (input.model) {
    form.append('model', input.model);
  }
  if (input.language) {
    form.append('language', input.language);
  }

  return api.postForm<ClassDetail>('/transcriptions', form, signal);
}

/** Detalle de una clase: ficha, estado, transcripción activa, versiones y trabajo. */
export function fetchClass(recordingId: string, signal?: AbortSignal): Promise<ClassDetail> {
  return api.get<ClassDetail>(`/transcriptions/${encodeURIComponent(recordingId)}`, signal);
}

export interface LibraryQuery {
  /** Solo las clases (y trabajos) de esta asignatura. */
  subject?: string;
  /** Solo la bandeja «Grabaciones sin clasificar». */
  inbox?: boolean;
}

/** Biblioteca (clases persistidas, más reciente primero) más trabajos vivos. */
export function fetchLibrary(
  signal?: AbortSignal,
  query: LibraryQuery = {},
): Promise<LibraryListResponse> {
  const params = new URLSearchParams();
  if (query.subject) {
    params.set('subject', query.subject);
  }
  if (query.inbox) {
    params.set('inbox', 'true');
  }
  const suffix = params.toString();
  return api.get<LibraryListResponse>(
    suffix ? `/transcriptions?${suffix}` : '/transcriptions',
    signal,
  );
}

/** Cambia título, asignatura, referencia o bandeja. Devuelve la clase actualizada. */
export function updateTranscription(
  recordingId: string,
  input: TranscriptionUpdateInput,
  signal?: AbortSignal,
): Promise<ClassDetail> {
  return api.patchJson<ClassDetail>(
    `/transcriptions/${encodeURIComponent(recordingId)}`,
    input,
    signal,
  );
}

/** Envía la clase a la papelera (recuperable desde Ajustes). */
export function deleteTranscription(recordingId: string, signal?: AbortSignal): Promise<TrashEntry> {
  return api.remove<TrashEntry>(`/transcriptions/${encodeURIComponent(recordingId)}`, signal);
}

/** Encola una transcripción (o una nueva versión) de la clase. */
export function transcribeRecording(
  recordingId: string,
  input: TranscribeInput = {},
  signal?: AbortSignal,
): Promise<Job> {
  return api.postJson<Job>(
    `/transcriptions/${encodeURIComponent(recordingId)}/transcribe`,
    {
      model: input.model ?? null,
      professor_only: input.professorOnly ?? null,
      language: input.language ?? null,
    },
    signal,
  );
}

export async function fetchVersions(recordingId: string, signal?: AbortSignal): Promise<Version[]> {
  const response = await api.get<VersionListResponse>(
    `/transcriptions/${encodeURIComponent(recordingId)}/versions`,
    signal,
  );
  return response.versions;
}

/** Hace activa una versión guardada; devuelve la clase con la transcripción cambiada. */
export function activateVersion(
  recordingId: string,
  versionId: string,
  signal?: AbortSignal,
): Promise<ClassDetail> {
  return api.post<ClassDetail>(
    `/transcriptions/${encodeURIComponent(recordingId)}/versions/${encodeURIComponent(versionId)}/activate`,
    signal,
  );
}

export function fetchWaveform(recordingId: string, signal?: AbortSignal): Promise<Waveform> {
  return api.get<Waveform>(`/transcriptions/${encodeURIComponent(recordingId)}/waveform`, signal);
}

/** URL de descarga de la transcripción en el formato y la vista indicados. */
export function exportUrl(
  recordingId: string,
  format: ExportFormat,
  view?: TranscriptView,
): string {
  const params = new URLSearchParams({ format });
  if (view && view !== 'primary') {
    params.set('view', view);
  }
  return api.url(`/transcriptions/${encodeURIComponent(recordingId)}/export?${params.toString()}`);
}

/** URL de la grabación original (soporta seek mediante HTTP Range). */
export function audioUrl(recordingId: string, download = false): string {
  const suffix = download ? '?download=1' : '';
  return api.url(`/transcriptions/${encodeURIComponent(recordingId)}/audio${suffix}`);
}

/** URL de la grabación convertida al vuelo (mp3, wav, ogg o m4a). */
export function downloadUrl(recordingId: string, format: DownloadFormat, bitrate?: string): string {
  const params = new URLSearchParams({ format });
  if (bitrate) {
    params.set('bitrate', bitrate);
  }
  return api.url(
    `/transcriptions/${encodeURIComponent(recordingId)}/download?${params.toString()}`,
  );
}
