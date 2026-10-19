/** Validación en cliente de cortes y tramos (la misma regla que aplica el backend). */

import { formatClock } from './format';

export type Range = [number, number];

export function cutProblems(cuts: number[], duration: number, minGap: number, maxParts: number): string[] {
  const problems: string[] = [];
  const sorted = [...cuts].sort((a, b) => a - b);
  if (sorted.length === 0) {
    problems.push('Añade al menos un corte.');
  }
  if (sorted.length + 1 > maxParts) {
    problems.push(`Demasiadas partes: como máximo ${maxParts}.`);
  }
  let previous = 0;
  for (const cut of sorted) {
    if (cut < minGap || cut > duration - minGap) {
      problems.push(`El corte en ${formatClock(cut)} queda fuera del audio.`);
    } else if (cut - previous < minGap) {
      problems.push(`Dos cortes demasiado juntos alrededor de ${formatClock(cut)}.`);
    }
    previous = cut;
  }
  return problems;
}

export function rangeProblems(ranges: Range[], duration: number, minLength: number, maxRanges: number): string[] {
  const problems: string[] = [];
  if (ranges.length === 0) {
    problems.push('Añade al menos un tramo a eliminar.');
    return problems;
  }
  if (ranges.length > maxRanges) {
    problems.push(`Demasiados tramos: como máximo ${maxRanges}.`);
  }
  const sorted = [...ranges].sort((a, b) => a[0] - b[0]);
  let previousEnd = -1;
  let removed = 0;
  for (const [start, end] of sorted) {
    if (end - start < minLength) {
      problems.push(`El tramo ${formatClock(start)} - ${formatClock(end)} es demasiado corto.`);
    }
    if (end > duration + 0.05) {
      problems.push(`El tramo termina después del final del audio (${formatClock(duration)}).`);
    }
    if (start < previousEnd) {
      problems.push(`Los tramos se solapan alrededor de ${formatClock(start)}.`);
    }
    previousEnd = Math.max(previousEnd, end);
    removed += Math.max(0, end - start);
  }
  if (duration - removed < minLength) {
    problems.push('No puede eliminarse la grabación entera.');
  }
  return problems;
}

/** Duración que quedará tras el recorte. */
export function remainingSeconds(ranges: Range[], duration: number): number {
  const removed = ranges.reduce((total, [start, end]) => total + Math.max(0, end - start), 0);
  return Math.max(0, duration - removed);
}
