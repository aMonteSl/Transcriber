/** Fecha de una clase: cuándo se dio, no cuándo se subió. */

import type { RecordedAtSource } from '../types/api';

interface Dated {
  recorded_at: string | null;
  created_at: string;
}

/** La fecha que ordena la biblioteca (documentos antiguos: la de subida). */
export function classDate(item: Dated): string {
  return item.recorded_at ?? item.created_at;
}

/** Aclaración del origen de la fecha; null cuando es simplemente la de subida. */
export function recordedAtHint(source: RecordedAtSource | null): string | null {
  switch (source) {
    case 'audio_metadata':
      return 'según los metadatos de la grabación';
    case 'file_modified':
      return 'según la fecha del archivo original';
    default:
      return null;
  }
}
