/**
 * Con qué se va a procesar la clase.
 *
 * Toda la información viene del backend (`GET /health`): ni el nombre de la GPU
 * ni el dispositivo se escriben aquí a mano.
 */

import type { TranscriptionRuntime } from '../types/api';
import { processorDetail, processorName, usesGpu } from '../utils/runtime';
import { IconChip } from './icons';

interface EngineInfoProps {
  runtime: TranscriptionRuntime | null;
  loading: boolean;
  error: string | null;
  /** Versión compacta para mostrarla junto al progreso. */
  compact?: boolean;
  /** Modelo elegido para este trabajo (si difiere del configurado). */
  model?: string | null;
}

export function EngineInfo({ runtime, loading, error, compact = false, model = null }: EngineInfoProps) {
  if (loading) {
    return <p className="engine engine--muted">Consultando el motor de transcripción...</p>;
  }

  if (error || !runtime) {
    return (
      <p className="engine engine--muted">
        No se pudo consultar el motor de transcripción. ¿Está arrancado el backend?
      </p>
    );
  }

  const usingGpu = usesGpu(runtime);

  if (compact) {
    return (
      <div className="engine engine--compact">
        <span className={`engine__device${usingGpu ? ' engine__device--gpu' : ''}`}>
          {processorName(runtime)}
        </span>
        <span className="engine__detail">
          {model ?? runtime.model} · {processorDetail(runtime)}
        </span>
      </div>
    );
  }

  return (
    <section className="engine">
      <h3 className="engine__title">
        <IconChip size={14} />
        Motor de transcripción
      </h3>

      <dl className="details">
        <div>
          <dt>Modelo</dt>
          <dd>{model ?? runtime.model}</dd>
        </div>
        <div>
          <dt>Procesamiento</dt>
          <dd>
            <span className={usingGpu ? 'engine__device engine__device--gpu' : 'engine__device'}>
              {processorName(runtime)}
            </span>
            <span className="engine__detail">{processorDetail(runtime)}</span>
          </dd>
        </div>
      </dl>

      {runtime.fallback_reason && <p className="engine__warning">{runtime.fallback_reason}</p>}
      {!runtime.available && runtime.detail && (
        <p className="engine__warning">{runtime.detail}</p>
      )}
    </section>
  );
}
