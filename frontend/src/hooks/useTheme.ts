/**
 * Estado del tema: preferencia elegida y tema efectivo.
 *
 * Vive en un pequeño almacén de módulo (no en `useState`) porque el selector
 * aparece en dos sitios —barra lateral y Ajustes— y ambos deben ver siempre lo
 * mismo. `useSyncExternalStore` los mantiene sincronizados sin envolver la
 * aplicación en otro proveedor.
 */

import { useSyncExternalStore } from 'react';

import {
  type ResolvedTheme,
  type ThemePreference,
  applyPreference,
  readStoredPreference,
  resolveTheme,
  storePreference,
  watchSystemTheme,
} from '../config/theme';

interface ThemeState {
  /** Lo que ha elegido el usuario: `system`, `light` o `dark`. */
  preference: ThemePreference;
  /** Lo que se está viendo de verdad. */
  theme: ResolvedTheme;
}

const listeners = new Set<() => void>();
let state: ThemeState = { preference: 'system', theme: 'light' };
let initialised = false;
let stopWatching: (() => void) | null = null;

function emit(): void {
  for (const listener of listeners) {
    listener();
  }
}

/** Con `system`, seguir al sistema mientras la aplicación está abierta. */
function watchIfSystem(preference: ThemePreference): void {
  stopWatching?.();
  stopWatching = null;
  if (preference !== 'system') {
    return;
  }
  stopWatching = watchSystemTheme((theme) => {
    state = { ...state, theme };
    emit();
  });
}

function initialise(): void {
  if (initialised) {
    return;
  }
  initialised = true;
  // El script en línea de `index.html` ya aplicó la preferencia guardada antes
  // del primer pintado; aquí solo se recupera y se vuelve a aplicar (idempotente).
  const preference = readStoredPreference();
  state = { preference, theme: resolveTheme(preference) };
  applyPreference(preference);
  watchIfSystem(preference);
}

function subscribe(listener: () => void): () => void {
  initialise();
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function getSnapshot(): ThemeState {
  initialise();
  return state;
}

export function setThemePreference(preference: ThemePreference): void {
  applyPreference(preference);
  storePreference(preference);
  state = { preference, theme: resolveTheme(preference) };
  watchIfSystem(preference);
  emit();
}

export function useTheme(): ThemeState & { setPreference: (value: ThemePreference) => void } {
  const current = useSyncExternalStore(subscribe, getSnapshot);
  return { ...current, setPreference: setThemePreference };
}
