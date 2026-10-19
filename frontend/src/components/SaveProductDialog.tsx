/**
 * «¿Dónde y con qué nombre guardo el resultado?»: un producto por parte, con
 * asignatura (o la bandeja), y las opciones de la operación.
 */

import { useEffect, useState } from 'react';

import type { Subject } from '../types/api';
import { ErrorMessage } from './ErrorMessage';
import { Modal } from './Modal';
import { ModelSelect } from './ModelSelect';

export interface ProductDraft {
  title: string;
  subject: string;
}

export interface SaveProductValues {
  products: ProductDraft[];
  inbox: boolean;
  reuseTranscription: boolean;
  transcribeAfter: boolean;
  model: string | null;
  exact: boolean;
}

interface SaveProductDialogProps {
  open: boolean;
  title: string;
  description?: string;
  submitLabel: string;
  /** Nombres y asignaturas propuestos (uno por producto). */
  initialProducts: ProductDraft[];
  subjects: Subject[];
  /** La fuente está transcrita: se puede reaprovechar su transcripción. */
  canReuse: boolean;
  reuseDefault?: boolean;
  reuseLabel?: string;
  reuseHint?: string;
  /** Ofrecer el corte exacto (recodifica a AAC). */
  allowExact?: boolean;
  models: string[];
  defaultModel: string;
  busy: boolean;
  error: string | null;
  onSubmit: (values: SaveProductValues) => void;
  onCancel: () => void;
}

export function SaveProductDialog({
  open,
  title,
  description,
  submitLabel,
  initialProducts,
  subjects,
  canReuse,
  reuseDefault = true,
  reuseLabel = 'Reaprovechar la transcripción de la clase original',
  reuseHint = 'El texto y sus tiempos se recalculan sin volver a pasar por Whisper.',
  allowExact = false,
  models,
  defaultModel,
  busy,
  error,
  onSubmit,
  onCancel,
}: SaveProductDialogProps) {
  const [products, setProducts] = useState<ProductDraft[]>(initialProducts);
  const [inbox, setInbox] = useState(false);
  const [reuse, setReuse] = useState(canReuse && reuseDefault);
  const [transcribeAfter, setTranscribeAfter] = useState(false);
  const [model, setModel] = useState('');
  const [exact, setExact] = useState(false);
  const [validation, setValidation] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setProducts(initialProducts);
      setReuse(canReuse && reuseDefault);
      setValidation(null);
    }
    // Solo al abrir: los cambios del usuario no deben perderse.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const updateProduct = (index: number, patch: Partial<ProductDraft>) =>
    setProducts((current) =>
      current.map((product, position) => (position === index ? { ...product, ...patch } : product)),
    );

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleaned = products.map((product) => ({ ...product, title: product.title.trim() }));
    if (cleaned.some((product) => !product.title)) {
      setValidation('Todos los productos necesitan un nombre.');
      return;
    }
    setValidation(null);
    onSubmit({
      products: cleaned,
      inbox,
      reuseTranscription: canReuse && reuse,
      transcribeAfter,
      model: transcribeAfter && model ? model : null,
      exact,
    });
  };

  return (
    <Modal open={open} title={title} busy={busy} onClose={onCancel} wide={products.length > 1}>
      <form className="form" onSubmit={handleSubmit} noValidate>
        {description && <p className="dialog__text">{description}</p>}

        <div className="product-list">
          {products.map((product, index) => (
            <div key={index} className="product-list__item">
              <div className="field">
                <label className="field__label" htmlFor={`product-title-${index}`}>
                  {products.length > 1 ? `Nombre de la parte ${index + 1}` : 'Nombre'}
                </label>
                <input
                  id={`product-title-${index}`}
                  className="field__control"
                  type="text"
                  value={product.title}
                  maxLength={200}
                  disabled={busy}
                  onChange={(event) => updateProduct(index, { title: event.target.value })}
                />
              </div>
              <div className="field">
                <label className="field__label" htmlFor={`product-subject-${index}`}>
                  Asignatura
                </label>
                <select
                  id={`product-subject-${index}`}
                  className="field__control"
                  value={product.subject}
                  disabled={busy || inbox}
                  onChange={(event) => updateProduct(index, { subject: event.target.value })}
                >
                  <option value="">Sin asignatura</option>
                  {subjects.map((subject) => (
                    <option key={subject.id} value={subject.id}>
                      {subject.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          ))}
        </div>

        <label className="checkbox">
          <input
            type="checkbox"
            checked={inbox}
            disabled={busy}
            onChange={(event) => setInbox(event.target.checked)}
          />
          <span>
            <span className="checkbox__label">Dejar en «Grabaciones sin clasificar»</span>
            <span className="checkbox__hint">
              Sin asignatura, fuera de la biblioteca, para decidir más tarde.
            </span>
          </span>
        </label>

        {canReuse && (
          <label className="checkbox">
            <input
              type="checkbox"
              checked={reuse}
              disabled={busy}
              onChange={(event) => setReuse(event.target.checked)}
            />
            <span>
              <span className="checkbox__label">{reuseLabel}</span>
              <span className="checkbox__hint">{reuseHint}</span>
            </span>
          </label>
        )}

        <label className="checkbox">
          <input
            type="checkbox"
            checked={transcribeAfter}
            disabled={busy}
            onChange={(event) => setTranscribeAfter(event.target.checked)}
          />
          <span>
            <span className="checkbox__label">Transcribir al terminar</span>
            <span className="checkbox__hint">
              Se encola una transcripción por producto, una detrás de otra
              {canReuse ? ' (sustituye a la transcripción reaprovechada)' : ''}.
            </span>
          </span>
        </label>

        {transcribeAfter && (
          <ModelSelect
            models={models}
            defaultModel={defaultModel}
            value={model}
            disabled={busy}
            onChange={setModel}
          />
        )}

        {allowExact && (
          <label className="checkbox">
            <input
              type="checkbox"
              checked={exact}
              disabled={busy}
              onChange={(event) => setExact(event.target.checked)}
            />
            <span>
              <span className="checkbox__label">Corte exacto (recodifica a AAC)</span>
              <span className="checkbox__hint">
                Por defecto se corta sin recodificar: sin pérdida y en segundos, con una precisión de
                unas centésimas. Marca esto solo si necesitas el instante exacto.
              </span>
            </span>
          </label>
        )}

        <ErrorMessage message={validation ?? error} onDismiss={() => setValidation(null)} />

        <div className="dialog__actions">
          <button type="button" className="button" onClick={onCancel} disabled={busy}>
            Cancelar
          </button>
          <button type="submit" className="button button--primary" disabled={busy}>
            {busy ? 'Enviando...' : submitLabel}
          </button>
        </div>
      </form>
    </Modal>
  );
}
