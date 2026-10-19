/** Servicio de trabajos en segundo plano (transcribir, operar con audio). */

import { api } from './api';
import type { Job, JobListResponse } from '../types/api';

export function fetchJob(jobId: string, signal?: AbortSignal): Promise<Job> {
  return api.get<Job>(`/jobs/${encodeURIComponent(jobId)}`, signal);
}

export async function fetchJobs(signal?: AbortSignal): Promise<Job[]> {
  const response = await api.get<JobListResponse>('/jobs', signal);
  return response.jobs;
}
