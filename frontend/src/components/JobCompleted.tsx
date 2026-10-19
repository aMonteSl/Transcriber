/** Resumen de un trabajo terminado: la clase transcrita o los productos creados. */

import { Link } from 'react-router-dom';

import { exportUrl } from '../services/transcriptions';
import type { ExportFormat, Job } from '../types/api';
import { formatTimecode } from '../utils/format';
import { OPERATION_LABEL, followUpJobIds } from '../utils/jobs';
import { SpeakerSummary } from './SpeakerSummary';
import { IconCheck, IconDownload, IconLibrary } from './icons';

const EXPORTS: { format: ExportFormat; label: string }[] = [
  { format: 'md', label: 'Markdown' },
  { format: 'txt', label: 'TXT' },
  { format: 'json', label: 'JSON' },
];

interface JobCompletedProps {
  job: Job;
  onReset?: () => void;
  resetLabel?: string;
}

interface ProductOption {
  title?: string;
  subject?: string | null;
}

function productTitles(job: Job): string[] {
  const raw = job.options['products'];
  if (!Array.isArray(raw)) {
    return job.product_ids.map((_, index) => `Producto ${index + 1}`);
  }
  return job.product_ids.map((_, index) => {
    const option = raw[index] as ProductOption | undefined;
    return option?.title ?? `Producto ${index + 1}`;
  });
}

export function JobCompleted({ job, onReset, resetLabel = 'Transcribir otra clase' }: JobCompletedProps) {
  if (job.kind === 'audio_edit') {
    const titles = productTitles(job);
    const followUps = followUpJobIds(job);
    const inbox = job.options['inbox'] === true;
    return (
      <section className="panel" aria-live="polite">
        <header className="panel__header">
          <h2 className="panel__title">
            {job.operation ? OPERATION_LABEL[job.operation] : 'Operación'}: completado
          </h2>
          <span className="badge badge--completed">
            <IconCheck size={13} />
            100 %
          </span>
        </header>
        <p className="progress__filename">
          {job.product_ids.length === 1
            ? 'Se ha creado una grabación nueva'
            : `Se han creado ${job.product_ids.length} grabaciones nuevas`}
          {inbox ? ' en «Grabaciones sin clasificar».' : ' en la biblioteca.'}
          {followUps.length > 0 ? ' Sus transcripciones se están generando una detrás de otra.' : ''}
        </p>
        <ul className="product-links">
          {job.product_ids.map((productId, index) => (
            <li key={productId}>
              <Link to={`/transcriptions/${encodeURIComponent(productId)}`} className="button button--link">
                <IconLibrary size={14} className="button__icon" />
                {titles[index] ?? productId}
              </Link>
            </li>
          ))}
        </ul>
        {onReset && (
          <button type="button" className="button button--ghost" onClick={onReset}>
            {resetLabel}
          </button>
        )}
      </section>
    );
  }

  const { transcription } = job;
  const classId = job.target_id ?? job.id;

  return (
    <section className="panel" aria-live="polite">
      <header className="panel__header">
        <h2 className="panel__title">Transcripción completada</h2>
        <span className="badge badge--completed">
          <IconCheck size={13} />
          100 %
        </span>
      </header>

      <p className="progress__filename">{job.title}</p>

      <dl className="details">
        <div>
          <dt>Duración clase</dt>
          <dd className="mono">{formatTimecode(job.duration_seconds ?? 0)}</dd>
        </div>
        <div>
          <dt>Procesamiento</dt>
          <dd className="mono">{formatTimecode(job.processing_seconds ?? 0)}</dd>
        </div>
        {transcription && (
          <div>
            <dt>Modelo</dt>
            <dd>
              {transcription.processing.model} · {transcription.processing.resolved_device}
            </dd>
          </div>
        )}
      </dl>

      <SpeakerSummary summary={job.diarization ?? transcription?.diarization ?? null} />

      <hr className="divider" />

      <div className="export">
        <Link to={`/transcriptions/${encodeURIComponent(classId)}`} className="button button--primary">
          <IconLibrary size={16} className="button__icon" />
          Abrir en la biblioteca
        </Link>
        {EXPORTS.map(({ format, label }) => (
          <a key={format} className="button button--link" href={exportUrl(classId, format)}>
            <IconDownload size={14} className="button__icon" />
            {label}
          </a>
        ))}
      </div>

      {onReset && (
        <button type="button" className="button button--ghost" onClick={onReset}>
          {resetLabel}
        </button>
      )}
    </section>
  );
}
