/**
 * Servicio del limpiador de marcas invisibles.
 *
 * No hay identificadores ni URLs de descarga: el servidor no guarda el
 * documento, así que el fichero limpio llega en la respuesta del POST y vive
 * solo en la memoria del navegador.
 */

import { api } from './api';
import type {
  CleanedDocument,
  SanitizeCapabilities,
  SanitizeOptions,
  SanitizeReport,
} from '../types/api';

/** Cabecera en la que viaja el informe junto al fichero limpio. */
const REPORT_HEADER = 'X-Sanitize-Report';

function buildForm(file: File, options: SanitizeOptions): FormData {
  const form = new FormData();
  form.append('file', file);
  form.append('remove_invisible', String(options.removeInvisible));
  form.append('normalize_spaces', String(options.normalizeSpaces));
  form.append('normalize_punctuation', String(options.normalizePunctuation));
  form.append('normalize_homoglyphs', String(options.normalizeHomoglyphs));
  form.append('strip_metadata', String(options.stripMetadata));
  form.append('remove_hidden_content', String(options.removeHiddenContent));
  form.append('remove_white_text', String(options.removeWhiteText));
  return form;
}

/** Formatos admitidos y límites, tal como los declara el backend. */
export function fetchSanitizeCapabilities(signal?: AbortSignal): Promise<SanitizeCapabilities> {
  return api.get<SanitizeCapabilities>('/documents/capabilities', signal);
}

/** Qué marcas tiene el documento, sin modificarlo ni descargarlo. */
export function analyzeDocument(
  file: File,
  options: SanitizeOptions,
  signal?: AbortSignal,
): Promise<SanitizeReport> {
  return api.postForm<SanitizeReport>('/documents/analyze', buildForm(file, options), signal);
}

/** Limpia el documento y lo devuelve en memoria, con su informe. */
export async function cleanDocument(
  file: File,
  options: SanitizeOptions,
  signal?: AbortSignal,
): Promise<CleanedDocument> {
  const response = await api.postFormFile<SanitizeReport>(
    '/documents/clean',
    buildForm(file, options),
    REPORT_HEADER,
    signal,
  );

  // El informe debería venir siempre en la cabecera; si una pasarela la
  // filtrase, al menos se puede descargar el documento.
  const report: SanitizeReport =
    response.meta ??
    {
      filename: response.filename,
      extension: '',
      size_bytes: file.size,
      cleaned_size_bytes: response.blob.size,
      ruleset: '',
      total: 0,
      removed: 0,
      clean: true,
      findings: [],
      notes: ['No se ha podido leer el informe de la limpieza.'],
    };

  return { blob: response.blob, filename: response.filename, report };
}
