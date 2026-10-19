/** Servicio de estado del backend (runtime de transcripcion). */

import { api } from './api';
import type { HealthResponse } from '../types/api';

export function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return api.get<HealthResponse>('/health', signal);
}
