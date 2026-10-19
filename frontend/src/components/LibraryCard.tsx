/** Ficha de una clase en la biblioteca (o de una grabación en la bandeja). */

import { Link } from 'react-router-dom';

import type { LibrarySummary } from '../types/api';
import { classDate, recordedAtHint } from '../utils/dates';
import { formatDate, formatDurationLong } from '../utils/format';
import { ORIGIN_LABEL } from '../utils/jobs';
import { languageName } from '../utils/languages';
import { StatusBadge } from './StatusBadge';
import { IconCalendar, IconClock, IconScissors, IconUsers } from './icons';

interface LibraryCardProps {
  item: LibrarySummary;
  subjectName: string | null;
  /** Selección múltiple (bandeja: unir varias). */
  selected?: boolean;
  onToggle?: () => void;
}

function speakersLine(item: LibrarySummary): string | null {
  if (item.transcription_status !== 'transcribed' || item.diarization_status !== 'applied') {
    return null;
  }
  const count = `${item.speaker_count} hablante${item.speaker_count === 1 ? '' : 's'}`;
  return item.dominant_speaker_confident ? `Profesor detectado · ${count}` : count;
}

export function LibraryCard({ item, subjectName, selected, onToggle }: LibraryCardProps) {
  const speakers = speakersLine(item);
  const hint = recordedAtHint(item.recorded_at_source);
  const derived = item.origin !== 'upload';

  return (
    <div className={`card-row${selected ? ' card-row--selected' : ''}`}>
      {onToggle && (
        <label className="card-row__select">
          <input type="checkbox" checked={selected ?? false} onChange={onToggle} aria-label={`Seleccionar ${item.title}`} />
        </label>
      )}
      <Link to={`/transcriptions/${encodeURIComponent(item.id)}`} className="card">
        <div className="card__top">
          <span className="card__subject">
            {item.inbox ? 'Sin clasificar' : (subjectName ?? item.subject ?? 'Sin asignatura')}
          </span>
          <span className="card__badges">
            {item.lecture && <span className="badge">{item.lecture}</span>}
            <StatusBadge status={item.transcription_status} quietWhenDone />
          </span>
        </div>

        <span className="card__title">{item.title}</span>

        <div className="card__meta">
          <span className="card__chip">
            <IconClock size={14} />
            {formatDurationLong(item.duration_seconds)}
          </span>
          <span className="card__chip" title={hint ? `Fecha de la clase ${hint}` : 'Fecha de subida'}>
            <IconCalendar size={14} />
            {formatDate(classDate(item))}
          </span>
          {speakers && (
            <span className={`card__chip${item.dominant_speaker_confident ? ' card__chip--professor' : ''}`}>
              <IconUsers size={14} />
              {speakers}
            </span>
          )}
          {derived && (
            <span className="card__chip" title="Creada con una operación de audio">
              <IconScissors size={14} />
              {ORIGIN_LABEL[item.origin]}
            </span>
          )}
          {item.languages.length > 1 && (
            <span className="card__chip" title={`Varios idiomas: ${item.languages.map(languageName).join(', ')}`}>
              {item.languages.map((code) => code.toUpperCase()).join(' · ')}
            </span>
          )}
          {item.version_count > 1 && (
            <span className="card__chip">{item.version_count} versiones</span>
          )}
        </div>
        {item.last_error && item.transcription_status === 'failed' && (
          <span className="card__error">{item.last_error.message}</span>
        )}
      </Link>
    </div>
  );
}
