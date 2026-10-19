/** Tiempos escritos a mano: `hh:mm:ss.fff` <-> segundos (misma gramática que el backend). */

/** `"1:02:31.5"` -> 3751.5, `"62:31"` -> 3751, `"3751"` -> 3751. `null` si no es válido. */
export function parseTimecode(value: string): number | null {
  const text = value.trim().replace(',', '.');
  if (!text) {
    return null;
  }
  const parts = text.split(':');
  if (parts.length > 3) {
    return null;
  }
  let seconds = 0;
  for (let index = 0; index < parts.length; index += 1) {
    const piece = (parts[index] ?? '').trim();
    if (!piece || !/^\d+(\.\d+)?$/.test(piece)) {
      return null;
    }
    const number = Number(piece);
    const isLast = index === parts.length - 1;
    if (!isLast && !Number.isInteger(number)) {
      return null;
    }
    if (!isLast && parts.length === 3 && index === 1 && number >= 60) {
      return null;
    }
    seconds = seconds * 60 + number;
  }
  if (!Number.isFinite(seconds) || seconds < 0) {
    return null;
  }
  return Math.round(seconds * 1000) / 1000;
}

/** Segundos a `HH:MM:SS.fff` (con milisegundos, para editar cortes con precisión). */
export function formatTimecodeMs(seconds: number): string {
  const totalMs = Math.max(0, Math.round(seconds * 1000));
  const hours = Math.floor(totalMs / 3_600_000);
  const minutes = Math.floor((totalMs % 3_600_000) / 60_000);
  const secs = Math.floor((totalMs % 60_000) / 1000);
  const millis = totalMs % 1000;
  return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(
    secs,
  ).padStart(2, '0')}.${String(millis).padStart(3, '0')}`;
}

/** Acota un tiempo al rango `[0, duración]`. */
export function clampTime(seconds: number, duration: number): number {
  if (!Number.isFinite(seconds)) {
    return 0;
  }
  return Math.min(Math.max(0, seconds), Math.max(0, duration));
}
