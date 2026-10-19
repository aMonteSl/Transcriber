/**
 * Tramos a eliminar de una grabación (recortar).
 *
 * Cada tramo tiene inicio y fin editables a mano, fijables desde la posición
 * del reproductor y arrastrables en la forma de onda. Se valida como en el
 * backend: dentro del audio, sin solapes, con longitud mínima y sin dejar la
 * grabación vacía.
 */

import { formatClock } from '../utils/format';
import { type Range, rangeProblems } from '../utils/ranges';
import { clampTime } from '../utils/timecode';
import { TimecodeField } from './TimecodeField';
import { IconClose, IconPlus } from './icons';

interface RangeEditorProps {
  duration: number;
  ranges: Range[];
  currentTime: number | null;
  minLength: number;
  maxRanges: number;
  disabled?: boolean;
  onChange: (ranges: Range[]) => void;
}

export function RangeEditor({
  duration,
  ranges,
  currentTime,
  minLength,
  maxRanges,
  disabled = false,
  onChange,
}: RangeEditorProps) {
  const problems = rangeProblems(ranges, duration, minLength, maxRanges);

  const update = (index: number, range: Range) => {
    const next = ranges.map((item, position) => (position === index ? range : item));
    onChange(next);
  };

  const remove = (index: number) => onChange(ranges.filter((_, position) => position !== index));

  const addFromCurrent = () => {
    const start = clampTime(currentTime ?? 0, duration);
    const end = clampTime(Math.min(start + 60, duration), duration);
    onChange([...ranges, [start, Math.max(end, Math.min(duration, start + minLength))]]);
  };

  return (
    <div className="cut-list">
      <div className="cut-list__actions">
        <button
          type="button"
          className="button"
          disabled={disabled || ranges.length >= maxRanges}
          onClick={addFromCurrent}
        >
          <IconPlus size={15} className="button__icon" />
          Nuevo tramo desde {currentTime !== null ? formatClock(currentTime) : 'el inicio'}
        </button>
      </div>

      {ranges.length === 0 ? (
        <p className="field__hint">
          Añade un tramo y ajusta su inicio y su fin: escribiendo el tiempo, con los botones «Desde
          aquí» / «Hasta aquí» mientras escuchas, o arrastrando sus bordes en la forma de onda.
        </p>
      ) : (
        <ol className="cut-list__items">
          {ranges.map(([start, end], index) => (
            <li key={index} className="cut-list__item cut-list__item--range">
              <span className="cut-list__label">Quitar {index + 1}</span>
              <TimecodeField
                value={start}
                max={duration}
                disabled={disabled}
                label={`Inicio del tramo ${index + 1}`}
                onCommit={(seconds) => update(index, [seconds, Math.max(seconds, end)])}
              />
              <button
                type="button"
                className="button button--ghost"
                disabled={disabled || currentTime === null}
                onClick={() =>
                  currentTime !== null &&
                  update(index, [clampTime(currentTime, duration), Math.max(currentTime, end)])
                }
                title="Fijar el inicio en la posición actual"
              >
                Desde aquí
              </button>
              <span className="cut-list__parts">→</span>
              <TimecodeField
                value={end}
                max={duration}
                disabled={disabled}
                label={`Fin del tramo ${index + 1}`}
                onCommit={(seconds) => update(index, [Math.min(start, seconds), seconds])}
              />
              <button
                type="button"
                className="button button--ghost"
                disabled={disabled || currentTime === null}
                onClick={() =>
                  currentTime !== null &&
                  update(index, [Math.min(start, currentTime), clampTime(currentTime, duration)])
                }
                title="Fijar el fin en la posición actual"
              >
                Hasta aquí
              </button>
              <span className="cut-list__parts mono">{formatClock(Math.max(0, end - start))}</span>
              <button
                type="button"
                className="button button--ghost"
                disabled={disabled}
                onClick={() => remove(index)}
                aria-label={`Quitar el tramo ${index + 1}`}
              >
                <IconClose size={15} />
              </button>
            </li>
          ))}
        </ol>
      )}

      {problems.length > 0 && ranges.length > 0 && (
        <ul className="cut-list__problems">
          {problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
