/** Servicio de la papelera: lo borrado se puede recuperar hasta que caduque. */

import { api } from './api';
import type { TrashEntry, TrashListResponse } from '../types/api';

export function fetchTrash(signal?: AbortSignal): Promise<TrashListResponse> {
  return api.get<TrashListResponse>('/trash', signal);
}

/** Devuelve la clase o la asignatura a su sitio. 409 si algo ocupa ya su id. */
export function restoreTrashEntry(entryId: string, signal?: AbortSignal): Promise<TrashEntry> {
  return api.post<TrashEntry>(`/trash/${encodeURIComponent(entryId)}/restore`, signal);
}

/** Elimina definitivamente una entrada. */
export function purgeTrashEntry(entryId: string, signal?: AbortSignal): Promise<void> {
  return api.remove<void>(`/trash/${encodeURIComponent(entryId)}`, signal);
}

/** Vacía la papelera entera. */
export function emptyTrash(signal?: AbortSignal): Promise<void> {
  return api.remove<void>('/trash', signal);
}
