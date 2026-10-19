/**
 * Formulario de alta y edición de una asignatura.
 *
 * El vocabulario se edita como texto, un término por línea: es lo que hay en
 * `vocabulary.txt` y lo que el usuario tiene en la cabeza. El identificador no
 * se pide: lo deriva el backend del nombre.
 */

import { useId, useState } from 'react';

import type { Subject } from '../types/api';
import { pluralize } from '../utils/format';
import { splitTerms } from '../utils/vocabulary';
import { ErrorMessage } from './ErrorMessage';

export interface SubjectFormValues {
  name: string;
  description: string;
  vocabulary: string[];
}

interface SubjectFormProps {
  /** Asignatura a editar; ausente para crear una nueva. */
  initial?: Pick<Subject, 'name' | 'description' | 'vocabulary'> | null;
  busy: boolean;
  error: string | null;
  submitLabel: string;
  onSubmit: (values: SubjectFormValues) => void;
  onCancel: () => void;
}

export function SubjectForm({
  initial = null,
  busy,
  error,
  submitLabel,
  onSubmit,
  onCancel,
}: SubjectFormProps) {
  const [name, setName] = useState(initial?.name ?? '');
  const [description, setDescription] = useState(initial?.description ?? '');
  const [vocabulary, setVocabulary] = useState((initial?.vocabulary ?? []).join('\n'));
  const [validation, setValidation] = useState<string | null>(null);
  const nameId = useId();
  const descriptionId = useId();
  const vocabularyId = useId();

  const terms = splitTerms(vocabulary);

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleanName = name.trim();
    if (!cleanName) {
      setValidation('El nombre de la asignatura es obligatorio.');
      return;
    }
    setValidation(null);
    onSubmit({ name: cleanName, description: description.trim(), vocabulary: terms });
  };

  return (
    <form className="form" onSubmit={handleSubmit} noValidate>
      <div className="field">
        <label className="field__label" htmlFor={nameId}>
          Nombre
        </label>
        <input
          id={nameId}
          className="field__control"
          type="text"
          placeholder="Sistemas de Comunicación"
          value={name}
          disabled={busy}
          maxLength={120}
          autoFocus
          onChange={(event) => setName(event.target.value)}
        />
      </div>

      <div className="field">
        <label className="field__label" htmlFor={descriptionId}>
          Descripción <span className="field__optional">(opcional)</span>
        </label>
        <textarea
          id={descriptionId}
          className="field__control"
          rows={2}
          placeholder="De qué va la asignatura, profesor, curso..."
          value={description}
          disabled={busy}
          maxLength={2000}
          onChange={(event) => setDescription(event.target.value)}
        />
      </div>

      <div className="field">
        <label className="field__label" htmlFor={vocabularyId}>
          Vocabulario técnico <span className="field__optional">(opcional)</span>
        </label>
        <textarea
          id={vocabularyId}
          className="field__control field__control--mono"
          rows={7}
          placeholder={'gradient descent\nbackpropagation\nOFDM'}
          value={vocabulary}
          disabled={busy}
          spellCheck={false}
          onChange={(event) => setVocabulary(event.target.value)}
        />
        <p className="field__hint">
          Un término por línea ({pluralize(terms.length, 'término')}). Se usan como contexto para
          que la transcripción respete la grafía de los términos técnicos.
        </p>
      </div>

      <ErrorMessage message={validation ?? error} onDismiss={() => setValidation(null)} />

      <div className="form__actions">
        <button type="button" className="button" onClick={onCancel} disabled={busy}>
          Cancelar
        </button>
        <button type="submit" className="button button--primary" disabled={busy}>
          {busy ? 'Guardando...' : submitLabel}
        </button>
      </div>
    </form>
  );
}
