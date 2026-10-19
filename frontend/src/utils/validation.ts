/** Validación de archivos en cliente (el backend vuelve a validar siempre). */

import { config } from '../config/env';

export interface ValidationResult {
  valid: boolean;
  error?: string;
}

export function getExtension(filename: string): string {
  const index = filename.lastIndexOf('.');
  return index === -1 ? '' : filename.slice(index).toLowerCase();
}

export function isAllowedExtension(filename: string): boolean {
  return (config.allowedExtensions as readonly string[]).includes(getExtension(filename));
}

export function validateFile(file: File): ValidationResult {
  if (!isAllowedExtension(file.name)) {
    return {
      valid: false,
      error: `Formato no admitido. Usa: ${config.allowedExtensions.join(', ')}.`,
    };
  }

  if (file.size === 0) {
    return { valid: false, error: 'El archivo está vacío.' };
  }

  const maxBytes = config.maxUploadSizeMb * 1024 * 1024;
  if (file.size > maxBytes) {
    return { valid: false, error: `El archivo supera el máximo de ${config.maxUploadSizeMb} MB.` };
  }

  return { valid: true };
}

/** Cadena para el atributo `accept` de un `<input type="file">`. */
export const acceptAttribute = config.allowedExtensions.join(',');

/**
 * Validación de un documento para el limpiador de marcas.
 *
 * Los formatos y el límite los declara el backend (`/documents/capabilities`),
 * así que se reciben como argumento en lugar de duplicarlos aquí.
 */
export function validateDocument(
  file: File,
  extensions: readonly string[],
  maxSizeMb: number,
): ValidationResult {
  if (!extensions.includes(getExtension(file.name))) {
    return { valid: false, error: `Formato no admitido. Usa: ${extensions.join(', ')}.` };
  }

  if (file.size === 0) {
    return { valid: false, error: 'El archivo está vacío.' };
  }

  if (file.size > maxSizeMb * 1024 * 1024) {
    return { valid: false, error: `El documento supera el máximo de ${maxSizeMb} MB.` };
  }

  return { valid: true };
}
