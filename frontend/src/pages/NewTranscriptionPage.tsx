/**
 * Nueva clase: subir una grabación y, si se quiere, seguir su transcripción.
 *
 * Estados excluyentes: READY (formulario), PROCESSING (progreso real),
 * COMPLETED (acceso a la biblioteca), FAILED (error con detalle plegado) y
 * SAVED (subida sin transcribir).
 */

import { Link, useSearchParams } from 'react-router-dom';

import { ErrorMessage } from '../components/ErrorMessage';
import { JobCompleted } from '../components/JobCompleted';
import { JobFailed } from '../components/JobFailed';
import { JobProgress } from '../components/JobProgress';
import { TranscribeForm } from '../components/TranscribeForm';
import { IconCheck, IconLibrary } from '../components/icons';
import { useRuntime } from '../hooks/useRuntime';
import { subjectName, useSubjects } from '../hooks/useSubjects';
import { useTranscription } from '../hooks/useTranscription';

export function NewTranscriptionPage() {
  const { subjects, loading: subjectsLoading, error: subjectsError } = useSubjects();
  // Se llega aqui desde una asignatura (`/new?subject=scom`): la clase nueva
  // ya viene marcada con ella, que es de donde venia el usuario.
  const [params] = useSearchParams();
  const initialSubject = params.get('subject') ?? '';
  const { health, loading: runtimeLoading, error: runtimeError } = useRuntime();
  const { recording, job, submitting, running, error, submit, reset } = useTranscription();

  const runtime = health?.transcription ?? null;
  const diarization = health?.diarization ?? null;

  return (
    <div className="page page--narrow">
      <header className="page__header">
        <h1 className="page__title">Nueva clase</h1>
        <p className="page__subtitle">
          {initialSubject
            ? `Sube la grabación de una clase de ${subjectName(subjects, initialSubject) ?? initialSubject}: se guardará en esa asignatura.`
            : 'Sube la grabación de una clase para transcribirla y guardarla en la biblioteca.'}
        </p>
      </header>

      {health && !health.ffmpeg.available && (
        <ErrorMessage message="FFmpeg no está disponible en el servidor: no se podrá procesar audio." />
      )}

      {recording === null && (
        <TranscribeForm
          initialSubject={initialSubject}
          subjects={subjects}
          subjectsLoading={subjectsLoading}
          subjectsError={subjectsError}
          runtime={runtime}
          diarization={diarization}
          runtimeLoading={runtimeLoading}
          runtimeError={runtimeError}
          busy={submitting}
          onSubmit={submit}
        />
      )}

      <ErrorMessage message={error} />

      {recording !== null && job === null && (
        <section className="panel" aria-live="polite">
          <header className="panel__header">
            <h2 className="panel__title">Grabación guardada</h2>
            <span className="badge badge--completed">
              <IconCheck size={13} />
              Sin transcribir
            </span>
          </header>
          <p className="progress__filename">{recording.title}</p>
          <p className="field__hint">
            Está en la biblioteca como «sin transcribir». Desde su página puedes transcribirla,
            dividirla, recortarla, unirla o mejorar su sonido.
          </p>
          <div className="export">
            <Link to={`/transcriptions/${encodeURIComponent(recording.id)}`} className="button button--primary">
              <IconLibrary size={16} className="button__icon" />
              Abrir la clase
            </Link>
            <button type="button" className="button button--ghost" onClick={reset}>
              Subir otra
            </button>
          </div>
        </section>
      )}

      {job !== null && running && <JobProgress job={job} runtime={runtime} />}
      {job !== null && job.status === 'completed' && <JobCompleted job={job} onReset={reset} />}
      {job !== null && (job.status === 'failed' || job.status === 'cancelled') && (
        <JobFailed job={job} onReset={reset} resetLabel="Subir otra clase" />
      )}
    </div>
  );
}
