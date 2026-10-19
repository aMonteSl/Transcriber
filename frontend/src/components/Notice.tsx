/**
 * Aviso inline de éxito, información o error.
 *
 * Sustituye a las notificaciones flotantes: el mensaje aparece junto a lo que
 * ha cambiado y los lectores de pantalla lo anuncian (`aria-live`).
 */

import { IconAlert, IconCheck, IconClose } from './icons';

export type NoticeKind = 'success' | 'info' | 'error';

interface NoticeProps {
  kind?: NoticeKind;
  message: string | null;
  onDismiss?: () => void;
}

export function Notice({ kind = 'info', message, onDismiss }: NoticeProps) {
  if (!message) {
    return null;
  }

  const Icon = kind === 'success' ? IconCheck : IconAlert;

  return (
    <div
      className={`alert alert--${kind}`}
      role={kind === 'error' ? 'alert' : 'status'}
      aria-live="polite"
    >
      <span className="card__chip">
        <Icon size={16} />
        {message}
      </span>
      {onDismiss && (
        <button type="button" className="alert__close" onClick={onDismiss} aria-label="Cerrar">
          <IconClose size={15} />
        </button>
      )}
    </div>
  );
}
