/** Servicio de asignaturas. */

import { api } from './api';
import type {
  Subject,
  SubjectCreateInput,
  SubjectDeleteResponse,
  SubjectListResponse,
  SubjectUpdateInput,
} from '../types/api';

export async function fetchSubjects(signal?: AbortSignal): Promise<Subject[]> {
  const response = await api.get<SubjectListResponse>('/subjects', signal);
  return response.subjects;
}

/** Crea la asignatura; el identificador lo decide el backend a partir del nombre. */
export function createSubject(input: SubjectCreateInput, signal?: AbortSignal): Promise<Subject> {
  return api.postJson<Subject>('/subjects', input, signal);
}

export function updateSubject(
  subjectId: string,
  input: SubjectUpdateInput,
  signal?: AbortSignal,
): Promise<Subject> {
  return api.patchJson<Subject>(`/subjects/${encodeURIComponent(subjectId)}`, input, signal);
}

/** Envía la asignatura y todas sus clases a la papelera (un lote restaurable). */
export function deleteSubject(
  subjectId: string,
  signal?: AbortSignal,
): Promise<SubjectDeleteResponse> {
  return api.remove<SubjectDeleteResponse>(`/subjects/${encodeURIComponent(subjectId)}`, signal);
}
