/**
 * Progreso de un trabajo en curso (transcribir u operar con el audio).
 *
 * El porcentaje, la etapa y los segundos procesados vienen del backend: aquí
 * no hay ninguna animación que finja avanzar.
 */

import type { Job, JobStage, TranscriptionRuntime } from '../types/api';
import { formatTimecode } from '../utils/format';
import { EDIT_STAGES, TRANSCRIBE_STAGES, jobTitle } from '../utils/jobs';
import { EngineInfo } from './EngineInfo';
import { SpeakerSummary } from './SpeakerSummary';

const STAGE_TITLE: Record<JobStage, string> = {
  queued: 'En cola',
  preparing: 'Preparando el audio',
  diarizing: 'Analizando hablantes',
  detecting_speaker: 'Detectando la voz principal',
  transcribing: 'Transcribiendo clase',
  editing: 'Procesando el audio',
  postprocessing: 'Revisando el resultado',
  saving: 'Guardando',
  completed: 'Completado',
  failed: 'Error',
};

const STAGE_DETAIL: Record<JobStage, string> = {
  queued: 'Esperando a que empiece el procesamiento...',
  preparing: 'Comprobando la grabación con FFmpeg...',
  diarizing: 'Identificando quién habla y cuándo...',
  detecting_speaker: 'Calculando el tiempo de habla de cada voz...',
  transcribing: 'Transcribiendo audio...',
  editing: 'FFmpeg está generando las grabaciones nuevas...',
  postprocessing: 'Preparando transcripción y forma de onda...',
  saving: 'Escribiendo los archivos en la biblioteca...',
  completed: 'Completado',
  failed: 'Error',
};

const DIARIZATION_STAGES: readonly JobStage[] = ['diarizing', 'detecting_speaker'];

interface JobProgressProps {
  job: Job;
  runtime: TranscriptionRuntime | null;
}

function stageState(job: Job, stages: { stage: JobStage }[], stage: JobStage, index: number): string {
  const current = stages.findIndex((entry) => entry.stage === job.stage);
  // La diarización puede omitirse (desactivada, sin instalar o fallida).
  const skipped =
    DIARIZATION_STAGES.includes(stage) &&
    job.diarization !== null &&
    job.diarization.status !== 'applied';

  if (skipped) {
    return 'stages__item stages__item--skipped';
  }
  if (current === index) {
    return 'stages__item stages__item--current';
  }
  if (current > index) {
    return 'stages__item stages__item--done';
  }
  return 'stages__item';
}

export function JobProgress({ job, runtime }: JobProgressProps) {
  const percent = Math.round(job.progress);
  const editing = job.kind === 'audio_edit';
  const stages = editing ? EDIT_STAGES : TRANSCRIBE_STAGES;
  const showPosition = !editing && (job.stage === 'transcribing' || job.processed_seconds > 0);

  return (
    <section className="panel" aria-live="polite">
      <header className="panel__header">
        <h2 className="panel__title">{STAGE_TITLE[job.stage]}</h2>
        <span className="badge badge--processing">
          <span className="badge__dot" />
          {percent} %
        </span>
      </header>

      <p className="progress__filename">{jobTitle(job)}</p>

      <div
        className="progress"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        aria-label={STAGE_DETAIL[job.stage]}
      >
        <div className="progress__bar" style={{ width: `${percent}%` }} />
      </div>

      {showPosition && (
        <p className="progress__position">
          {formatTimecode(job.processed_seconds)}
          {job.duration_seconds ? ` / ${formatTimecode(job.duration_seconds)}` : ''}
        </p>
      )}

      <p className="progress__stage">{STAGE_DETAIL[job.stage]}</p>

      <ol className="stages">
        {stages.map(({ stage, short }, index) => (
          <li key={stage} className={stageState(job, stages, stage, index)}>
            {short}
          </li>
        ))}
      </ol>

      {job.diarization && job.diarization.status === 'applied' && (
        <SpeakerSummary summary={job.diarization} compact />
      )}

      {!editing && <EngineInfo runtime={runtime} loading={false} error={null} compact model={job.model} />}
    </section>
  );
}
