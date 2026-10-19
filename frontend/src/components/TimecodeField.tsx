/**
 * Campo de tiempo editable a mano (`hh:mm:ss.fff`).
 *
 * El valor solo se confirma al salir del campo o pulsar Enter, y solo si es
 * válido y está dentro de `[0, max]`; mientras se escribe no se molesta.
 */

import { useState } from 'react';

import { formatTimecodeMs, parseTimecode } from '../utils/timecode';

interface TimecodeFieldProps {
  value: number;
  max: number;
  disabled?: boolean;
  label: string;
  onCommit: (seconds: number) => void;
}

export function TimecodeField({ value, max, disabled = false, label, onCommit }: TimecodeFieldProps) {
  const [text, setText] = useState(formatTimecodeMs(value));
  const [invalid, setInvalid] = useState(false);
  const [lastValue, setLastValue] = useState(value);

  // Estado derivado: si cambia el valor desde fuera (arrastre en la onda), se
  // refresca el texto durante el render, sin un efecto que encadene renders.
  if (value !== lastValue) {
    setLastValue(value);
    setText(formatTimecodeMs(value));
    setInvalid(false);
  }

  const commit = () => {
    const parsed = parseTimecode(text);
    if (parsed === null || parsed > max + 0.05) {
      setInvalid(true);
      return;
    }
    setInvalid(false);
    const bounded = Math.min(parsed, max);
    setText(formatTimecodeMs(bounded));
    if (Math.abs(bounded - value) > 0.0005) {
      onCommit(bounded);
    }
  };

  return (
    <input
      type="text"
      inputMode="numeric"
      className={`field__control field__control--mono timecode${invalid ? ' timecode--invalid' : ''}`}
      value={text}
      disabled={disabled}
      aria-label={label}
      aria-invalid={invalid}
      spellCheck={false}
      onChange={(event) => setText(event.target.value)}
      onBlur={commit}
      onKeyDown={(event) => {
        if (event.key === 'Enter') {
          event.preventDefault();
          commit();
        }
      }}
    />
  );
}
