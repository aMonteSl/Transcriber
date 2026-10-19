/** Presentación de hablantes anónimos (nunca nombres reales). */

import type { DiarizationSummary, SpeakerRole, TranscriptionSegment } from '../types/api';

/** `Profesor` para el dominante fiable; `Alumno`/`Hablante 2` para el resto. */
export function speakerLabel(segment: TranscriptionSegment): string | null {
  if (segment.speaker_role === 'professor') {
    return 'Profesor';
  }
  if (segment.speaker === null) {
    return null;
  }
  const match = /(\d+)$/.exec(segment.speaker);
  return match ? `Hablante ${Number(match[1]) + 1}` : segment.speaker;
}

export function roleClass(role: SpeakerRole | null): string {
  if (role === 'professor') {
    return 'speaker--professor';
  }
  if (role === 'other') {
    return 'speaker--other';
  }
  return '';
}

/** Frase corta con el resultado del análisis de hablantes. */
export function describeDiarization(summary: DiarizationSummary | null): string {
  if (!summary) {
    return 'Sin análisis de hablantes';
  }
  switch (summary.status) {
    case 'applied':
      if (summary.dominant_speaker_confident && summary.dominant_speaker) {
        return `Profesor detectado · ${summary.speaker_count} hablante${summary.speaker_count === 1 ? '' : 's'}`;
      }
      return `${summary.speaker_count} hablantes · sin voz claramente dominante`;
    case 'no_speech':
      return 'No se detectó habla';
    case 'unavailable':
      return 'Diarización no disponible';
    case 'failed':
      return 'La diarización falló';
    case 'disabled':
    default:
      return 'Sin análisis de hablantes';
  }
}
