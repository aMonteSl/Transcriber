/**
 * Una asignatura y sus clases, de la más reciente a la más antigua.
 *
 * El orden lo decide el backend (`recorded_at`, fecha de la clase); aquí solo
 * se pinta. Editar y eliminar la asignatura se hace desde esta misma página.
 */

import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';

import { ConfirmDialog } from '../components/ConfirmDialog';
import { ErrorMessage } from '../components/ErrorMessage';
import { LibraryCard } from '../components/LibraryCard';
import { LiveJobCard } from '../components/LiveJobCard';
import { Notice, type NoticeKind } from '../components/Notice';
import { SubjectForm, type SubjectFormValues } from '../components/SubjectForm';
import { IconArrowLeft, IconEdit, IconPlus, IconTrash } from '../components/icons';
import { useSubjects } from '../hooks/useSubjects';
import { describeApiError } from '../services/api';
import { deleteSubject, updateSubject } from '../services/subjects';
import { fetchLibrary } from '../services/transcriptions';
import type { TranscriptionJob, TranscriptionSummary } from '../types/api';
import { pluralize } from '../utils/format';
import { cascadeMessage } from '../utils/messages';

interface SubjectLibrary {
  subjectId: string;
  transcriptions: TranscriptionSummary[];
  jobs: TranscriptionJob[];
}

export function SubjectDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { subjects, loading: subjectsLoading, error: subjectsError, reload } = useSubjects();
  const [library, setLibrary] = useState<SubjectLibrary | null>(null);
  const [libraryError, setLibraryError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [editing, setEditing] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: NoticeKind; message: string } | null>(null);

  useEffect(() => {
    if (!id) {
      return;
    }
    const controller = new AbortController();
    fetchLibrary(controller.signal, { subject: id })
      .then((result) => {
        setLibrary({ subjectId: id, transcriptions: result.transcriptions, jobs: result.jobs });
        setLibraryError(null);
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) {
          setLibraryError(describeApiError(cause, 'No se pudieron cargar las clases.'));
        }
      });
    return () => controller.abort();
  }, [id, version]);

  const subject = subjects.find((candidate) => candidate.id === id) ?? null;
  const current = library !== null && library.subjectId === id ? library : null;
  const loadingClasses = current === null && libraryError === null;

  if (!subjectsLoading && !subject) {
    // No es lo mismo que la asignatura no exista a que no se haya podido
    // preguntar: con el backend aun arrancando, decir "no existe" asusta.
    return (
      <div className="page">
        <ErrorMessage
          message={
            subjectsError
              ? `No se pudieron cargar las asignaturas: ${subjectsError}`
              : 'Esa asignatura no existe. Quizá esté en la papelera (Ajustes).'
          }
        />
        <div className="page__actions">
          {subjectsError && (
            <button type="button" className="button button--primary" onClick={() => void reload()}>
              Reintentar
            </button>
          )}
          <Link to="/subjects" className="button">
            <IconArrowLeft size={16} className="button__icon" />
            Ver asignaturas
          </Link>
        </div>
      </div>
    );
  }

  if (!subject) {
    return (
      <div className="page">
        <div className="skeleton" style={{ height: 120 }} />
      </div>
    );
  }

  const handleUpdate = async (values: SubjectFormValues) => {
    setBusy(true);
    setFormError(null);
    try {
      await updateSubject(subject.id, {
        name: values.name,
        description: values.description || null,
        vocabulary: values.vocabulary,
      });
      await reload();
      setEditing(false);
      setNotice({ kind: 'success', message: 'Asignatura guardada.' });
    } catch (cause: unknown) {
      setFormError(describeApiError(cause, 'No se pudo guardar la asignatura.'));
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    setBusy(true);
    setDeleteError(null);
    try {
      await deleteSubject(subject.id);
      await reload();
      navigate('/subjects', { replace: true });
    } catch (cause: unknown) {
      setDeleteError(describeApiError(cause, 'No se pudo eliminar la asignatura.'));
      setBusy(false);
    }
  };

  const liveJobs = (current?.jobs ?? []).filter(
    (job) => job.status === 'queued' || job.status === 'processing',
  );
  const classes = current?.transcriptions ?? [];

  return (
    <div className="page">
      <header className="page__header detail__header">
        <Link to="/subjects" className="detail__back">
          <IconArrowLeft size={15} />
          Asignaturas
        </Link>
        <div className="detail__headline">
          <div>
            <p className="page__eyebrow">Asignatura</p>
            <h1 className="page__title">{subject.name}</h1>
            <p className="page__subtitle">
              {subject.description ? `${subject.description} · ` : ''}
              {pluralize(subject.transcription_count, 'clase')} ·{' '}
              {pluralize(subject.vocabulary_size, 'término')} de vocabulario
            </p>
          </div>
          <div className="page__actions">
            <Link to={`/new?subject=${encodeURIComponent(subject.id)}`} className="button button--primary">
              <IconPlus size={16} className="button__icon" />
              Nueva clase
            </Link>
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => {
                setFormError(null);
                setEditing((value) => !value);
              }}
            >
              <IconEdit size={15} className="button__icon" />
              Editar
            </button>
            <button
              type="button"
              className="button button--quiet-danger"
              disabled={busy}
              onClick={() => {
                setDeleteError(null);
                setConfirmDelete(true);
              }}
            >
              <IconTrash size={15} className="button__icon" />
              Eliminar
            </button>
          </div>
        </div>
      </header>

      <Notice kind={notice?.kind} message={notice?.message ?? null} onDismiss={() => setNotice(null)} />

      {editing && (
        <section className="panel">
          <header className="panel__header">
            <h2 className="panel__title">Editar asignatura</h2>
          </header>
          <SubjectForm
            initial={subject}
            busy={busy}
            error={formError}
            submitLabel="Guardar cambios"
            onSubmit={(values) => void handleUpdate(values)}
            onCancel={() => {
              setEditing(false);
              setFormError(null);
            }}
          />
        </section>
      )}

      <ErrorMessage message={libraryError} />

      {liveJobs.length > 0 && (
        <section className="library-section">
          <h2 className="library-section__title">En curso</h2>
          {liveJobs.map((job) => (
            <LiveJobCard key={job.id} job={job} />
          ))}
        </section>
      )}

      {loadingClasses && (
        <div className="library" aria-hidden="true">
          <div className="skeleton" />
          <div className="skeleton" />
        </div>
      )}

      {!loadingClasses && classes.length === 0 && liveJobs.length === 0 && (
        <div className="empty">
          <p className="empty__title">Aún no hay clases en esta asignatura</p>
          <p className="empty__text">
            Sube una grabación (ya vendrá marcada como «{subject.name}») o mueve una clase que
            ya tengas a esta asignatura desde su página.
          </p>
          <Link to={`/new?subject=${encodeURIComponent(subject.id)}`} className="button button--primary">
            <IconPlus size={16} className="button__icon" />
            Transcribir una clase
          </Link>
        </div>
      )}

      {classes.length > 0 && (
        <section className="library-section">
          <h2 className="library-section__title">Clases · más reciente primero</h2>
          <div className="library">
            {classes.map((item) => (
              <LibraryCard key={item.id} item={item} subjectName={subject.name} />
            ))}
          </div>
        </section>
      )}

      <ConfirmDialog
        open={confirmDelete}
        title={`¿Eliminar «${subject.name}»?`}
        message={cascadeMessage(subject.transcription_count)}
        confirmLabel="Enviar a la papelera"
        destructive
        busy={busy}
        error={deleteError}
        onConfirm={() => void handleDelete()}
        onCancel={() => {
          setConfirmDelete(false);
          setDeleteError(null);
        }}
      />
      {/* `version` fuerza recargar las clases tras restaurar o editar desde otra vista. */}
      <button type="button" hidden onClick={() => setVersion((value) => value + 1)} />
    </div>
  );
}
