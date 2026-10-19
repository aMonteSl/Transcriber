/** Selector del modelo de Whisper (los que ofrece el backend). */

import { useId } from 'react';

interface ModelSelectProps {
  models: string[];
  /** Modelo por defecto del servidor (`WHISPER_MODEL`). */
  defaultModel: string;
  /** Modelo cargado ahora mismo en memoria, si se sabe. */
  loadedModel?: string | null;
  /** `''` = el modelo por defecto. */
  value: string;
  disabled?: boolean;
  onChange: (model: string) => void;
}

export function ModelSelect({
  models,
  defaultModel,
  loadedModel = null,
  value,
  disabled = false,
  onChange,
}: ModelSelectProps) {
  const id = useId();
  const chosen = value || defaultModel;
  const needsDownload = loadedModel !== null && loadedModel !== chosen;

  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>
        Modelo de Whisper
      </label>
      <select
        id={id}
        className="field__control"
        value={value}
        disabled={disabled || models.length === 0}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">Por defecto ({defaultModel})</option>
        {models
          .filter((model) => model !== defaultModel)
          .map((model) => (
            <option key={model} value={model}>
              {model}
            </option>
          ))}
      </select>
      <p className="field__hint">
        Los modelos grandes transcriben mejor y tardan más. Un modelo que no se haya usado antes se
        descarga la primera vez (puede tardar varios minutos).
        {needsDownload ? ` Ahora mismo está cargado «${loadedModel}»: cambiar de modelo lo sustituye.` : ''}
      </p>
    </div>
  );
}
