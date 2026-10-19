/** Formulario de envío de una clase (estado READY): subir y, si se quiere, transcribir. */

import { useState } from 'react';

import type {
  CreateTranscriptionInput,
  DiarizationRuntime,
  Subject,
  TranscriptionRuntime,
} from '../types/api';
import { EngineInfo } from './EngineInfo';
import { ErrorMessage } from './ErrorMessage';
import { FileDropzone } from './FileDropzone';
import { LanguageSelect } from './LanguageSelect';
import { ModelSelect } from './ModelSelect';
import { SubjectSelector } from './SubjectSelector';
import { IconWaveform } from './icons';

interface TranscribeFormProps {
  /** Asignatura con la que se llega (desde su pagina): viene ya elegida. */
  initialSubject?: string;
  subjects: Subject[];
  subjectsLoading: boolean;
  subjectsError: string | null;
  runtime: TranscriptionRuntime | null;
  diarization: DiarizationRuntime | null;
  runtimeLoading: boolean;
  runtimeError: string | null;
  busy: boolean;
  onSubmit: (input: CreateTranscriptionInput) => void;
}

export function TranscribeForm({
  initialSubject = '',
  subjects,
  subjectsLoading,
  subjectsError,
  runtime,
  diarization,
  runtimeLoading,
  runtimeError,
  busy,
  onSubmit,
}: TranscribeFormProps) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [subject, setSubject] = useState(initialSubject);
  const [lecture, setLecture] = useState('');
  const [professorOnly, setProfessorOnly] = useState(true);
  const [transcribe, setTranscribe] = useState(true);
  const [model, setModel] = useState('');
  const [language, setLanguage] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);

  const diarizationAvailable = diarization?.available ?? false;

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!file) {
      setValidationError('Selecciona primero una grabación.');
      return;
    }
    setValidationError(null);
    onSubmit({
      file,
      title: title.trim() || undefined,
      subject: subject || undefined,
      lecture: lecture.trim() || undefined,
      professorOnly: diarizationAvailable ? professorOnly : false,
      // Fecha de modificación en el equipo: candidata a fecha de la clase.
      fileModified: file.lastModified,
      transcribe,
      model: transcribe && model ? model : null,
      language: transcribe && language ? language : null,
    });
  };

  return (
    <form className="panel" onSubmit={handleSubmit} noValidate>
      <SubjectSelector
        subjects={subjects}
        value={subject}
        loading={subjectsLoading}
        error={subjectsError}
        disabled={busy}
        onChange={setSubject}
      />

      <FileDropzone
        file={file}
        disabled={busy}
        onSelect={(selected) => {
          setFile(selected);
          if (selected) {
            setValidationError(null);
          }
        }}
        onInvalid={setValidationError}
      />

      <div className="field">
        <label className="field__label" htmlFor="title">
          Título <span className="field__optional">(opcional)</span>
        </label>
        <input
          id="title"
          className="field__control"
          type="text"
          placeholder={file ? file.name.replace(/\.[^.]+$/, '') : 'Clase 03 - Introducción a redes neuronales'}
          value={title}
          disabled={busy}
          onChange={(event) => setTitle(event.target.value)}
        />
        <p className="field__hint">Si lo dejas vacío se usa el nombre del archivo.</p>
      </div>

      <div className="field">
        <label className="field__label" htmlFor="lecture">
          Referencia <span className="field__optional">(opcional)</span>
        </label>
        <input
          id="lecture"
          className="field__control"
          type="text"
          placeholder="Tema 4 / Sesión 7"
          value={lecture}
          disabled={busy}
          onChange={(event) => setLecture(event.target.value)}
        />
      </div>

      <div className="field">
        <label className="checkbox">
          <input
            type="checkbox"
            checked={transcribe}
            disabled={busy}
            onChange={(event) => setTranscribe(event.target.checked)}
          />
          <span>
            <span className="checkbox__label">Transcribir al terminar la subida</span>
            <span className="checkbox__hint">
              Si lo desmarcas, la clase se guarda «sin transcribir»: podrás dividirla, unirla o
              transcribirla más tarde desde su página.
            </span>
          </span>
        </label>
      </div>

      {transcribe && (
        <>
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
            subjectLanguages={subjects.find((item) => item.id === subject)?.languages ?? []}
            disabled={busy}
            onChange={setLanguage}
          />

          <div className="field">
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
                  Detecta el hablante dominante y excluye de la transcripción principal las
                  intervenciones de otros hablantes.
                </span>
                {diarization && !diarization.available && (
                  <span className="checkbox__hint checkbox__hint--warning">
                    No disponible: {diarization.detail ?? 'la diarización no está instalada.'} La
                    clase se transcribirá igualmente, sin filtrado de voces.
                  </span>
                )}
              </span>
            </label>
          </div>
        </>
      )}

      <hr className="divider" />

      <EngineInfo runtime={runtime} loading={runtimeLoading} error={runtimeError} model={model || null} />

      <ErrorMessage message={validationError} onDismiss={() => setValidationError(null)} />

      <button type="submit" className="button button--primary" disabled={busy || !file}>
        <IconWaveform size={16} className="button__icon" />
        {busy ? 'Subiendo...' : transcribe ? 'Subir y transcribir' : 'Subir sin transcribir'}
      </button>
    </form>
  );
}
