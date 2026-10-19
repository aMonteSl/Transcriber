/**
 * Forma de onda de una grabación sobre `<canvas>`, con cabeza lectora,
 * marcadores arrastrables (cortes) y tramos con bordes arrastrables.
 *
 * - Clic: saltar a ese instante. Doble clic: añadir un marcador (si se admite).
 * - Los marcadores y los bordes de los tramos se arrastran con el ratón o se
 *   mueven con las flechas del teclado (1 s; con Mayús, 0,1 s).
 * - Zoom con los botones o con Ctrl + rueda; la pista se desplaza en horizontal.
 *
 * Los picos vienen del backend (`GET /transcriptions/{id}/waveform`), ya
 * reducidos a unos 2000 cubos: aquí solo se pintan.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import type { Waveform as WaveformData } from '../types/api';
import { formatClock } from '../utils/format';
import { clampTime } from '../utils/timecode';

export interface WaveformMarker {
  id: string;
  time: number;
  label?: string;
}

export interface WaveformRange {
  id: string;
  start: number;
  end: number;
  label?: string;
}

interface WaveformProps {
  waveform: WaveformData | null;
  /** Duración de referencia (segundos); la forma de onda se escala a ella. */
  duration: number;
  currentTime: number | null;
  markers?: WaveformMarker[];
  ranges?: WaveformRange[];
  loading?: boolean;
  error?: string | null;
  height?: number;
  onSeek?: (seconds: number) => void;
  onMarkerChange?: (id: string, seconds: number) => void;
  onRangeChange?: (id: string, range: [number, number]) => void;
  onAddMarker?: (seconds: number) => void;
}

const ZOOM_LEVELS = [1, 2, 4, 8, 16, 32] as const;

function cssColor(name: string, fallback: string): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

function axisStep(duration: number, zoom: number): number {
  const candidates = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600];
  const target = duration / (8 * zoom);
  return candidates.find((step) => step >= target) ?? 3600;
}

export function Waveform({
  waveform,
  duration,
  currentTime,
  markers = [],
  ranges = [],
  loading = false,
  error = null,
  height = 96,
  onSeek,
  onMarkerChange,
  onRangeChange,
  onAddMarker,
}: WaveformProps) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [zoom, setZoom] = useState<number>(1);
  const [trackWidth, setTrackWidth] = useState(0);
  const total = duration > 0 ? duration : (waveform?.duration ?? 0);

  // Ancho real de la pista (cambia con la ventana y con el zoom).
  useEffect(() => {
    const track = trackRef.current;
    if (!track) {
      return;
    }
    const observer = new ResizeObserver(() => setTrackWidth(track.clientWidth));
    observer.observe(track);
    setTrackWidth(track.clientWidth);
    return () => observer.disconnect();
  }, []);

  // Pintado de los picos.
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || trackWidth === 0) {
      return;
    }
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.floor(trackWidth * ratio);
    canvas.height = Math.floor(height * ratio);
    const context = canvas.getContext('2d');
    if (!context) {
      return;
    }
    context.scale(ratio, ratio);
    context.clearRect(0, 0, trackWidth, height);

    const peaks = waveform?.peaks ?? [];
    if (peaks.length === 0) {
      return;
    }
    const accent = cssColor('--accent', '#3055e8');
    const middle = height / 2;
    const columns = Math.max(1, Math.floor(trackWidth));
    context.fillStyle = accent;
    for (let x = 0; x < columns; x += 1) {
      const from = Math.floor((x / columns) * peaks.length);
      const to = Math.max(from + 1, Math.floor(((x + 1) / columns) * peaks.length));
      let peak = 0;
      for (let index = from; index < to && index < peaks.length; index += 1) {
        peak = Math.max(peak, peaks[index] ?? 0);
      }
      const bar = Math.max(1, peak * (height - 6));
      context.fillRect(x, middle - bar / 2, 1, bar);
    }
  }, [waveform, trackWidth, height]);

  const timeAt = useCallback(
    (clientX: number): number => {
      const track = trackRef.current;
      if (!track || total <= 0) {
        return 0;
      }
      const rect = track.getBoundingClientRect();
      const fraction = (clientX - rect.left) / rect.width;
      return clampTime(fraction * total, total);
    },
    [total],
  );

  const percent = (seconds: number): string =>
    total > 0 ? `${(clampTime(seconds, total) / total) * 100}%` : '0%';

  const dragging = useRef<{ kind: 'marker' | 'start' | 'end'; id: string } | null>(null);

  const beginDrag = (event: React.PointerEvent<HTMLElement>, kind: 'marker' | 'start' | 'end', id: string) => {
    event.preventDefault();
    event.stopPropagation();
    dragging.current = { kind, id };
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const moveDrag = (event: React.PointerEvent<HTMLElement>) => {
    const current = dragging.current;
    if (!current) {
      return;
    }
    const seconds = timeAt(event.clientX);
    if (current.kind === 'marker') {
      onMarkerChange?.(current.id, seconds);
      return;
    }
    const range = ranges.find((item) => item.id === current.id);
    if (!range) {
      return;
    }
    if (current.kind === 'start') {
      onRangeChange?.(current.id, [Math.min(seconds, range.end), range.end]);
    } else {
      onRangeChange?.(current.id, [range.start, Math.max(seconds, range.start)]);
    }
  };

  const endDrag = (event: React.PointerEvent<HTMLElement>) => {
    if (dragging.current) {
      dragging.current = null;
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  };

  const nudge = (event: React.KeyboardEvent, current: number, apply: (value: number) => void) => {
    const step = event.shiftKey ? 0.1 : 1;
    if (event.key === 'ArrowLeft') {
      event.preventDefault();
      apply(clampTime(current - step, total));
    } else if (event.key === 'ArrowRight') {
      event.preventDefault();
      apply(clampTime(current + step, total));
    }
  };

  const ticks = useMemo(() => {
    if (total <= 0) {
      return [];
    }
    const step = axisStep(total, zoom);
    const values: number[] = [];
    for (let value = 0; value < total; value += step) {
      values.push(value);
    }
    return values;
  }, [total, zoom]);

  const changeZoom = (direction: 1 | -1) => {
    const index = ZOOM_LEVELS.indexOf(zoom as (typeof ZOOM_LEVELS)[number]);
    const next = ZOOM_LEVELS[Math.min(ZOOM_LEVELS.length - 1, Math.max(0, index + direction))];
    if (next !== undefined) {
      setZoom(next);
    }
  };

  // Mantener la cabeza lectora a la vista cuando hay zoom.
  useEffect(() => {
    const scroller = scrollRef.current;
    const track = trackRef.current;
    if (!scroller || !track || currentTime === null || total <= 0 || zoom === 1) {
      return;
    }
    const x = (clampTime(currentTime, total) / total) * track.clientWidth;
    if (x < scroller.scrollLeft || x > scroller.scrollLeft + scroller.clientWidth) {
      scroller.scrollTo({ left: Math.max(0, x - scroller.clientWidth / 2), behavior: 'smooth' });
    }
  }, [currentTime, total, zoom]);

  return (
    <div className="waveform">
      <div className="waveform__toolbar">
        <span className="waveform__hint">
          {loading
            ? 'Calculando la forma de onda...'
            : error
              ? error
              : onAddMarker
                ? 'Clic: ir a ese instante · doble clic: añadir un corte · arrastra los marcadores'
                : 'Clic: ir a ese instante'}
        </span>
        <div className="waveform__zoom" role="group" aria-label="Zoom">
          <button type="button" className="button button--ghost" onClick={() => changeZoom(-1)} disabled={zoom === 1} aria-label="Alejar">
            −
          </button>
          <span className="mono">{zoom}×</span>
          <button type="button" className="button button--ghost" onClick={() => changeZoom(1)} disabled={zoom === 32} aria-label="Acercar">
            +
          </button>
        </div>
      </div>

      <div
        ref={scrollRef}
        className="waveform__scroll"
        onWheel={(event) => {
          if (event.ctrlKey) {
            event.preventDefault();
            changeZoom(event.deltaY < 0 ? 1 : -1);
          }
        }}
      >
        <div
          ref={trackRef}
          className="waveform__track"
          style={{ width: `${zoom * 100}%`, height }}
          onClick={(event) => onSeek?.(timeAt(event.clientX))}
          onDoubleClick={(event) => {
            if (onAddMarker) {
              event.preventDefault();
              onAddMarker(timeAt(event.clientX));
            }
          }}
          onPointerMove={moveDrag}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
        >
          <canvas ref={canvasRef} className="waveform__canvas" style={{ height }} />

          {ranges.map((range) => (
            <div
              key={range.id}
              className="waveform__range"
              style={{ left: percent(range.start), width: `${((clampTime(range.end, total) - clampTime(range.start, total)) / Math.max(total, 1)) * 100}%` }}
              title={range.label}
            >
              <button
                type="button"
                className="waveform__edge waveform__edge--start"
                aria-label={`Inicio del tramo ${range.label ?? ''} (${formatClock(range.start)})`}
                onPointerDown={(event) => beginDrag(event, 'start', range.id)}
                onPointerMove={moveDrag}
                onPointerUp={endDrag}
                onClick={(event) => event.stopPropagation()}
                onKeyDown={(event) =>
                  nudge(event, range.start, (value) =>
                    onRangeChange?.(range.id, [Math.min(value, range.end), range.end]),
                  )
                }
              />
              <button
                type="button"
                className="waveform__edge waveform__edge--end"
                aria-label={`Fin del tramo ${range.label ?? ''} (${formatClock(range.end)})`}
                onPointerDown={(event) => beginDrag(event, 'end', range.id)}
                onPointerMove={moveDrag}
                onPointerUp={endDrag}
                onClick={(event) => event.stopPropagation()}
                onKeyDown={(event) =>
                  nudge(event, range.end, (value) =>
                    onRangeChange?.(range.id, [range.start, Math.max(value, range.start)]),
                  )
                }
              />
            </div>
          ))}

          {markers.map((marker) => (
            <button
              key={marker.id}
              type="button"
              className="waveform__marker"
              style={{ left: percent(marker.time) }}
              aria-label={`Corte ${marker.label ?? ''} en ${formatClock(marker.time)}`}
              title={formatClock(marker.time)}
              onPointerDown={(event) => beginDrag(event, 'marker', marker.id)}
              onPointerMove={moveDrag}
              onPointerUp={endDrag}
              onClick={(event) => event.stopPropagation()}
              onKeyDown={(event) =>
                nudge(event, marker.time, (value) => onMarkerChange?.(marker.id, value))
              }
            >
              <span className="waveform__marker-label">{marker.label ?? '✂'}</span>
            </button>
          ))}

          {currentTime !== null && total > 0 && (
            <div className="waveform__playhead" style={{ left: percent(currentTime) }} />
          )}
        </div>
        <div className="waveform__axis" style={{ width: `${zoom * 100}%` }}>
          {ticks.map((value) => (
            <span key={value} style={{ left: percent(value) }}>
              {formatClock(value)}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
