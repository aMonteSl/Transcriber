/**
 * Lista de segmentos sincronizada con el reproductor.
 *
 * - Pulsar una marca de tiempo salta el audio a ese instante.
 * - El segmento que contiene la posición actual se resalta (búsqueda binaria
 *   sobre `start`, sin recorrer toda la lista en cada `timeupdate`).
 * - La etiqueta del hablante solo se muestra cuando cambia: repetirla en cada
 *   línea convierte la vista completa en ruido.
 * - En una clase con varios idiomas, lo mismo con el idioma: una marca («EN»)
 *   donde empieza cada tramo en otro idioma.
 */

import { useEffect, useMemo, useRef } from 'react';

import type { TranscriptionSegment } from '../types/api';
import { formatTimecode } from '../utils/format';
import { languageLabel } from '../utils/languages';
import { roleClass, speakerLabel } from '../utils/speakers';

interface TranscriptViewProps {
  segments: TranscriptionSegment[];
  currentTime: number | null;
  showSpeakers: boolean;
  /** Marcar los cambios de idioma (solo en clases con más de uno). */
  showLanguages?: boolean;
  onSeek: (seconds: number) => void;
  /** Editor de cortes: boton para cortar justo antes del segmento. */
  onCutHere?: (seconds: number) => void;
}

function findActiveIndex(segments: TranscriptionSegment[], time: number): number {
  let low = 0;
  let high = segments.length - 1;
  let candidate = -1;
  while (low <= high) {
    const mid = (low + high) >> 1;
    const segment = segments[mid];
    if (segment === undefined) {
      break;
    }
    if (segment.start <= time) {
      candidate = mid;
      low = mid + 1;
    } else {
      high = mid - 1;
    }
  }
  if (candidate === -1) {
    return -1;
  }
  const found = segments[candidate];
  return found !== undefined && time <= found.end + 0.5 ? candidate : -1;
}

export function TranscriptView({
  segments,
  currentTime,
  showSpeakers,
  showLanguages = false,
  onSeek,
  onCutHere,
}: TranscriptViewProps) {
  const activeIndex = useMemo(
    () => (currentTime === null ? -1 : findActiveIndex(segments, currentTime)),
    [segments, currentTime],
  );
  const activeRef = useRef<HTMLDivElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // Solo se desplaza la lista, nunca la página: `scrollIntoView` movería
    // también la ventana y arrastraría al usuario hasta la transcripción.
    const active = activeRef.current;
    const container = containerRef.current;
    if (!active || !container) {
      return;
    }
    const box = container.getBoundingClientRect();
    const item = active.getBoundingClientRect();
    if (item.top >= box.top && item.bottom <= box.bottom) {
      return;
    }
    const offset = item.top - box.top - box.height / 2 + item.height / 2;
    container.scrollTo({ top: container.scrollTop + offset, behavior: 'smooth' });
  }, [activeIndex]);

  if (segments.length === 0) {
    return <p className="field__hint">No hay segmentos en esta vista.</p>;
  }

  return (
    <div ref={containerRef} className="transcript transcript--full">
      {segments.map((segment, position) => {
        const previous = position > 0 ? segments[position - 1] : undefined;
        const speakerChanged = previous === undefined || previous.speaker !== segment.speaker;
        const label = showSpeakers && speakerChanged ? speakerLabel(segment) : null;
        const language = segment.detected_language;
        const languageChanged =
          showLanguages &&
          language !== null &&
          (previous === undefined || previous.detected_language !== language);
        const active = position === activeIndex;
        return (
          <div
            key={segment.index}
            ref={active ? activeRef : undefined}
            className={`segment${active ? ' segment--active' : ''} ${roleClass(
              segment.speaker_role,
            )}`}
          >
            <div className="segment__meta">
              <button
                type="button"
                className="segment__time"
                onClick={() => onSeek(segment.start)}
                title="Saltar a este instante"
              >
                {formatTimecode(segment.start)}
              </button>
              {label && <span className="segment__speaker">{label}</span>}
              {languageChanged && language && (
                <span className="segment__language" title={`Tramo en ${languageLabel(language).toLocaleLowerCase('es')}`}>
                  {language.toUpperCase()}
                </span>
              )}
              {onCutHere && (
                <button
                  type="button"
                  className="segment__cut"
                  onClick={() => onCutHere(segment.start)}
                  title="Cortar justo antes de este segmento"
                  aria-label={`Cortar en ${formatTimecode(segment.start)}`}
                >
                  ✂ cortar aquí
                </button>
              )}
            </div>
            <p className="segment__text">{segment.text}</p>
          </div>
        );
      })}
    </div>
  );
}
