/**
 * Sigue un trabajo hasta el final y lo presenta: progreso, resultado o error.
 * Lo usan las páginas de dividir/recortar/unir y el detalle de una clase.
 */

import { useEffect, useRef } from 'react';

import { useJob } from '../hooks/useJob';
import type { Job, TranscriptionRuntime } from '../types/api';
import { isTerminal } from '../types/api';
import { ErrorMessage } from './ErrorMessage';
import { JobCompleted } from './JobCompleted';
import { JobFailed } from './JobFailed';
import { JobProgress } from './JobProgress';

interface JobPanelProps {
  jobId: string | null;
  initial?: Job | null;
  runtime: TranscriptionRuntime | null;
  /** Se llama una vez cuando el trabajo termina (bien o mal). */
  onFinished?: (job: Job) => void;
  onReset?: () => void;
  resetLabel?: string;
}

export function JobPanel({ jobId, initial = null, runtime, onFinished, onReset, resetLabel }: JobPanelProps) {
  const { job, error } = useJob(jobId, initial);
  const notified = useRef<string | null>(null);

  useEffect(() => {
    if (job && isTerminal(job.status) && notified.current !== job.id) {
      notified.current = job.id;
      onFinished?.(job);
    }
  }, [job, onFinished]);

  if (!jobId) {
    return null;
  }
  if (!job) {
    return error ? <ErrorMessage message={error} /> : <div className="skeleton" style={{ height: 120 }} />;
  }
  if (!isTerminal(job.status)) {
    return (
      <>
        <ErrorMessage message={error} />
        <JobProgress job={job} runtime={runtime} />
      </>
    );
  }
  if (job.status === 'completed') {
    return <JobCompleted job={job} onReset={onReset} resetLabel={resetLabel} />;
  }
  return <JobFailed job={job} onReset={onReset} resetLabel={resetLabel} />;
}
