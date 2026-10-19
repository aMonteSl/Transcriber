/**
 * Zona de arrastrar y soltar con selector de archivo como alternativa.
 *
 * Por defecto acepta grabaciones de clase (es su uso principal), pero todo lo
 * que depende del tipo de archivo —etiqueta, extensiones, validación e icono—
 * se puede sustituir por props: así el limpiador de documentos reutiliza la
 * misma mecánica (arrastrar, teclado, reintentar tras un error) sin copiarla.
 */

import { useCallback, useRef, useState } from 'react';
import type { ComponentType } from 'react';

import { config } from '../config/env';
import { formatBytes } from '../utils/format';
import type { ValidationResult } from '../utils/validation';
import { validateFile } from '../utils/validation';
import { IconUpload, IconWaveform } from './icons';

interface FileDropzoneProps {
  file: File | null;
  disabled?: boolean;
  onSelect: (file: File | null) => void;
  onInvalid: (message: string) => void;
  /** Etiqueta del campo. */
  label?: string;
  /** Texto cuando no hay nada elegido. */
  prompt?: string;
  /** Extensiones admitidas: van al `accept` y a la indicación. */
  extensions?: readonly string[];
  /** Indicación bajo el texto principal. Por defecto, la lista de extensiones. */
  hint?: string;
  /** Validación en cliente (el backend vuelve a validar siempre). */
  validate?: (file: File) => ValidationResult;
  /** Icono que se muestra con un archivo ya elegido. */
  icon?: ComponentType<{ size?: number; className?: string }>;
}

export function FileDropzone({
  file,
  disabled = false,
  onSelect,
  onInvalid,
  label = 'Grabación',
  prompt = 'Arrastra la grabación aquí',
  extensions = config.allowedExtensions,
  hint,
  validate = validateFile,
  icon: FilledIcon = IconWaveform,
}: FileDropzoneProps) {
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const accept = useCallback(
    (candidate: File | undefined) => {
      if (!candidate) {
        return;
      }
      const result = validate(candidate);
      if (!result.valid) {
        onInvalid(result.error ?? 'Archivo no válido.');
        onSelect(null);
        return;
      }
      onSelect(candidate);
    },
    [onInvalid, onSelect, validate],
  );

  const classes = [
    'dropzone',
    dragging ? 'dropzone--active' : '',
    disabled ? 'dropzone--disabled' : '',
    file ? 'dropzone--filled' : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <div className="field">
      <span className="field__label">{label}</span>

      <div
        className={classes}
        role="button"
        tabIndex={0}
        aria-disabled={disabled}
        onClick={() => !disabled && inputRef.current?.click()}
        onKeyDown={(event) => {
          if (!disabled && (event.key === 'Enter' || event.key === ' ')) {
            event.preventDefault();
            inputRef.current?.click();
          }
        }}
        onDragOver={(event) => {
          event.preventDefault();
          if (!disabled) {
            setDragging(true);
          }
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          if (!disabled) {
            accept(event.dataTransfer.files[0]);
          }
        }}
      >
        {file ? (
          <>
            <FilledIcon size={26} className="dropzone__icon" />
            <strong className="dropzone__filename">{file.name}</strong>
            <span className="dropzone__hint">{formatBytes(file.size)} · pulsa para cambiar</span>
          </>
        ) : (
          <>
            <IconUpload size={26} className="dropzone__icon" />
            <strong className="dropzone__filename">{prompt}</strong>
            <span className="dropzone__hint">
              {hint ?? `o haz clic para elegir (${extensions.join(', ')})`}
            </span>
          </>
        )}
      </div>

      <input
        ref={inputRef}
        type="file"
        className="visually-hidden"
        accept={extensions.join(',')}
        disabled={disabled}
        onChange={(event) => {
          accept(event.target.files?.[0]);
          // Permite volver a elegir el mismo archivo tras un error.
          event.target.value = '';
        }}
      />
    </div>
  );
}
