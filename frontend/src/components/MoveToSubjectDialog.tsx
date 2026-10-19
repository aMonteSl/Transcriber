/**
 * Mover una o varias clases a una asignatura (o dejarlas sin asignatura).
 *
 * Es el atajo para clasificar lo que ya está en la biblioteca: cambia solo la
 * asignatura, sin pasar por el formulario de edición completo.
 */

import { useId, useState } from 'react';
import { Link } from 'react-router-dom';

import type { Subject } from '../types/api';
import { ErrorMessage } from './ErrorMessage';
import { Modal } from './Modal';

interface MoveToSubjectDialogProps {
  open: boolean;
  /** Títulos de las clases que se van a mover (para saber qué se está tocando). */
  titles: string[];
  /** Asignatura actual, si todas comparten una. */
  current?: string | null;
  subjects: Subject[];
  busy: boolean;
  error: string | null;
  onSubmit: (subjectId: string | null) => void;
  onCancel: () => void;
}

const PREVIEW = 4;

export function MoveToSubjectDialog({
  open,
  titles,
  current = null,
  subjects,
  busy,
  error,
  onSubmit,
  onCancel,
}: MoveToSubjectDialogProps) {
  const id = useId();
  const [subject, setSubject] = useState(current ?? '');
  const many = titles.length > 1;

  return (
    <Modal
      open={open}
      title={many ? `Mover ${titles.length} clases a una asignatura` : 'Mover a otra asignatura'}
      busy={busy}
      onClose={onCancel}
    >
      <form
        className="form"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit(subject || null);
        }}
      >
        <p className="dialog__text">
          {many ? (
            <>
              Se moverán: {titles.slice(0, PREVIEW).join(', ')}
              {titles.length > PREVIEW ? ` y ${titles.length - PREVIEW} más` : ''}.
            </>
          ) : (
            <>Se moverá «{titles[0]}».</>
          )}{' '}
          La grabación y la transcripción no cambian; solo la asignatura a la que pertenecen.
        </p>

        <div className="field">
          <label className="field__label" htmlFor={id}>
            Asignatura
          </label>
          <select
            id={id}
            className="field__control"
            value={subject}
            disabled={busy}
            onChange={(event) => setSubject(event.target.value)}
          >
            <option value="">Sin asignatura</option>
            {subjects.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
          {subjects.length === 0 ? (
            <p className="field__hint">
              Todavía no hay asignaturas. <Link to="/subjects">Crea la primera</Link> para agrupar
              las clases.
            </p>
          ) : (
            <p className="field__hint">
              El vocabulario de la asignatura solo se aplica al transcribir, así que una clase ya
              transcrita no cambia de texto al moverla.
            </p>
          )}
        </div>

        <ErrorMessage message={error} />

        <div className="dialog__actions">
          <button type="button" className="button" onClick={onCancel} disabled={busy}>
            Cancelar
          </button>
          <button type="submit" className="button button--primary" disabled={busy}>
            {busy ? 'Moviendo...' : many ? `Mover ${titles.length} clases` : 'Mover'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
