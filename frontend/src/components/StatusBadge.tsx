/** Insignia con el estado de transcripción de una clase. */

import type { TranscriptionStatus } from '../types/api';
import { STATUS_LABEL } from '../utils/jobs';
import { IconAlert, IconCheck } from './icons';

const CLASS_BY_STATUS: Record<TranscriptionStatus, string> = {
  untranscribed: 'badge',
  processing: 'badge badge--processing',
  failed: 'badge badge--failed',
  transcribed: 'badge badge--completed',
};

interface StatusBadgeProps {
  status: TranscriptionStatus;
  /** Oculta la insignia cuando la clase está transcrita (lo normal). */
  quietWhenDone?: boolean;
}

export function StatusBadge({ status, quietWhenDone = false }: StatusBadgeProps) {
  if (quietWhenDone && status === 'transcribed') {
    return null;
  }
  return (
    <span className={CLASS_BY_STATUS[status]}>
      {status === 'processing' && <span className="badge__dot" />}
      {status === 'failed' && <IconAlert size={12} />}
      {status === 'transcribed' && <IconCheck size={12} />}
      {STATUS_LABEL[status]}
    </span>
  );
}
