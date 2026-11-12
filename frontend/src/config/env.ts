/**
 * Configuración del frontend.
 *
 * Ningún componente debe leer `import.meta.env` directamente ni contener
 * URLs del backend: todo pasa por aquí.
 */

const DEFAULT_API_BASE_URL = 'http://localhost:8000';

function readString(value: string | undefined, fallback: string): string {
  const trimmed = value?.trim();
  return trimmed ? trimmed.replace(/\/+$/, '') : fallback;
}

function readNumber(value: string | undefined, fallback: number): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

export const config = {
  /** URL base del backend FastAPI (VITE_API_BASE_URL). */
  apiBaseUrl: readString(import.meta.env.VITE_API_BASE_URL, DEFAULT_API_BASE_URL),
  /** Prefijo de la API versionada. */
  apiPrefix: readString(import.meta.env.VITE_API_PREFIX, '/api/v1'),
  /** Extensiones aceptadas; debe coincidir con ALLOWED_EXTENSIONS del backend. */
  allowedExtensions: ['.mp3', '.wav', '.m4a', '.mp4', '.ogg'] as const,
  /** Tamaño máximo de subida en MB; debe coincidir con MAX_UPLOAD_SIZE_MB. */
  maxUploadSizeMb: readNumber(import.meta.env.VITE_MAX_UPLOAD_SIZE_MB, 2048),
  /**
   * Cada cuántos ms se consulta el estado de una transcripción en curso.
   * Un único intervalo centralizado: el sondeo se para solo al llegar a un
   * estado terminal (ver `useTranscription`).
   */
  jobPollIntervalMs: readNumber(import.meta.env.VITE_JOB_POLL_INTERVAL_MS, 1500),
} as const;

export const apiUrl = `${config.apiBaseUrl}${config.apiPrefix}`;
