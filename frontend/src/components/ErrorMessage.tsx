/** Mensaje de error reutilizable. */

import { IconAlert, IconClose } from './icons';

interface ErrorMessageProps {
  message: string | null;
  onDismiss?: () => void;
}

export function ErrorMessage({ message, onDismiss }: ErrorMessageProps) {
  if (!message) {
    return null;
  }

  return (
    <div className="alert alert--error" role="alert">
      <span className="card__chip">
        <IconAlert size={16} />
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
