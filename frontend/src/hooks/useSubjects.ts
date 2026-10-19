/**
 * Asignaturas compartidas por toda la aplicación.
 *
 * La lista aparece en la barra lateral, en los formularios y en la biblioteca:
 * si cada componente la cargara por su cuenta, crear o borrar una asignatura
 * dejaría a los demás desactualizados. Vive en un almacén de módulo (el mismo
 * patrón que `useTheme`) y `reloadSubjects()` es la única forma de invalidarla:
 * se llama tras crear, editar o borrar una asignatura y tras borrar o restaurar
 * una clase (cambian los contadores).
 */

import { useSyncExternalStore } from 'react';

import { fetchSubjects } from '../services/subjects';
import type { Subject } from '../types/api';

interface SubjectsState {
  subjects: Subject[];
  loading: boolean;
  error: string | null;
}

const listeners = new Set<() => void>();
let state: SubjectsState = { subjects: [], loading: true, error: null };
let started = false;
let inFlight: Promise<void> | null = null;

function setState(next: Partial<SubjectsState>): void {
  state = { ...state, ...next };
  for (const listener of listeners) {
    listener();
  }
}

/** Vuelve a pedir las asignaturas al backend. Las peticiones en vuelo se comparten. */
export function reloadSubjects(): Promise<void> {
  if (inFlight) {
    return inFlight;
  }
  setState({ loading: true });
  inFlight = fetchSubjects()
    .then((subjects) => setState({ subjects, loading: false, error: null }))
    .catch((cause: unknown) => {
      setState({
        loading: false,
        error:
          cause instanceof Error ? cause.message : 'No se pudieron cargar las asignaturas.',
      });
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
    void reloadSubjects();
  }
  return () => {
    listeners.delete(listener);
  };
}

function getSnapshot(): SubjectsState {
  return state;
}

export interface UseSubjectsResult extends SubjectsState {
  reload: () => Promise<void>;
}

export function useSubjects(): UseSubjectsResult {
  const current = useSyncExternalStore(subscribe, getSnapshot, getSnapshot);
  return { ...current, reload: reloadSubjects };
}

/** Nombre legible de una asignatura; el id si (ya) no existe. */
export function subjectName(subjects: Subject[], subjectId: string | null): string | null {
  if (!subjectId) {
    return null;
  }
  return subjects.find((subject) => subject.id === subjectId)?.name ?? subjectId;
}
