/**
 * Sondea un trabajo (`GET /jobs/{id}`) hasta que llega a un estado terminal.
 *
 * Un único intervalo centralizado (`config.jobPollIntervalMs`), sin solapar
 * peticiones. `initial` evita un parpadeo cuando quien crea el trabajo ya
 * tiene su primera instantánea (la respuesta 202).
 */

import { useEffect, useState } from 'react';

import { config } from '../config/env';
import { fetchJob } from '../services/jobs';
import type { Job } from '../types/api';
import { isTerminal } from '../types/api';

interface UseJobResult {
  job: Job | null;
  error: string | null;
}

export function useJob(jobId: string | null, initial: Job | null = null): UseJobResult {
  const [job, setJob] = useState<Job | null>(initial);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setJob(initial && initial.id === jobId ? initial : null);
    setError(null);
    if (!jobId) {
      return;
    }
    if (initial && initial.id === jobId && isTerminal(initial.status)) {
      return;
    }

    const controller = new AbortController();
    let timer: number | null = null;
    let inFlight = false;

    const poll = async () => {
      if (inFlight) {
        return;
      }
      inFlight = true;
      try {
        const latest = await fetchJob(jobId, controller.signal);
        setJob(latest);
        setError(null);
        if (isTerminal(latest.status) && timer !== null) {
          window.clearInterval(timer);
          timer = null;
        }
      } catch (cause: unknown) {
        if (!controller.signal.aborted) {
          setError(cause instanceof Error ? cause.message : 'Error consultando el trabajo.');
          if (timer !== null) {
            window.clearInterval(timer);
            timer = null;
          }
        }
      } finally {
        inFlight = false;
      }
    };

    timer = window.setInterval(poll, config.jobPollIntervalMs);
    void poll();

    return () => {
      controller.abort();
      if (timer !== null) {
        window.clearInterval(timer);
      }
    };
    // `initial` solo sirve para la primera instantánea; no debe reiniciar el sondeo.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId]);

  return { job, error };
}
