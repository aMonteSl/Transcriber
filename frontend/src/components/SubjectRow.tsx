/** Fila de una asignatura en la lista de gestión. */

import { Link } from 'react-router-dom';

import type { Subject } from '../types/api';
import { pluralize } from '../utils/format';
import { IconBook, IconEdit, IconLibrary, IconTrash } from './icons';

interface SubjectRowProps {
  subject: Subject;
  onEdit: () => void;
  onDelete: () => void;
}

export function SubjectRow({ subject, onEdit, onDelete }: SubjectRowProps) {
  return (
    <div className="subject-row">
      <div className="subject-row__main">
        <Link to={`/subjects/${encodeURIComponent(subject.id)}`} className="subject-row__name">
          {subject.name}
        </Link>
        {subject.description && <p className="subject-row__description">{subject.description}</p>}
        <div className="card__meta">
          <span className="card__chip">
            <IconLibrary size={14} />
            {pluralize(subject.transcription_count, 'clase')}
          </span>
          <span className="card__chip">
            <IconBook size={14} />
            {pluralize(subject.vocabulary_size, 'término')}
          </span>
          <span className="card__chip mono">{subject.id}</span>
        </div>
      </div>
      <div className="subject-row__actions">
        <button
          type="button"
          className="button button--ghost"
          onClick={onEdit}
          aria-label={`Editar ${subject.name}`}
        >
          <IconEdit size={15} className="button__icon" />
          Editar
        </button>
        <button
          type="button"
          className="button button--quiet-danger"
          onClick={onDelete}
          aria-label={`Eliminar ${subject.name}`}
        >
          <IconTrash size={15} className="button__icon" />
          Eliminar
        </button>
      </div>
    </div>
  );
}
