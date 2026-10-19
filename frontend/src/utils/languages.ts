/** Nombres y opciones de idioma de las transcripciones. */

import type { LanguageShare } from '../types/api';

/** Idiomas que se ofrecen para imponer uno a toda la grabación. */
export const LANGUAGE_CHOICES = ['es', 'en', 'fr', 'de', 'it', 'pt', 'ca', 'gl', 'eu'] as const;

let displayNames: Intl.DisplayNames | null | undefined;

function names(): Intl.DisplayNames | null {
  if (displayNames === undefined) {
    try {
      displayNames = new Intl.DisplayNames(['es'], { type: 'language' });
    } catch {
      displayNames = null;
    }
  }
  return displayNames;
}

/** `en` -> «inglés». Si el navegador no lo sabe, el código tal cual. */
export function languageName(code: string): string {
  try {
    const name = names()?.of(code);
    return name && name !== code ? name : code;
  } catch {
    return code;
  }
}

/** `en` -> «Inglés». */
export function languageLabel(code: string): string {
  const name = languageName(code);
  return name.charAt(0).toLocaleUpperCase('es') + name.slice(1);
}

/** «español 72 % · inglés 28 %». */
export function formatLanguageShares(shares: LanguageShare[]): string {
  return shares.map((share) => `${languageName(share.code)} ${Math.round(share.share * 100)} %`).join(' · ');
}

/** «español e inglés», «español, inglés y francés». */
export function joinLanguages(codes: string[]): string {
  const named = codes.map(languageName);
  if (named.length <= 1) {
    return named.join('');
  }
  const last = named[named.length - 1] ?? '';
  const conjunction = /^h?i/i.test(last) ? 'e' : 'y';
  return `${named.slice(0, -1).join(', ')} ${conjunction} ${last}`;
}
