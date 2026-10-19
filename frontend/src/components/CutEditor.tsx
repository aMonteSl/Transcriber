/**
 * Lista de puntos de corte para dividir una grabación.
 *
 * Cada corte se puede escribir a mano (`hh:mm:ss.fff`), fijar en la posición
 * actual del reproductor o mover desde la forma de onda. La validación es la
 * misma que aplica el backend: dentro del audio y con separación mínima.
 */

import { formatClock } from '../utils/format';
import { cutProblems } from '../utils/ranges';
import { clampTime } from '../utils/timecode';
import { TimecodeField } from './TimecodeField';
import { IconClose, IconPlus } from './icons';

interface CutEditorProps {
  duration: number;
  cuts: number[];
  currentTime: number | null;
  /** Separación mínima entre cortes y con los extremos (segundos). */
  minGap: number;
  maxParts: number;
  disabled?: boolean;
  onChange: (cuts: number[]) => void;
}

export function CutEditor({
  duration,
  cuts,
  currentTime,
  minGap,
  maxParts,
  disabled = false,
  onChange,
}: CutEditorProps) {
  const sorted = cuts.map((time, index) => ({ time, index })).sort((a, b) => a.time - b.time);
  const problems = cutProblems(cuts, duration, minGap, maxParts);

  const update = (index: number, time: number) => {
    const next = [...cuts];
    next[index] = clampTime(time, duration);
    onChange(next);
  };

  const remove = (index: number) => onChange(cuts.filter((_, position) => position !== index));

  const addAt = (time: number) => {
    if (cuts.length + 1 >= maxParts) {
      return;
    }
    onChange([...cuts, clampTime(time, duration)]);
  };

  return (
    <div className="cut-list">
      <div className="cut-list__actions">
        <button
          type="button"
          className="button"
          disabled={disabled || currentTime === null || cuts.length + 1 >= maxParts}
          onClick={() => currentTime !== null && addAt(currentTime)}
        >
          <IconPlus size={15} className="button__icon" />
          Cortar en {currentTime !== null ? formatClock(currentTime) : 'la posición actual'}
        </button>
        <button
          type="button"
          className="button button--ghost"
          disabled={disabled || cuts.length + 1 >= maxParts}
          onClick={() => addAt(duration / 2)}
        >
          Cortar por la mitad
        </button>
      </div>

      {sorted.length === 0 ? (
        <p className="field__hint">
          Todavía no hay cortes. Pulsa «✂» en un segmento de la transcripción, haz doble clic en la
          forma de onda o escribe un tiempo.
        </p>
      ) : (
        <ol className="cut-list__items">
          {sorted.map(({ time, index }, position) => (
            <li key={index} className="cut-list__item">
              <span className="cut-list__label">Corte {position + 1}</span>
              <TimecodeField
                value={time}
                max={duration}
                disabled={disabled}
                label={`Tiempo del corte ${position + 1}`}
                onCommit={(seconds) => update(index, seconds)}
              />
              <span className="cut-list__parts">
                → partes {position + 1} y {position + 2}
              </span>
              <button
                type="button"
                className="button button--ghost"
                disabled={disabled}
                onClick={() => remove(index)}
                aria-label={`Quitar el corte ${position + 1}`}
              >
                <IconClose size={15} />
              </button>
            </li>
          ))}
        </ol>
      )}

      {problems.length > 0 && cuts.length > 0 && (
        <ul className="cut-list__problems">
          {problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
