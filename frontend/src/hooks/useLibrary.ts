/**
 * Carga la biblioteca (o la bandeja): clases persistidas + trabajos vivos.
 *
 * Mientras haya trabajos en curso se vuelve a pedir la lista cada pocos
 * segundos: así una clase recién transcrita u operada aparece sola.
 */

import { useCallback, useEffect, useState } from 'react';

import { config } from '../config/env';
import { describeApiError } from '../services/api';
import { fetchLibrary, type LibraryQuery } from '../services/transcriptions';
import type { Job, LibrarySummary } from '../types/api';
import { isTerminal } from '../types/api';

interface UseLibraryResult {
  transcriptions: LibrarySummary[];
  jobs: Job[];
  loading: boolean;
  error: string | null;
  reload: () => void;
}

const LIVE_REFRESH_MS = 4000;

export function useLibrary(query: LibraryQuery = {}): UseLibraryResult {
  const [transcriptions, setTranscriptions] = useState<LibrarySummary[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const subject = query.subject ?? '';
  const inbox = query.inbox ?? false;

  const reload = useCallback(() => {
    setLoading(true);
    setVersion((v) => v + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();

    fetchLibrary(controller.signal, { subject: subject || undefined, inbox })
      .then((result) => {
        setTranscriptions(result.transcriptions);
        setJobs(result.jobs);
        setError(null);
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) {
          setError(describeApiError(cause, 'No se pudo cargar la biblioteca.'));
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => controller.abort();
  }, [version, subject, inbox]);

  const hasLiveJobs =
    jobs.some((job) => !isTerminal(job.status)) ||
    transcriptions.some((item) => item.job_id !== null);

  useEffect(() => {
    if (!hasLiveJobs) {
      return;
    }
    const timer = window.setInterval(
      () => setVersion((v) => v + 1),
      Math.max(LIVE_REFRESH_MS, config.jobPollIntervalMs),
    );
    return () => window.clearInterval(timer);
  }, [hasLiveJobs]);

  return { transcriptions, jobs, loading, error, reload };
}
