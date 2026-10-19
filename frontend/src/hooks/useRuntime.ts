/** Carga el runtime de transcripción (modelo, dispositivo, GPU) del backend. */

import { useEffect, useState } from 'react';

import { fetchHealth } from '../services/health';
import type { HealthResponse } from '../types/api';

interface UseRuntimeResult {
  health: HealthResponse | null;
  loading: boolean;
  error: string | null;
}

/**
 * Se consulta una vez al montar: el hardware no cambia mientras el backend
 * vive, así que no tiene sentido sondearlo.
 */
export function useRuntime(): UseRuntimeResult {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();

    fetchHealth(controller.signal)
      .then((result) => {
        setHealth(result);
        setError(null);
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setError(cause instanceof Error ? cause.message : 'No se pudo consultar el backend.');
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => controller.abort();
  }, []);

  return { health, loading, error };
}
