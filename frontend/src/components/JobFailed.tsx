/** Estado de error de un trabajo, con el detalle técnico oculto por defecto. */

import type { Job, JobStage } from '../types/api';
import { jobTitle } from '../utils/jobs';
import { IconAlert } from './icons';

const STAGE_LABEL: Record<JobStage, string> = {
  queued: 'en la cola',
  preparing: 'al preparar el audio',
  diarizing: 'al analizar los hablantes',
  detecting_speaker: 'al detectar la voz principal',
  transcribing: 'al transcribir el audio',
  editing: 'al procesar el audio con FFmpeg',
  postprocessing: 'al revisar el resultado',
  saving: 'al guardar',
  completed: 'al finalizar',
  failed: 'durante el procesamiento',
};

interface JobFailedProps {
  job: Job;
  onReset?: () => void;
  resetLabel?: string;
}

export function JobFailed({ job, onReset, resetLabel = 'Seleccionar otro archivo' }: JobFailedProps) {
  const editing = job.kind === 'audio_edit';
  return (
    <section className="panel panel--error" role="alert">
      <header className="panel__header">
        <h2 className="panel__title">
          {editing ? 'No se pudo completar la operación' : 'No se pudo completar la transcripción'}
        </h2>
        <span className="badge badge--failed">
          <IconAlert size={13} />
          Error
        </span>
      </header>

      <p>
        Se produjo un error {STAGE_LABEL[job.stage]} de <strong>{jobTitle(job)}</strong>.
        {editing ? ' Las grabaciones de origen no se han tocado.' : ' La grabación sigue en la biblioteca: puedes volver a intentarlo.'}
      </p>

      {job.error && (
        <details className="error-detail">
          <summary>Ver detalle</summary>
          <p>{job.error.message}</p>
          <p className="error-detail__code">
            Código: <code>{job.error.code}</code>
          </p>
        </details>
      )}

      {onReset && (
        <button type="button" className="button button--primary" onClick={onReset}>
          {resetLabel}
        </button>
      )}
    </section>
  );
}
