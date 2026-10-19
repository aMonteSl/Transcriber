/** Versiones de la transcripción de una clase: la activa y las guardadas. */

import type { Version } from '../types/api';
import { formatDateTime, pluralize } from '../utils/format';
import { languageName } from '../utils/languages';
import { IconCheck } from './icons';

interface VersionsPanelProps {
  versions: Version[];
  busy: boolean;
  onActivate: (versionId: string) => void;
}

function describe(version: Version): string {
  const parts = [`${version.model} · ${version.device.toUpperCase()}`, pluralize(version.segment_count, 'segmento')];
  if (version.diarization_status === 'applied') {
    parts.push(
      version.dominant_speaker_confident
        ? `profesor detectado · ${pluralize(version.speaker_count, 'hablante')}`
        : pluralize(version.speaker_count, 'hablante'),
    );
  }
  if (version.languages.length > 1) {
    parts.push(version.languages.map(languageName).join(' + '));
  } else if (version.detected_language) {
    parts.push(languageName(version.detected_language));
  }
  return parts.join(' · ');
}

export function VersionsPanel({ versions, busy, onActivate }: VersionsPanelProps) {
  if (versions.length <= 1) {
    return null;
  }
  return (
    <section className="panel">
      <header className="panel__header">
        <h2 className="panel__title">Versiones de la transcripción</h2>
        <span className="panel__subtitle">{pluralize(versions.length, 'versión', 'versiones')}</span>
      </header>
      <ul className="version-list">
        {versions.map((version) => (
          <li key={version.version_id} className={`version${version.active ? ' version--active' : ''}`}>
            <div className="version__main">
              <span className="version__date">
                {formatDateTime(version.created_at)}
                {version.active && (
                  <span className="badge badge--completed">
                    <IconCheck size={12} />
                    Activa
                  </span>
                )}
              </span>
              <span className="version__meta">{describe(version)}</span>
            </div>
            {!version.active && (
              <button
                type="button"
                className="button"
                disabled={busy}
                onClick={() => onActivate(version.version_id)}
              >
                Usar esta versión
              </button>
            )}
          </li>
        ))}
      </ul>
      <p className="field__hint">
        Al cambiar de versión se regeneran los exports. Las versiones se conservan hasta que la clase
        vaya a la papelera.
      </p>
    </section>
  );
}
