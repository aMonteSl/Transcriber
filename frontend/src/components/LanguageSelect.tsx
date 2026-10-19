/** Idioma de la transcripción: automático por tramos (varios idiomas) o uno fijo. */

import { useId } from 'react';

import { LANGUAGE_CHOICES, joinLanguages, languageLabel } from '../utils/languages';

interface LanguageSelectProps {
  /** `''` = automático: detecta el idioma de cada tramo. */
  value: string;
  /** Idiomas de la asignatura: la detección automática elige entre ellos. */
  subjectLanguages?: string[];
  disabled?: boolean;
  onChange: (language: string) => void;
}

export function LanguageSelect({
  value,
  subjectLanguages = [],
  disabled = false,
  onChange,
}: LanguageSelectProps) {
  const id = useId();
  const choices = [...new Set([...subjectLanguages, ...LANGUAGE_CHOICES])];

  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>
        Idioma
      </label>
      <select
        id={id}
        className="field__control"
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">Automático: varios idiomas en la misma grabación</option>
        {choices.map((code) => (
          <option key={code} value={code}>
            Solo {languageLabel(code).toLocaleLowerCase('es')}
          </option>
        ))}
      </select>
      <p className="field__hint">
        {value
          ? 'Toda la grabación se transcribe en ese idioma. Lo que se diga en otro idioma puede salir traducido.'
          : `Se detecta el idioma de cada tramo de voz, así que una clase que empieza en un idioma y sigue en otro queda transcrita en los dos${
              subjectLanguages.length > 0
                ? `. La detección elige entre los idiomas de la asignatura: ${joinLanguages(subjectLanguages)}.`
                : '.'
            }`}
      </p>
    </div>
  );
}
