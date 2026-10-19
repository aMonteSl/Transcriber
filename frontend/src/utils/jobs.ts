/** Presentación de trabajos y de estados de transcripción. */

import type { AudioOperation, Job, JobStage, TranscriptionStatus } from '../types/api';

export const OPERATION_LABEL: Record<AudioOperation, string> = {
  split: 'Dividir',
  trim: 'Recortar',
  merge: 'Unir',
  enhance: 'Mejorar el audio',
};

export const ORIGIN_LABEL: Record<'upload' | AudioOperation, string> = {
  upload: 'Subida',
  split: 'Parte de una división',
  trim: 'Recorte',
  merge: 'Unión',
  enhance: 'Audio mejorado',
};

export const STATUS_LABEL: Record<TranscriptionStatus, string> = {
  untranscribed: 'Sin transcribir',
  processing: 'Procesando',
  failed: 'Error al transcribir',
  transcribed: 'Transcrita',
};

/** Etapas que puede pisar cada tipo de trabajo, en orden. */
export const TRANSCRIBE_STAGES: { stage: JobStage; short: string }[] = [
  { stage: 'preparing', short: 'Preparar' },
  { stage: 'diarizing', short: 'Hablantes' },
  { stage: 'detecting_speaker', short: 'Voz principal' },
  { stage: 'transcribing', short: 'Transcribir' },
  { stage: 'postprocessing', short: 'Revisar' },
  { stage: 'saving', short: 'Guardar' },
];

export const EDIT_STAGES: { stage: JobStage; short: string }[] = [
  { stage: 'preparing', short: 'Preparar' },
  { stage: 'editing', short: 'FFmpeg' },
  { stage: 'postprocessing', short: 'Transcripción' },
  { stage: 'saving', short: 'Guardar' },
];

/** Título del trabajo tal y como lo entiende el usuario. */
export function jobTitle(job: Job): string {
  if (job.kind === 'audio_edit' && job.operation) {
    return `${OPERATION_LABEL[job.operation]} · ${job.title}`;
  }
  return job.title;
}

/** Los ids de trabajo que se han encadenado tras una operación (`transcribe_after`). */
export function followUpJobIds(job: Job): string[] {
  const raw = job.options['transcribe_job_ids'];
  return Array.isArray(raw) ? raw.filter((value): value is string => typeof value === 'string') : [];
}
