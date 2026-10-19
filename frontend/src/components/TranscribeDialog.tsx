/** Transcribir (o volver a transcribir) una clase: modelo, idioma y voz principal. */

import { useState } from 'react';

import type { ClassDetail, DiarizationRuntime, TranscriptionRuntime } from '../types/api';
import { ErrorMessage } from './ErrorMessage';
import { LanguageSelect } from './LanguageSelect';
import { Modal } from './Modal';
import { ModelSelect } from './ModelSelect';

export interface TranscribeValues {
  model: string | null;
  professorOnly: boolean;
  /** null = automático (varios idiomas). */
  language: string | null;
}

interface TranscribeDialogProps {
  open: boolean;
  detail: ClassDetail;
  runtime: TranscriptionRuntime | null;
  diarization: DiarizationRuntime | null;
  /** Idiomas de la asignatura de la clase (la detección elige entre ellos). */
  subjectLanguages?: string[];
  busy: boolean;
  error: string | null;
  onSubmit: (values: TranscribeValues) => void;
  onCancel: () => void;
}

export function TranscribeDialog({
  open,
  detail,
  runtime,
  diarization,
  subjectLanguages = [],
  busy,
  error,
  onSubmit,
  onCancel,
}: TranscribeDialogProps) {
  const [model, setModel] = useState('');
  const [language, setLanguage] = useState('');
  const [professorOnly, setProfessorOnly] = useState(detail.professor_only);
  const again = detail.transcription_status === 'transcribed';
  const diarizationAvailable = diarization?.available ?? false;

  return (
    <Modal open={open} title={again ? 'Volver a transcribir' : 'Transcribir la clase'} busy={busy} onClose={onCancel}>
      <form
        className="form"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit({
            model: model || null,
            professorOnly: diarizationAvailable && professorOnly,
            language: language || null,
          });
        }}
      >
        <p className="dialog__text">
          {again
            ? 'Se genera una versión nueva de la transcripción; la actual se conserva y podrás volver a ella.'
            : 'La grabación se transcribe en segundo plano; puedes seguir usando la aplicación.'}
        </p>

        <ModelSelect
          models={runtime?.available_models ?? []}
          defaultModel={runtime?.model ?? 'large-v3'}
          loadedModel={runtime?.loaded_model ?? null}
          value={model}
          disabled={busy}
          onChange={setModel}
        />

        <LanguageSelect
          value={language}
          subjectLanguages={subjectLanguages}
          disabled={busy}
          onChange={setLanguage}
        />

        <label className={`checkbox${diarizationAvailable ? '' : ' checkbox--disabled'}`}>
          <input
            type="checkbox"
            checked={diarizationAvailable && professorOnly}
            disabled={busy || !diarizationAvailable}
            onChange={(event) => setProfessorOnly(event.target.checked)}
          />
          <span>
            <span className="checkbox__label">Priorizar únicamente la voz principal</span>
            <span className="checkbox__hint">
              Detecta al profesor y separa las intervenciones de otros hablantes.
              {diarization && !diarization.available
                ? ` No disponible: ${diarization.detail ?? 'la diarización no está instalada.'}`
                : ''}
            </span>
          </span>
        </label>

        <ErrorMessage message={error} />

        <div className="dialog__actions">
          <button type="button" className="button" onClick={onCancel} disabled={busy}>
            Cancelar
          </button>
          <button type="submit" className="button button--primary" disabled={busy}>
            {busy ? 'Enviando...' : again ? 'Transcribir de nuevo' : 'Transcribir'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
