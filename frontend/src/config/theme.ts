/**
 * Tema claro / oscuro.
 *
 * Tres preferencias posibles: `system` (por defecto, sigue al sistema
 * operativo), `light` y `dark`. La elección se guarda en `localStorage` y se
 * refleja en el atributo `data-theme` del `<html>`:
 *
 *   - `system` -> se quita el atributo y manda `prefers-color-scheme` (CSS);
 *   - `light` / `dark` -> se fija el atributo y gana sobre el sistema.
 *
 * El mismo criterio está replicado en un script en línea de `index.html` para
 * aplicar el tema antes del primer pintado y evitar un parpadeo blanco.
 */

export type ThemePreference = 'system' | 'light' | 'dark';
export type ResolvedTheme = 'light' | 'dark';

export const THEME_STORAGE_KEY = 'class-transcriber:theme';

export const THEME_PREFERENCES: readonly ThemePreference[] = ['system', 'light', 'dark'];

const DARK_QUERY = '(prefers-color-scheme: dark)';

function isPreference(value: unknown): value is ThemePreference {
  return value === 'system' || value === 'light' || value === 'dark';
}

/** Preferencia guardada; `system` si no hay ninguna o el almacenamiento falla. */
export function readStoredPreference(): ThemePreference {
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    return isPreference(stored) ? stored : 'system';
  } catch {
    return 'system';
  }
}

/** Guarda la preferencia. Un almacenamiento bloqueado no debe romper nada. */
export function storePreference(preference: ThemePreference): void {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, preference);
  } catch {
    // Modo privado o cookies bloqueadas: el tema vale solo para esta sesión.
  }
}

/** Tema que pide el sistema operativo ahora mismo. */
export function systemTheme(): ResolvedTheme {
  return window.matchMedia?.(DARK_QUERY).matches ? 'dark' : 'light';
}

/** Tema efectivo a partir de la preferencia. */
export function resolveTheme(preference: ThemePreference): ResolvedTheme {
  return preference === 'system' ? systemTheme() : preference;
}

/** Escribe la preferencia en el `<html>` para que la apliquen los tokens CSS. */
export function applyPreference(preference: ThemePreference): void {
  const root = document.documentElement;
  if (preference === 'system') {
    root.removeAttribute('data-theme');
  } else {
    root.setAttribute('data-theme', preference);
  }
}

/** Observa los cambios de tema del sistema. Devuelve la función de baja. */
export function watchSystemTheme(onChange: (theme: ResolvedTheme) => void): () => void {
  const media = window.matchMedia?.(DARK_QUERY);
  if (!media) {
    return () => undefined;
  }
  const listener = (event: MediaQueryListEvent) => onChange(event.matches ? 'dark' : 'light');
  media.addEventListener('change', listener);
  return () => media.removeEventListener('change', listener);
}
