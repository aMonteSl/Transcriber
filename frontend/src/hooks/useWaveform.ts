/** Forma de onda de una clase (se calcula en el backend la primera vez y se cachea). */

import { useEffect, useState } from 'react';

import { describeApiError } from '../services/api';
import { fetchWaveform } from '../services/transcriptions';
import type { Waveform } from '../types/api';

interface UseWaveformResult {
  waveform: Waveform | null;
  loading: boolean;
  error: string | null;
}

export function useWaveform(recordingId: string | null, enabled = true): UseWaveformResult {
  const [waveform, setWaveform] = useState<Waveform | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setWaveform(null);
    setError(null);
    if (!recordingId || !enabled) {
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    fetchWaveform(recordingId, controller.signal)
      .then((result) => {
        setWaveform(result);
        setError(null);
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) {
          setError(describeApiError(cause, 'No se pudo calcular la forma de onda.'));
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, [recordingId, enabled]);

  return { waveform, loading, error };
}
