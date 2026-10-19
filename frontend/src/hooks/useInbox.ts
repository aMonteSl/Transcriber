/**
 * Bandeja «Grabaciones sin clasificar», compartida por la barra lateral (contador)
 * y la página de la bandeja. Mismo patrón de almacén de módulo que `useSubjects`:
 * `reloadInbox()` es la única forma de invalidarla (tras subir, clasificar,
 * operar o borrar una grabación).
 */

import { useSyncExternalStore } from 'react';

import { describeApiError } from '../services/api';
import { fetchLibrary } from '../services/transcriptions';
import type { LibrarySummary } from '../types/api';

interface InboxState {
  recordings: LibrarySummary[];
  loading: boolean;
  error: string | null;
}

const listeners = new Set<() => void>();
let state: InboxState = { recordings: [], loading: true, error: null };
let started = false;
let inFlight: Promise<void> | null = null;

function setState(next: Partial<InboxState>): void {
  state = { ...state, ...next };
  for (const listener of listeners) {
    listener();
  }
}

export function reloadInbox(): Promise<void> {
  if (inFlight) {
    return inFlight;
  }
  setState({ loading: true });
  inFlight = fetchLibrary(undefined, { inbox: true })
    .then((result) => setState({ recordings: result.transcriptions, loading: false, error: null }))
    .catch((cause: unknown) => {
      setState({ loading: false, error: describeApiError(cause, 'No se pudo cargar la bandeja.') });
    })
    .finally(() => {
      inFlight = null;
    });
  return inFlight;
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  if (!started) {
    started = true;
    void reloadInbox();
  }
  return () => {
    listeners.delete(listener);
  };
}

function getSnapshot(): InboxState {
  return state;
}

export function useInbox(): InboxState & { reload: () => Promise<void> } {
  const current = useSyncExternalStore(subscribe, getSnapshot, getSnapshot);
  return { ...current, reload: reloadInbox };
}
