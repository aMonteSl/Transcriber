/** Servicio de operaciones de audio: dividir, recortar, unir y mejorar (202 + trabajo). */

import { api } from './api';
import type { EnhanceInput, Job, MergeInput, SplitInput, TrimInput } from '../types/api';

export function splitRecording(input: SplitInput, signal?: AbortSignal): Promise<Job> {
  return api.postJson<Job>('/operations/split', input, signal);
}

export function trimRecording(input: TrimInput, signal?: AbortSignal): Promise<Job> {
  return api.postJson<Job>('/operations/trim', input, signal);
}

export function mergeRecordings(input: MergeInput, signal?: AbortSignal): Promise<Job> {
  return api.postJson<Job>('/operations/merge', input, signal);
}

export function enhanceRecording(input: EnhanceInput, signal?: AbortSignal): Promise<Job> {
  return api.postJson<Job>('/operations/enhance', input, signal);
}
