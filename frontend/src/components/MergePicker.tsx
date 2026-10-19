/**
 * Elegir y ordenar las grabaciones a unir (biblioteca + bandeja).
 */

import type { LibrarySummary } from '../types/api';
import { formatDate, formatDurationLong } from '../utils/format';
import { classDate } from '../utils/dates';
import { StatusBadge } from './StatusBadge';

interface MergePickerProps {
  candidates: LibrarySummary[];
  selected: string[];
  max: number;
  disabled?: boolean;
  subjectName: (subjectId: string | null) => string | null;
  onChange: (selected: string[]) => void;
}

export function MergePicker({
  candidates,
  selected,
  max,
  disabled = false,
  subjectName,
  onChange,
}: MergePickerProps) {
  const byId = new Map(candidates.map((item) => [item.id, item]));
  const chosen = selected.map((id) => byId.get(id)).filter((item): item is LibrarySummary => !!item);

  const toggle = (id: string) => {
    if (selected.includes(id)) {
      onChange(selected.filter((value) => value !== id));
    } else if (selected.length < max) {
      onChange([...selected, id]);
    }
  };

  const move = (index: number, direction: -1 | 1) => {
    const target = index + direction;
    if (target < 0 || target >= selected.length) {
      return;
    }
    const next = [...selected];
    const [item] = next.splice(index, 1);
    if (item !== undefined) {
      next.splice(target, 0, item);
      onChange(next);
    }
  };

  const total = chosen.reduce((sum, item) => sum + item.duration_seconds, 0);

  return (
    <div className="merge">
      <section className="panel">
        <header className="panel__header">
          <h2 className="panel__title">Orden de la unión</h2>
          <span className="panel__subtitle">
            {chosen.length === 0
              ? 'Elige al menos dos grabaciones.'
              : `${chosen.length} grabaciones · ${formatDurationLong(total)} en total`}
          </span>
        </header>
        {chosen.length === 0 ? (
          <p className="field__hint">Marca las grabaciones en la lista de abajo.</p>
        ) : (
          <ol className="merge__order">
            {chosen.map((item, index) => (
              <li key={item.id} className="merge__row">
                <span className="merge__position mono">{index + 1}</span>
                <span className="merge__title">
                  {item.title}
                  <span className="merge__meta">
                    {subjectName(item.subject) ?? (item.inbox ? 'Sin clasificar' : 'Sin asignatura')} ·{' '}
                    {formatDurationLong(item.duration_seconds)}
                  </span>
                </span>
                <div className="merge__actions">
                  <button
                    type="button"
                    className="button button--ghost"
                    disabled={disabled || index === 0}
                    onClick={() => move(index, -1)}
                    aria-label="Subir"
                  >
                    ↑
                  </button>
                  <button
                    type="button"
                    className="button button--ghost"
                    disabled={disabled || index === chosen.length - 1}
                    onClick={() => move(index, 1)}
                    aria-label="Bajar"
                  >
                    ↓
                  </button>
                  <button
                    type="button"
                    className="button button--ghost"
                    disabled={disabled}
                    onClick={() => toggle(item.id)}
                  >
                    Quitar
                  </button>
                </div>
              </li>
            ))}
          </ol>
        )}
      </section>

      <section className="panel">
        <header className="panel__header">
          <h2 className="panel__title">Grabaciones disponibles</h2>
          <span className="panel__subtitle">Hasta {max}. Solo las que conservan su audio.</span>
        </header>
        {candidates.length === 0 ? (
          <p className="field__hint">No hay grabaciones que unir.</p>
        ) : (
          <ul className="merge__candidates">
            {candidates.map((item) => {
              const checked = selected.includes(item.id);
              return (
                <li key={item.id}>
                  <label className={`checkbox${checked ? ' checkbox--checked' : ''}`}>
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={disabled || (!checked && selected.length >= max)}
                      onChange={() => toggle(item.id)}
                    />
                    <span>
                      <span className="checkbox__label">{item.title}</span>
                      <span className="checkbox__hint">
                        {subjectName(item.subject) ?? (item.inbox ? 'Sin clasificar' : 'Sin asignatura')} ·{' '}
                        {formatDurationLong(item.duration_seconds)} · {formatDate(classDate(item))}{' '}
                        <StatusBadge status={item.transcription_status} quietWhenDone />
                      </span>
                    </span>
                  </label>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
