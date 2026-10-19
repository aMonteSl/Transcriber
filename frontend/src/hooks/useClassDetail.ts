/**
 * Detalle de una clase por id.
 *
 * Carga `GET /transcriptions/{id}`. Si la clase tiene un trabajo en curso, se
 * sondea el trabajo (`GET /jobs/{id}`) y, al terminar, se recarga el detalle:
 * la transcripción nueva aparece sin que el usuario tenga que refrescar.
 * `applyDetail` refleja la respuesta de un PATCH o de activar una versión sin
 * volver a pedir el documento entero.
 */

import { useCallback, useEffect, useState } from 'react';

import { config } from '../config/env';
import { describeApiError } from '../services/api';
import { fetchJob } from '../services/jobs';
import { fetchClass } from '../services/transcriptions';
import type { ClassDetail, Job } from '../types/api';
import { isTerminal } from '../types/api';

interface UseClassDetailResult {
  detail: ClassDetail | null;
  /** Trabajo vivo sobre la clase, con su progreso más reciente. */
  job: Job | null;
  loading: boolean;
  error: string | null;
  applyDetail: (detail: ClassDetail) => void;
  reload: () => void;
}

export function useClassDetail(id: string | undefined): UseClassDetailResult {
  const [detail, setDetail] = useState<ClassDetail | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  const reload = useCallback(() => setVersion((value) => value + 1), []);

  useEffect(() => {
    if (!id) {
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    fetchClass(id, controller.signal)
      .then((latest) => {
        setDetail(latest);
        setJob(latest.job);
        setError(null);
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) {
          setError(describeApiError(cause, 'No se pudo cargar la clase.'));
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, [id, version]);

  const jobId = job && !isTerminal(job.status) ? job.id : null;

  useEffect(() => {
    if (!jobId) {
      return;
    }
    const controller = new AbortController();
    let inFlight = false;
    const timer = window.setInterval(async () => {
      if (inFlight) {
        return;
      }
      inFlight = true;
      try {
        const latest = await fetchJob(jobId, controller.signal);
        setJob(latest);
        if (isTerminal(latest.status)) {
          window.clearInterval(timer);
          setVersion((value) => value + 1); // la clase ha cambiado: recargar
        }
      } catch {
        if (!controller.signal.aborted) {
          window.clearInterval(timer);
          setVersion((value) => value + 1);
        }
      } finally {
        inFlight = false;
      }
    }, config.jobPollIntervalMs);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [jobId]);

  const applyDetail = useCallback((next: ClassDetail) => {
    setDetail(next);
    setJob(next.job);
  }, []);

  const current = detail !== null && detail.id === id ? detail : null;
  return {
    detail: current,
    job: current ? job : null,
    loading: id ? loading || (current === null && error === null) : false,
    error: id ? error : 'Falta el identificador de la clase.',
    applyDetail,
    reload,
  };
}
