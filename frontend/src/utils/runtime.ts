/** Presentacion del runtime de transcripcion que devuelve el backend. */

import type { TranscriptionRuntime } from '../types/api';

/** `NVIDIA GeForce RTX 5060 Laptop GPU`, o `CPU` cuando no se usa la GPU. */
export function processorName(runtime: TranscriptionRuntime): string {
  if (runtime.resolved_device !== 'cuda') {
    return 'CPU';
  }
  return runtime.gpu.name ?? 'GPU NVIDIA';
}

/** `CUDA - float16` / `CPU - int8`. */
export function processorDetail(runtime: TranscriptionRuntime): string {
  const device = runtime.resolved_device === 'cuda' ? 'CUDA' : 'CPU';
  return `${device} \u00b7 ${runtime.compute_type}`;
}

export function usesGpu(runtime: TranscriptionRuntime): boolean {
  return runtime.resolved_device === 'cuda';
}
