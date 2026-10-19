/**
 * Ventana modal genérica sobre `<dialog>` nativo (mismo criterio que
 * `ConfirmDialog`): atrapa el foco, oscurece el fondo y cierra con Escape.
 */

import { useEffect, useId, useRef } from 'react';

import { IconClose } from './icons';

interface ModalProps {
  open: boolean;
  title: string;
  /** Deshabilita el cierre mientras una acción está en curso. */
  busy?: boolean;
  wide?: boolean;
  onClose: () => void;
  children: React.ReactNode;
}

export function Modal({ open, title, busy = false, wide = false, onClose, children }: ModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  return (
    <dialog
      ref={dialogRef}
      className={`dialog${wide ? ' dialog--wide' : ''}`}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) {
          onClose();
        }
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget && !busy) {
          onClose();
        }
      }}
    >
      {open && (
        <div className="dialog__body">
          <header className="dialog__header">
            <h2 id={titleId} className="dialog__title">
              {title}
            </h2>
            <button
              type="button"
              className="alert__close"
              onClick={onClose}
              disabled={busy}
              aria-label="Cerrar"
            >
              <IconClose size={16} />
            </button>
          </header>
          {children}
        </div>
      )}
    </dialog>
  );
}
