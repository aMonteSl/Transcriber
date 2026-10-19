/**
 * Unir varias grabaciones (biblioteca + bandeja) en una nueva, en el orden
 * elegido. Sin recodificar si son compatibles; si no, a AAC (el backend lo
 * decide y lo anota en la ficha del resultado).
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import { ErrorMessage } from '../components/ErrorMessage';
import { JobPanel } from '../components/JobPanel';
import { MergePicker } from '../components/MergePicker';
import { SaveProductDialog, type SaveProductValues } from '../components/SaveProductDialog';
import { IconArrowLeft, IconMerge } from '../components/icons';
import { reloadInbox, useInbox } from '../hooks/useInbox';
import { useLibrary } from '../hooks/useLibrary';
import { useRuntime } from '../hooks/useRuntime';
import { reloadSubjects, subjectName, useSubjects } from '../hooks/useSubjects';
import { describeApiError } from '../services/api';
import { mergeRecordings } from '../services/operations';
import type { Job, LibrarySummary } from '../types/api';

const MAX_SOURCES = 10;

export function MergePage() {
  const [params] = useSearchParams();
  const library = useLibrary();
  const inbox = useInbox();
  const { subjects } = useSubjects();
  const { health } = useRuntime();
  const runtime = health?.transcription ?? null;

  const [selected, setSelected] = useState<string[]>([]);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);

  // Preselección desde la URL (`?sources=a,b`), una sola vez.
  useEffect(() => {
    const initial = (params.get('sources') ?? '')
      .split(',')
      .map((value) => value.trim())
      .filter(Boolean);
    if (initial.length > 0) {
      setSelected(initial.slice(0, MAX_SOURCES));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const candidates = useMemo<LibrarySummary[]>(() => {
    const seen = new Set<string>();
    const all = [...library.transcriptions, ...inbox.recordings];
    return all.filter((item) => {
      if (seen.has(item.id) || item.job_id !== null) {
        return false;
      }
      seen.add(item.id);
      return true;
    });
  }, [library.transcriptions, inbox.recordings]);

  const chosen = selected
    .map((id) => candidates.find((item) => item.id === id))
    .filter((item): item is LibrarySummary => !!item);
  const allTranscribed = chosen.length > 0 && chosen.every((item) => item.transcription_status === 'transcribed');
  const first = chosen[0];

  const afterFinished = useCallback(() => {
    void reloadInbox();
    void reloadSubjects();
    library.reload();
  }, [library]);

  const handleSubmit = async (values: SaveProductValues) => {
    const product = values.products[0];
    setSubmitting(true);
    setSubmitError(null);
    try {
      const created = await mergeRecordings({
        sources: selected,
        product: product
          ? { title: product.title, subject: values.inbox ? null : product.subject || null }
          : undefined,
        inbox: values.inbox,
        reuse_transcription: values.reuseTranscription,
        transcribe_after: values.transcribeAfter,
        model: values.model,
      });
      setJob(created);
      setDialogOpen(false);
    } catch (cause: unknown) {
      setSubmitError(describeApiError(cause, 'No se pudo lanzar la unión.'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="page">
      <header className="page__header detail__header">
        <Link to={first ? `/transcriptions/${encodeURIComponent(first.id)}` : '/transcriptions'} className="detail__back">
          <IconArrowLeft size={15} />
          {first ? first.title : 'Biblioteca'}
        </Link>
        <h1 className="page__title">Unir grabaciones</h1>
        <p className="page__subtitle">
          El resultado es una clase nueva; las grabaciones originales no se modifican. Si los formatos
          difieren, se recodifica a AAC.
        </p>
      </header>

      <ErrorMessage message={library.error ?? inbox.error} />

      {job ? (
        <JobPanel
          jobId={job.id}
          initial={job}
          runtime={runtime}
          onFinished={afterFinished}
          onReset={() => setJob(null)}
          resetLabel="Unir otras grabaciones"
        />
      ) : (
        <>
          <MergePicker
            candidates={candidates}
            selected={selected}
            max={MAX_SOURCES}
            subjectName={(subjectId) => subjectName(subjects, subjectId)}
            onChange={setSelected}
          />

          <div className="form__actions">
            <button
              type="button"
              className="button button--primary"
              disabled={chosen.length < 2}
              onClick={() => {
                setSubmitError(null);
                setDialogOpen(true);
              }}
            >
              <IconMerge size={15} className="button__icon" />
              Continuar: nombrar la unión
            </button>
          </div>

          <SaveProductDialog
            open={dialogOpen}
            title="Guardar la unión"
            description="La grabación resultante es una clase nueva."
            submitLabel={`Unir ${chosen.length} grabaciones`}
            initialProducts={[
              {
                title: chosen.map((item) => item.title).join(' + ').slice(0, 200),
                subject: first?.subject ?? '',
              },
            ]}
            subjects={subjects}
            canReuse={allTranscribed}
            reuseDefault={false}
            reuseLabel="Unir también las transcripciones"
            reuseHint="Los tiempos se desplazan por la duración real de cada audio y los hablantes se reetiquetan por parte."
            models={runtime?.available_models ?? []}
            defaultModel={runtime?.model ?? 'large-v3'}
            busy={submitting}
            error={submitError}
            onSubmit={(values) => void handleSubmit(values)}
            onCancel={() => setDialogOpen(false)}
          />
        </>
      )}
    </div>
  );
}
