/** Vocabulario técnico de una asignatura: texto de un área de edición <-> términos. */

const LINE_BREAK = /\r?\n/;

/** Texto con un término por línea a lista: sin vacíos ni comentarios (`#`). */
export function splitTerms(text: string): string[] {
  return text
    .split(LINE_BREAK)
    .map((line) => line.trim())
    .filter((line) => line !== '' && !line.startsWith('#'));
}
