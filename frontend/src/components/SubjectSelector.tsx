/** Selector de asignatura. */

import { Link } from 'react-router-dom';

import type { Subject } from '../types/api';

interface SubjectSelectorProps {
  subjects: Subject[];
  value: string;
  loading: boolean;
  error: string | null;
  disabled?: boolean;
  onChange: (subjectId: string) => void;
}

export function SubjectSelector({
  subjects,
  value,
  loading,
  error,
  disabled = false,
  onChange,
}: SubjectSelectorProps) {
  return (
    <div className="field">
      <label className="field__label" htmlFor="subject">
        Asignatura
      </label>

      <select
        id="subject"
        className="field__control"
        value={value}
        disabled={disabled || loading || subjects.length === 0}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">Sin asignatura</option>
        {subjects.map((subject) => (
          <option key={subject.id} value={subject.id}>
            {subject.name} ({subject.vocabulary_size} términos)
          </option>
        ))}
      </select>

      {loading && <p className="field__hint">Cargando asignaturas...</p>}
      {error && <p className="field__hint field__hint--error">{error}</p>}
      {!loading && !error && subjects.length === 0 && (
        <p className="field__hint">
          Todavía no hay asignaturas. <Link to="/subjects">Crea la primera</Link> para agrupar
          las clases y darle vocabulario técnico a la transcripción.
        </p>
      )}
    </div>
  );
}
