/**
 * Edición de una clase: título, asignatura y referencia; o clasificar una
 * grabación de la bandeja (la saca de «sin clasificar»).
 *
 * Solo se envía lo que cambia. La fecha de la clase no se edita: la deriva el
 * backend de la grabación.
 */

import { useId, useState } from 'react';

import type { ClassDetail, Subject, TranscriptionUpdateInput } from '../types/api';
import { ErrorMessage } from './ErrorMessage';

interface TranscriptionEditFormProps {
  detail: ClassDetail;
  subjects: Subject[];
  busy: boolean;
  error: string | null;
  /** Modo «clasificar»: sale de la bandeja al guardar. */
  classify?: boolean;
  onSave: (input: TranscriptionUpdateInput) => void;
  onCancel: () => void;
}

export function TranscriptionEditForm({
  detail,
  subjects,
  busy,
  error,
  classify = false,
  onSave,
  onCancel,
}: TranscriptionEditFormProps) {
  const [title, setTitle] = useState(detail.title);
  const [subject, setSubject] = useState(detail.subject ?? '');
  const [lecture, setLecture] = useState(detail.lecture ?? '');
  const [validation, setValidation] = useState<string | null>(null);
  const titleId = useId();
  const subjectId = useId();
  const lectureId = useId();

  // La asignatura actual puede haberse borrado: se muestra igualmente para no
  // cambiarla sin querer al guardar.
  const currentSubjectMissing =
    detail.subject !== null && !subjects.some((s) => s.id === detail.subject);

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleanTitle = title.trim();
    if (!cleanTitle) {
      setValidation('El título no puede quedar vacío.');
      return;
    }
    setValidation(null);

    const input: TranscriptionUpdateInput = {};
    if (cleanTitle !== detail.title) {
      input.title = cleanTitle;
    }
    const nextSubject = subject || null;
    if (nextSubject !== detail.subject) {
      input.subject = nextSubject;
    }
    const nextLecture = lecture.trim() || null;
    if (nextLecture !== detail.lecture) {
      input.lecture = nextLecture;
    }
    if (classify && detail.inbox) {
      input.inbox = false;
    }
    onSave(input);
  };

  return (
    <form className="panel form" onSubmit={handleSubmit} noValidate>
      <header className="panel__header">
        <h2 className="panel__title">{classify ? 'Clasificar la grabación' : 'Editar clase'}</h2>
      </header>
      {classify && (
        <p className="field__hint">
          Ponle nombre y asignatura: pasará de la bandeja a la biblioteca.
        </p>
      )}

      <div className="field">
        <label className="field__label" htmlFor={titleId}>
          Título
        </label>
        <input
          id={titleId}
          className="field__control"
          type="text"
          value={title}
          disabled={busy}
          maxLength={200}
          autoFocus
          onChange={(event) => setTitle(event.target.value)}
        />
      </div>

      <div className="field">
        <label className="field__label" htmlFor={subjectId}>
          Asignatura
        </label>
        <select
          id={subjectId}
          className="field__control"
          value={subject}
          disabled={busy}
          onChange={(event) => setSubject(event.target.value)}
        >
          <option value="">Sin asignatura</option>
          {currentSubjectMissing && detail.subject && (
            <option value={detail.subject}>{detail.subject} (no existe)</option>
          )}
          {subjects.map((option) => (
            <option key={option.id} value={option.id}>
              {option.name}
            </option>
          ))}
        </select>
      </div>

      <div className="field">
        <label className="field__label" htmlFor={lectureId}>
          Referencia <span className="field__optional">(opcional)</span>
        </label>
        <input
          id={lectureId}
          className="field__control"
          type="text"
          placeholder="Tema 4 / Sesión 7"
          value={lecture}
          disabled={busy}
          maxLength={120}
          onChange={(event) => setLecture(event.target.value)}
        />
      </div>

      <ErrorMessage message={validation ?? error} onDismiss={() => setValidation(null)} />

      <div className="form__actions">
        <button type="button" className="button" onClick={onCancel} disabled={busy}>
          Cancelar
        </button>
        <button type="submit" className="button button--primary" disabled={busy}>
          {busy ? 'Guardando...' : classify ? 'Guardar en la biblioteca' : 'Guardar cambios'}
        </button>
      </div>
    </form>
  );
}
