/**
 * Limpiador de marcas invisibles.
 *
 * Apartado independiente del resto de la aplicación: no crea clases, no toca
 * la biblioteca y no guarda nada. Subes un documento, se analiza, se limpia y
 * se descarga. Al salir de la página no queda rastro ni aquí ni en el servidor.
 *
 * Estados: READY (elegir documento y opciones), ANALYZED (informe de lo que
 * hay, sin tocar el documento) y CLEANED (informe + descarga disponible).
 */

import { useCallback, useEffect, useMemo, useState } from 'react';

import { ErrorMessage } from '../components/ErrorMessage';
import { FileDropzone } from '../components/FileDropzone';
import { Notice } from '../components/Notice';
import {
  IconAlert,
  IconCheck,
  IconDownload,
  IconEraser,
  IconFileText,
  IconSparkles,
} from '../components/icons';
import { describeApiError } from '../services/api';
import { analyzeDocument, cleanDocument, fetchSanitizeCapabilities } from '../services/documents';
import type {
  CleanedDocument,
  SanitizeCapabilities,
  SanitizeOptions,
  SanitizeReport,
} from '../types/api';
import { formatBytes } from '../utils/format';
import {
  describeSamples,
  markHint,
  markLabel,
  markOption,
  markOutcome,
  summarizeReport,
} from '../utils/marks';
import { validateDocument } from '../utils/validation';

/** Lo seguro por defecto: quita lo invisible y los metadatos, no el texto. */
const DEFAULT_OPTIONS: SanitizeOptions = {
  removeInvisible: true,
  normalizeSpaces: true,
  normalizePunctuation: false,
  normalizeHomoglyphs: false,
  stripMetadata: true,
  removeHiddenContent: true,
  removeWhiteText: false,
};

interface OptionDescriptor {
  key: keyof SanitizeOptions;
  label: string;
  hint: string;
  /** Las que cambian el texto que se lee van agrupadas aparte. */
  rewrites?: boolean;
}

const OPTIONS: OptionDescriptor[] = [
  {
    key: 'removeInvisible',
    label: 'Caracteres invisibles',
    hint: 'Ancho cero, selectores de variación, etiquetas y controles de dirección.',
  },
  {
    key: 'normalizeSpaces',
    label: 'Espacios especiales',
    hint: 'Espacios no separables o finos pasan a ser espacios normales.',
  },
  {
    key: 'stripMetadata',
    label: 'Metadatos del archivo',
    hint: 'Autor, empresa, programa generador, rutas de tu disco e identificadores de edición.',
  },
  {
    key: 'removeHiddenContent',
    label: 'Contenido oculto',
    hint: 'Texto oculto, revisiones, comentarios, anotaciones y scripts incrustados.',
  },
  {
    key: 'normalizePunctuation',
    label: 'Puntuación a ASCII',
    hint: 'Convierte rayas y comillas curvas. En español suelen ser correctas: actívalo solo si las quieres fuera.',
    rewrites: true,
  },
  {
    key: 'normalizeHomoglyphs',
    label: 'Letras de otro alfabeto',
    hint: 'Devuelve a su letra latina los caracteres cirílicos, griegos o estilizados infiltrados en palabras normales.',
    rewrites: true,
  },
  {
    key: 'removeWhiteText',
    label: 'Texto en blanco',
    hint: 'Borra los fragmentos escritos en blanco. Ojo: sobre un fondo oscuro o una imagen son texto que se lee.',
    rewrites: true,
  },
];

/** Respaldo si el backend no contesta: solo para poder mostrar la página. */
const FALLBACK: SanitizeCapabilities = {
  extensions: ['.docx', '.jpg', '.md', '.odt', '.pdf', '.png', '.svg', '.txt'],
  max_size_mb: 25,
  ruleset: 'v1',
  rewrites_text: [],
};

export function DocumentCleanerPage() {
  const [capabilities, setCapabilities] = useState<SanitizeCapabilities | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [options, setOptions] = useState<SanitizeOptions>(DEFAULT_OPTIONS);
  const [report, setReport] = useState<SanitizeReport | null>(null);
  const [cleaned, setCleaned] = useState<CleanedDocument | null>(null);
  const [busy, setBusy] = useState<'analyze' | 'clean' | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchSanitizeCapabilities(controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) {
          setCapabilities(value);
        }
      })
      .catch(() => {
        // Una peticion cancelada (el doble montaje de React en desarrollo) no
        // es un fallo: si se tratara como tal, pisaria la respuesta buena.
        if (!controller.signal.aborted) {
          setCapabilities(FALLBACK);
        }
      });
    return () => controller.abort();
  }, []);

  const limits = capabilities ?? FALLBACK;

  // La URL del documento limpio se crea al vuelo y se revoca al cambiar de
  // documento: el fichero vive solo en la memoria del navegador.
  const downloadUrl = useMemo(
    () => (cleaned ? URL.createObjectURL(cleaned.blob) : null),
    [cleaned],
  );
  useEffect(() => {
    return () => {
      if (downloadUrl) {
        URL.revokeObjectURL(downloadUrl);
      }
    };
  }, [downloadUrl]);

  const validate = useCallback(
    (candidate: File) => validateDocument(candidate, limits.extensions, limits.max_size_mb),
    [limits.extensions, limits.max_size_mb],
  );

  const pick = (next: File | null) => {
    setFile(next);
    setReport(null);
    setCleaned(null);
    setError(null);
  };

  const toggle = (key: keyof SanitizeOptions) => {
    setOptions((current) => ({ ...current, [key]: !current[key] }));
    // El informe anterior se calculó con otras opciones: deja de ser válido.
    setReport(null);
    setCleaned(null);
  };

  const analyze = async () => {
    if (!file) {
      return;
    }
    setBusy('analyze');
    setError(null);
    try {
      setReport(await analyzeDocument(file, options));
      setCleaned(null);
    } catch (cause: unknown) {
      setError(describeApiError(cause, 'No se ha podido analizar el documento.'));
    } finally {
      setBusy(null);
    }
  };

  const clean = async (using: SanitizeOptions = options) => {
    if (!file) {
      return;
    }
    setBusy('clean');
    setError(null);
    try {
      const result = await cleanDocument(file, using);
      setCleaned(result);
      setReport(result.report);
    } catch (cause: unknown) {
      setError(describeApiError(cause, 'No se ha podido limpiar el documento.'));
    } finally {
      setBusy(null);
    }
  };

  /** Activa la casilla que gobierna una familia y vuelve a limpiar. */
  const cleanAlso = async (key: keyof SanitizeOptions | null) => {
    if (!key) {
      return;
    }
    const next = { ...options, [key]: true };
    setOptions(next);
    await clean(next);
  };

  return (
    <div className="page page--narrow">
      <header className="page__header">
        <h1 className="page__title">Limpiador de documentos</h1>
        <p className="page__subtitle">
          Quita los caracteres invisibles, los metadatos y el contenido oculto de un documento.
          Se procesa en memoria: no se guarda en el servidor ni se asocia a ninguna clase.
        </p>
      </header>

      <section className="panel">
        <header className="panel__header">
          <h2 className="panel__title">Documento</h2>
          <span className="panel__subtitle">máximo {limits.max_size_mb} MB</span>
        </header>

        <FileDropzone
          file={file}
          label="Documento"
          prompt="Arrastra el documento aquí"
          extensions={limits.extensions}
          hint="o haz clic para elegir: PDF, Word, LibreOffice, imágenes, texto y hojas de cálculo"
          validate={validate}
          icon={IconFileText}
          disabled={busy !== null}
          onSelect={pick}
          onInvalid={(message) => {
            pick(null);
            setError(message);
          }}
        />

        <fieldset className="cleaner__options">
          <legend className="field__label">Qué se limpia</legend>
          {OPTIONS.filter((option) => !option.rewrites).map((option) => (
            <label key={option.key} className="checkbox">
              <input
                type="checkbox"
                checked={options[option.key]}
                disabled={busy !== null}
                onChange={() => toggle(option.key)}
              />
              <span className="checkbox__label">{option.label}</span>
              <span className="checkbox__hint">{option.hint}</span>
            </label>
          ))}

          <p className="field__hint cleaner__warning">
            Estas dos cambian el texto que se lee. En español la raya de diálogo y las comillas
            «latinas» son correctas, así que vienen desactivadas.
          </p>
          {OPTIONS.filter((option) => option.rewrites).map((option) => (
            <label key={option.key} className="checkbox">
              <input
                type="checkbox"
                checked={options[option.key]}
                disabled={busy !== null}
                onChange={() => toggle(option.key)}
              />
              <span className="checkbox__label">{option.label}</span>
              <span className="checkbox__hint">{option.hint}</span>
            </label>
          ))}
        </fieldset>

        <div className="form__actions">
          <button
            type="button"
            className="button button--primary"
            disabled={!file || busy !== null}
            onClick={() => void clean()}
          >
            <IconEraser size={15} className="button__icon" />
            {busy === 'clean' ? 'Limpiando…' : 'Limpiar documento'}
          </button>
          <button
            type="button"
            className="button button--ghost"
            disabled={!file || busy !== null}
            onClick={() => void analyze()}
          >
            <IconSparkles size={15} className="button__icon" />
            {busy === 'analyze' ? 'Analizando…' : 'Solo analizar'}
          </button>
        </div>

      </section>

      <ErrorMessage message={error} />

      {report && (
        <section className="panel" aria-live="polite">
          <header className="panel__header">
            <h2 className="panel__title">{cleaned ? 'Documento limpio' : 'Informe'}</h2>
            <span className={`badge badge--${report.clean ? 'completed' : 'processing'}`}>
              {report.clean ? <IconCheck size={13} /> : <IconAlert size={13} />}
              {report.clean ? 'Sin marcas' : `${report.total} marcas`}
            </span>
          </header>

          <p className="progress__filename">{summarizeReport(report.total, report.removed)}</p>
          <p className="field__hint">
            {formatBytes(report.size_bytes)}
            {report.cleaned_size_bytes !== null && ` → ${formatBytes(report.cleaned_size_bytes)}`}
            {report.ruleset && ` · reglas ${report.ruleset}`}
          </p>

          {report.findings.length > 0 && (
            <ul className="cleaner__findings">
              {report.findings.map((finding) => (
                <li
                  key={finding.kind}
                  className={`cleaner__finding${finding.removed ? '' : ' cleaner__finding--kept'}`}
                >
                  <span className="cleaner__finding-head">
                    <strong>{markLabel(finding.kind)}</strong>
                    <span className="cleaner__count">{finding.count}</span>
                    <span className={`badge badge--${finding.removed ? 'completed' : 'queued'}`}>
                      {finding.removed ? <IconCheck size={12} /> : <IconAlert size={12} />}
                      {finding.removed ? 'eliminado' : 'se queda'}
                    </span>
                  </span>
                  <span className="cleaner__finding-hint">{markHint(finding.kind)}</span>
                  <span className="cleaner__finding-outcome">{markOutcome(finding)}</span>
                  {finding.samples.length > 0 && (
                    <span className="mono cleaner__samples">{describeSamples(finding)}</span>
                  )}
                  {!finding.removed && markOption(finding.kind) && (
                    <button
                      type="button"
                      className="button button--link cleaner__fix"
                      disabled={busy !== null}
                      onClick={() => void cleanAlso(markOption(finding.kind))}
                    >
                      <IconEraser size={13} className="button__icon" />
                      Quitarlo también
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}

          {report.notes.map((note) => (
            <Notice key={note} kind="info" message={note} />
          ))}

          {cleaned && downloadUrl ? (
            <div className="export">
              <a className="button button--primary" href={downloadUrl} download={cleaned.filename}>
                <IconDownload size={15} className="button__icon" />
                Descargar {cleaned.filename}
              </a>
              <button type="button" className="button button--ghost" onClick={() => pick(null)}>
                Limpiar otro
              </button>
            </div>
          ) : (
            <p className="field__hint">
              El documento no se ha modificado todavía. Pulsa «Limpiar documento» para
              descargarlo sin estas marcas.
            </p>
          )}
        </section>
      )}

      <section className="panel panel--flush">
        <header className="panel__header">
          <h2 className="panel__title">Qué no hace</h2>
        </header>
        <p className="field__hint">
          Se eliminan marcas que están en el fichero: caracteres invisibles, metadatos, texto
          oculto, comentarios y revisiones. Es determinista y verificable, y el informe te dice
          exactamente qué había.
        </p>
        <p className="field__hint">
          No se eliminan las marcas de agua estadísticas que algunos modelos de IA incorporan en
          la elección de las palabras: no viven en caracteres ni en metadatos, y quitarlas
          exigiría reescribir el texto con otra IA, degradando el contenido y sin garantía
          ninguna. Ninguna herramienta puede prometer eso honestamente.
        </p>
      </section>
    </div>
  );
}
