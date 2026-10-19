/** Mejorar el audio: elegir filtros y dónde guardar el resultado. */

import { useEffect, useState } from 'react';

import type { ClassDetail, Subject } from '../types/api';
import { ErrorMessage } from './ErrorMessage';
import { Modal } from './Modal';
import { ModelSelect } from './ModelSelect';

export interface EnhanceValues {
  normalize: boolean;
  denoise: boolean;
  highpass: boolean;
  removeSilence: boolean;
  title: string;
  subject: string;
  inbox: boolean;
  reuseTranscription: boolean;
  transcribeAfter: boolean;
  model: string | null;
}

interface EnhanceDialogProps {
  open: boolean;
  detail: ClassDetail;
  subjects: Subject[];
  models: string[];
  defaultModel: string;
  busy: boolean;
  error: string | null;
  onSubmit: (values: EnhanceValues) => void;
  onCancel: () => void;
}

const FILTERS: { key: 'highpass' | 'denoise' | 'normalize' | 'removeSilence'; label: string; hint: string }[] = [
  { key: 'highpass', label: 'Paso alto (80 Hz)', hint: 'Quita el retumbe de aire acondicionado, mesas y micrófonos.' },
  { key: 'denoise', label: 'Reducción de ruido', hint: 'Atenúa el ruido de fondo constante sin tocar la voz.' },
  { key: 'normalize', label: 'Normalizar el volumen', hint: 'Sube las partes bajas y contiene los picos (sonoridad uniforme).' },
  {
    key: 'removeSilence',
    label: 'Acortar los silencios largos',
    hint: 'Las pausas de más de un segundo se dejan en ~1,5 s. Cambia los tiempos: la transcripción no se puede reaprovechar.',
  },
];

export function EnhanceDialog({
  open,
  detail,
  subjects,
  models,
  defaultModel,
  busy,
  error,
  onSubmit,
  onCancel,
}: EnhanceDialogProps) {
  const [values, setValues] = useState<EnhanceValues>(() => ({
    normalize: true,
    denoise: true,
    highpass: true,
    removeSilence: false,
    title: `${detail.title} (mejorada)`,
    subject: detail.subject ?? '',
    inbox: detail.inbox,
    reuseTranscription: true,
    transcribeAfter: false,
    model: null,
  }));
  const [model, setModel] = useState('');
  const [validation, setValidation] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setValues((current) => ({
        ...current,
        title: `${detail.title} (mejorada)`,
        subject: detail.subject ?? '',
        inbox: detail.inbox,
      }));
      setValidation(null);
    }
    // Solo al abrir.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const canReuse = detail.transcription_status === 'transcribed' && !values.removeSilence;
  const patch = (next: Partial<EnhanceValues>) => setValues((current) => ({ ...current, ...next }));

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!values.normalize && !values.denoise && !values.highpass && !values.removeSilence) {
      setValidation('Elige al menos una mejora.');
      return;
    }
    if (!values.title.trim()) {
      setValidation('El nombre no puede estar vacío.');
      return;
    }
    setValidation(null);
    onSubmit({
      ...values,
      title: values.title.trim(),
      reuseTranscription: canReuse && values.reuseTranscription,
      model: values.transcribeAfter && model ? model : null,
    });
  };

  return (
    <Modal open={open} title="Mejorar el audio" busy={busy} onClose={onCancel}>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <p className="dialog__text">
          Se crea una grabación nueva en AAC; la original no se toca.
        </p>

        {FILTERS.map(({ key, label, hint }) => (
          <label key={key} className="checkbox">
            <input
              type="checkbox"
              checked={values[key]}
              disabled={busy}
              onChange={(event) => patch({ [key]: event.target.checked })}
            />
            <span>
              <span className="checkbox__label">{label}</span>
              <span className="checkbox__hint">{hint}</span>
            </span>
          </label>
        ))}

        <div className="field">
          <label className="field__label" htmlFor="enhance-title">
            Nombre
          </label>
          <input
            id="enhance-title"
            className="field__control"
            type="text"
            value={values.title}
            maxLength={200}
            disabled={busy}
            onChange={(event) => patch({ title: event.target.value })}
          />
        </div>

        <div className="field">
          <label className="field__label" htmlFor="enhance-subject">
            Asignatura
          </label>
          <select
            id="enhance-subject"
            className="field__control"
            value={values.subject}
            disabled={busy || values.inbox}
            onChange={(event) => patch({ subject: event.target.value })}
          >
            <option value="">Sin asignatura</option>
            {subjects.map((subject) => (
              <option key={subject.id} value={subject.id}>
                {subject.name}
              </option>
            ))}
          </select>
        </div>

        <label className="checkbox">
          <input
            type="checkbox"
            checked={values.inbox}
            disabled={busy}
            onChange={(event) => patch({ inbox: event.target.checked })}
          />
          <span>
            <span className="checkbox__label">Dejar en «Grabaciones sin clasificar»</span>
          </span>
        </label>

        {detail.transcription_status === 'transcribed' && (
          <label className={`checkbox${canReuse ? '' : ' checkbox--disabled'}`}>
            <input
              type="checkbox"
              checked={canReuse && values.reuseTranscription}
              disabled={busy || !canReuse}
              onChange={(event) => patch({ reuseTranscription: event.target.checked })}
            />
            <span>
              <span className="checkbox__label">Copiar la transcripción actual</span>
              <span className="checkbox__hint">
                {canReuse
                  ? 'Los filtros no cambian los tiempos: el texto vale tal cual.'
                  : 'No es posible al acortar silencios (cambian los tiempos); transcribe de nuevo.'}
              </span>
            </span>
          </label>
        )}

        <label className="checkbox">
          <input
            type="checkbox"
            checked={values.transcribeAfter}
            disabled={busy}
            onChange={(event) => patch({ transcribeAfter: event.target.checked })}
          />
          <span>
            <span className="checkbox__label">Transcribir al terminar</span>
          </span>
        </label>

        {values.transcribeAfter && (
          <ModelSelect models={models} defaultModel={defaultModel} value={model} disabled={busy} onChange={setModel} />
        )}

        <ErrorMessage message={validation ?? error} onDismiss={() => setValidation(null)} />

        <div className="dialog__actions">
          <button type="button" className="button" onClick={onCancel} disabled={busy}>
            Cancelar
          </button>
          <button type="submit" className="button button--primary" disabled={busy}>
            {busy ? 'Enviando...' : 'Mejorar el audio'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
