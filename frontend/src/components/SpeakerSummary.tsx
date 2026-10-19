/** Resultado del análisis de hablantes, en lenguaje llano. */

import type { DiarizationSummary } from '../types/api';
import { formatPercent } from '../utils/format';

interface SpeakerSummaryProps {
  summary: DiarizationSummary | null;
  compact?: boolean;
}

export function SpeakerSummary({ summary, compact = false }: SpeakerSummaryProps) {
  if (!summary || summary.status === 'disabled') {
    return compact ? null : (
      <p className="field__hint">Sin análisis de hablantes en esta clase.</p>
    );
  }

  if (summary.status === 'unavailable' || summary.status === 'failed') {
    return (
      <p className="field__hint">
        {summary.status === 'failed'
          ? 'La diarización falló; se conserva la transcripción completa.'
          : 'Diarización no disponible; se conserva la transcripción completa.'}
        {summary.detail && !compact ? ` ${summary.detail}` : ''}
      </p>
    );
  }

  if (summary.status === 'no_speech') {
    return <p className="field__hint">No se detectó habla en la grabación.</p>;
  }

  const others = Math.max(0, summary.speaker_count - (summary.dominant_speaker ? 1 : 0));

  if (!summary.dominant_speaker_confident) {
    return (
      <dl className="details">
        <div>
          <dt>Hablantes detectados</dt>
          <dd>{summary.speaker_count}</dd>
        </div>
        <div>
          <dt>Voz principal</dt>
          <dd>
            No hay una claramente dominante
            {summary.dominant_speaker
              ? ` (${summary.dominant_speaker}, ${formatPercent(summary.dominant_speaker_share)})`
              : ''}
          </dd>
        </div>
      </dl>
    );
  }

  return (
    <dl className="details">
      <div>
        <dt>Profesor detectado</dt>
        <dd className="speaker--professor">{summary.dominant_speaker}</dd>
      </div>
      <div>
        <dt>Participación</dt>
        <dd>{formatPercent(summary.dominant_speaker_share)} del tiempo hablado</dd>
      </div>
      <div>
        <dt>Otros hablantes</dt>
        <dd>
          {others}
          {summary.overlap_detected ? ' · con solapamiento' : ''}
        </dd>
      </div>
    </dl>
  );
}
