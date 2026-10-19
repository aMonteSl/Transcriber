/** Gestión de asignaturas: crear, editar y eliminar (a la papelera). */

import { useState } from 'react';

import { ConfirmDialog } from '../components/ConfirmDialog';
import { ErrorMessage } from '../components/ErrorMessage';
import { Notice, type NoticeKind } from '../components/Notice';
import { SubjectForm, type SubjectFormValues } from '../components/SubjectForm';
import { SubjectRow } from '../components/SubjectRow';
import { IconBook, IconPlus } from '../components/icons';
import { useSubjects } from '../hooks/useSubjects';
import { describeApiError } from '../services/api';
import { createSubject, deleteSubject, updateSubject } from '../services/subjects';
import type { Subject } from '../types/api';
import { pluralize } from '../utils/format';
import { cascadeMessage } from '../utils/messages';

export function SubjectsPage() {
  const { subjects, loading, error, reload } = useSubjects();
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Subject | null>(null);
  const [deleting, setDeleting] = useState<Subject | null>(null);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: NoticeKind; message: string } | null>(null);

  const handleCreate = async (values: SubjectFormValues) => {
    setBusy(true);
    setFormError(null);
    try {
      const created = await createSubject({
        name: values.name,
        description: values.description || null,
        vocabulary: values.vocabulary,
      });
      await reload();
      setCreating(false);
      setNotice({ kind: 'success', message: `Asignatura «${created.name}» creada.` });
    } catch (cause: unknown) {
      setFormError(describeApiError(cause, 'No se pudo crear la asignatura.'));
    } finally {
      setBusy(false);
    }
  };

  const handleUpdate = async (values: SubjectFormValues) => {
    if (!editing) {
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      const updated = await updateSubject(editing.id, {
        name: values.name,
        description: values.description || null,
        vocabulary: values.vocabulary,
      });
      await reload();
      setEditing(null);
      setNotice({ kind: 'success', message: `Asignatura «${updated.name}» guardada.` });
    } catch (cause: unknown) {
      setFormError(describeApiError(cause, 'No se pudo guardar la asignatura.'));
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    if (!deleting) {
      return;
    }
    setBusy(true);
    setDeleteError(null);
    try {
      const result = await deleteSubject(deleting.id);
      const classes = result.trashed.filter((entry) => entry.kind === 'transcription').length;
      await reload();
      setDeleting(null);
      setNotice({
        kind: 'info',
        message:
          classes > 0
            ? `«${deleting.name}» y ${pluralize(classes, 'clase')} enviadas a la papelera. Puedes restaurarlas desde Ajustes.`
            : `«${deleting.name}» enviada a la papelera. Puedes restaurarla desde Ajustes.`,
      });
    } catch (cause: unknown) {
      setDeleteError(describeApiError(cause, 'No se pudo eliminar la asignatura.'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page">
      <header className="page__header page__header--row">
        <div>
          <h1 className="page__title">Asignaturas</h1>
          <p className="page__subtitle">
            {subjects.length === 0
              ? 'Agrupa tus clases y da contexto técnico a la transcripción.'
              : `${pluralize(subjects.length, 'asignatura')}. El vocabulario de cada una guía la transcripción.`}
          </p>
        </div>
        <button
          type="button"
          className="button button--primary"
          disabled={creating || busy}
          onClick={() => {
            setEditing(null);
            setFormError(null);
            setCreating(true);
          }}
        >
          <IconPlus size={16} className="button__icon" />
          Nueva asignatura
        </button>
      </header>

      <Notice kind={notice?.kind} message={notice?.message ?? null} onDismiss={() => setNotice(null)} />
      <ErrorMessage message={error} />

      {creating && (
        <section className="panel">
          <header className="panel__header">
            <h2 className="panel__title">Nueva asignatura</h2>
          </header>
          <SubjectForm
            busy={busy}
            error={formError}
            submitLabel="Crear asignatura"
            onSubmit={(values) => void handleCreate(values)}
            onCancel={() => {
              setCreating(false);
              setFormError(null);
            }}
          />
        </section>
      )}

      {loading && subjects.length === 0 && (
        <div className="subject-list" aria-hidden="true">
          <div className="skeleton" />
          <div className="skeleton" />
        </div>
      )}

      {!loading && subjects.length === 0 && !creating && (
        <div className="empty">
          <IconBook size={30} className="empty__icon" />
          <p className="empty__title">Todavía no hay asignaturas</p>
          <p className="empty__text">
            Crea una por cada materia: sus clases se ordenarán por fecha y su vocabulario técnico
            ayudará a transcribir mejor.
          </p>
          <button type="button" className="button button--primary" onClick={() => setCreating(true)}>
            <IconPlus size={16} className="button__icon" />
            Crear la primera asignatura
          </button>
        </div>
      )}

      {subjects.length > 0 && (
        <section className="subject-list">
          {subjects.map((subject) =>
            editing?.id === subject.id ? (
              <section key={subject.id} className="panel">
                <header className="panel__header">
                  <h2 className="panel__title">Editar «{subject.name}»</h2>
                </header>
                <SubjectForm
                  initial={subject}
                  busy={busy}
                  error={formError}
                  submitLabel="Guardar cambios"
                  onSubmit={(values) => void handleUpdate(values)}
                  onCancel={() => {
                    setEditing(null);
                    setFormError(null);
                  }}
                />
              </section>
            ) : (
              <SubjectRow
                key={subject.id}
                subject={subject}
                onEdit={() => {
                  setCreating(false);
                  setFormError(null);
                  setEditing(subject);
                }}
                onDelete={() => {
                  setDeleteError(null);
                  setDeleting(subject);
                }}
              />
            ),
          )}
        </section>
      )}

      <ConfirmDialog
        open={deleting !== null}
        title={deleting ? `¿Eliminar «${deleting.name}»?` : ''}
        message={cascadeMessage(deleting?.transcription_count ?? 0)}
        confirmLabel="Enviar a la papelera"
        destructive
        busy={busy}
        error={deleteError}
        onConfirm={() => void handleDelete()}
        onCancel={() => {
          setDeleting(null);
          setDeleteError(null);
        }}
      />
    </div>
  );
}
