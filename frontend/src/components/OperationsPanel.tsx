/** Acciones sobre la grabación de una clase: dividir, recortar, unir, mejorar, descargar, transcribir. */

import { Link } from 'react-router-dom';

import type { ClassDetail } from '../types/api';
import { IconDownload, IconMerge, IconScissors, IconSparkles, IconTrim, IconWaveform } from './icons';

interface OperationsPanelProps {
  detail: ClassDetail;
  /** Hay un trabajo en curso: todo bloqueado hasta que termine. */
  busy: boolean;
  onEnhance: () => void;
  onDownload: () => void;
  onTranscribe: () => void;
}

export function OperationsPanel({ detail, busy, onEnhance, onDownload, onTranscribe }: OperationsPanelProps) {
  const hasAudio = detail.audio !== null;
  const id = encodeURIComponent(detail.id);
  const again = detail.transcription_status === 'transcribed';

  return (
    <section className="panel">
      <header className="panel__header">
        <h2 className="panel__title">Operaciones</h2>
        <span className="panel__subtitle">
          Cada operación crea una grabación nueva; esta no se modifica.
        </span>
      </header>
      {!hasAudio ? (
        <p className="field__hint">Esta clase no conserva su grabación: no se puede operar con ella.</p>
      ) : (
        <div className="ops">
          <button type="button" className="button button--primary" disabled={busy} onClick={onTranscribe}>
            <IconWaveform size={15} className="button__icon" />
            {again ? 'Volver a transcribir' : 'Transcribir'}
          </button>
          <Link
            to={busy ? '#' : `/transcriptions/${id}/split`}
            className="button"
            aria-disabled={busy}
            onClick={(event) => busy && event.preventDefault()}
          >
            <IconScissors size={15} className="button__icon" />
            Dividir
          </Link>
          <Link
            to={busy ? '#' : `/transcriptions/${id}/trim`}
            className="button"
            aria-disabled={busy}
            onClick={(event) => busy && event.preventDefault()}
          >
            <IconTrim size={15} className="button__icon" />
            Recortar tramos
          </Link>
          <Link
            to={busy ? '#' : `/operations/merge?sources=${id}`}
            className="button"
            aria-disabled={busy}
            onClick={(event) => busy && event.preventDefault()}
          >
            <IconMerge size={15} className="button__icon" />
            Unir con otras
          </Link>
          <button type="button" className="button" disabled={busy} onClick={onEnhance}>
            <IconSparkles size={15} className="button__icon" />
            Mejorar el audio
          </button>
          <button type="button" className="button" onClick={onDownload}>
            <IconDownload size={15} className="button__icon" />
            Descargar / convertir
          </button>
        </div>
      )}
    </section>
  );
}
