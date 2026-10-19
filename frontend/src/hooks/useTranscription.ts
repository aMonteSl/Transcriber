/**
 * Ciclo de vida de una subida: crear la clase, seguir su transcripción y errores.
 *
 * La subida devuelve la clase (202) con su trabajo, si se pidió transcribir.
 * El progreso se sondea en `/jobs/{id}` con un único intervalo centralizado
 * (`config.jobPollIntervalMs`), sin solapar peticiones y solo hasta llegar a
 * un estado terminal.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { config } from '../config/env';
import { reloadInbox } from './useInbox';
import { reloadSubjects } from './useSubjects';
import { describeApiError } from '../services/api';
import { fetchJob } from '../services/jobs';
import { createTranscription } from '../services/transcriptions';
import type { ClassDetail, CreateTranscriptionInput, Job } from '../types/api';
import { isTerminal } from '../types/api';

interface UseTranscriptionResult {
  /** Clase creada por la subida (ficha), o null antes de subir. */
  recording: ClassDetail | null;
  /** Trabajo de transcripción, si se pidió. */
  job: Job | null;
  /** True mientras se sube el archivo. */
  submitting: boolean;
  /** True mientras el trabajo sigue vivo en el servidor. */
  running: boolean;
  error: string | null;
  submit: (input: CreateTranscriptionInput) => Promise<void>;
  reset: () => void;
}

export function useTranscription(): UseTranscriptionResult {
  const [recording, setRecording] = useState<ClassDetail | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const uploadRef = useRef<AbortController | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);

  useEffect(() => () => uploadRef.current?.abort(), []);

  useEffect(() => {
    if (jobId === null) {
      return;
    }

    const controller = new AbortController();
    let inFlight = false;
    let finished = false;

    const poll = async () => {
      if (inFlight || finished) {
        return;
      }
      inFlight = true;
      try {
        const latest = await fetchJob(jobId, controller.signal);
        setJob(latest);
        if (isTerminal(latest.status)) {
          finished = true;
          window.clearInterval(timer);
          void reloadSubjects();
        }
      } catch (cause: unknown) {
        if (!controller.signal.aborted) {
          setError(describeApiError(cause, 'Error consultando el estado.'));
        }
      } finally {
        inFlight = false;
      }
    };

    const timer = window.setInterval(poll, config.jobPollIntervalMs);
    void poll();

    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [jobId]);

  const submit = useCallback(async (input: CreateTranscriptionInput) => {
    uploadRef.current?.abort();
    const controller = new AbortController();
    uploadRef.current = controller;

    setSubmitting(true);
    setError(null);
    try {
      const created = await createTranscription(input, controller.signal);
      setRecording(created);
      setJob(created.job);
      setJobId(created.job?.id ?? null);
      if (created.inbox) {
        void reloadInbox();
      } else {
        void reloadSubjects();
      }
    } catch (cause: unknown) {
      if (!controller.signal.aborted) {
        setError(describeApiError(cause, 'No se pudo subir la grabación.'));
      }
    } finally {
      setSubmitting(false);
    }
  }, []);

  const reset = useCallback(() => {
    uploadRef.current?.abort();
    setJobId(null);
    setJob(null);
    setRecording(null);
    setError(null);
  }, []);

  const running = job !== null && !isTerminal(job.status);

  return { recording, job, submitting, running, error, submit, reset };
}
