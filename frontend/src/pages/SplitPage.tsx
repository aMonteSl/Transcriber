/**
 * Dividir una grabación en varias.
 *
 * Los cortes se eligen de tres formas: en la forma de onda (doble clic y
 * arrastrar), desde la transcripción («cortar aquí») o escribiendo el tiempo.
 * Al continuar se pregunta nombre y asignatura de cada parte; el resultado son
 * clases nuevas y la original no se toca.
 */

import { useCallback, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';

import { AudioPlayer, type AudioPlayerHandle } from '../components/AudioPlayer';
import { CutEditor } from '../components/CutEditor';
import { ErrorMessage } from '../components/ErrorMessage';
import { JobPanel } from '../components/JobPanel';
import { SaveProductDialog, type SaveProductValues } from '../components/SaveProductDialog';
import { TranscriptView } from '../components/TranscriptView';
import { Waveform } from '../components/Waveform';
import { IconArrowLeft, IconScissors } from '../components/icons';
import { useClassDetail } from '../hooks/useClassDetail';
import { reloadInbox } from '../hooks/useInbox';
import { useRuntime } from '../hooks/useRuntime';
import { reloadSubjects, useSubjects } from '../hooks/useSubjects';
import { useWaveform } from '../hooks/useWaveform';
import { describeApiError } from '../services/api';
import { splitRecording } from '../services/operations';
import { audioUrl } from '../services/transcriptions';
import type { Job } from '../types/api';
import { formatClock, formatDurationLong } from '../utils/format';
import { cutProblems } from '../utils/ranges';
import { clampTime } from '../utils/timecode';

const MIN_GAP = 1;
const MAX_PARTS = 20;

export function SplitPage() {
  const { id } = useParams<{ id: string }>();
  const { detail, loading, error } = useClassDetail(id);
  const { subjects } = useSubjects();
  const { health } = useRuntime();
  const runtime = health?.transcription ?? null;

  const [cuts, setCuts] = useState<number[]>([]);
  const [currentTime, setCurrentTime] = useState<number | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const playerRef = useRef<AudioPlayerHandle>(null);

  const hasAudio = detail?.audio !== null && detail?.audio !== undefined;
  const { waveform, loading: waveformLoading, error: waveformError } = useWaveform(
    detail && hasAudio ? detail.id : null,
  );
  const duration = detail?.audio?.duration_seconds ?? detail?.duration_seconds ?? 0;

  const sortedCuts = useMemo(() => [...cuts].sort((a, b) => a - b), [cuts]);
  const parts = useMemo(() => {
    const bounds = [0, ...sortedCuts, duration];
    return bounds.slice(0, -1).map((start, index) => [start, bounds[index + 1] ?? duration] as const);
  }, [sortedCuts, duration]);
  const problems = cutProblems(cuts, duration, MIN_GAP, MAX_PARTS);

  const afterFinished = useCallback(() => {
    void reloadInbox();
    void reloadSubjects();
  }, []);

  if (loading && !detail) {
    return (
      <div className="page">
        <div className="skeleton" style={{ height: 120 }} />
      </div>
    );
  }
  if (error || !detail) {
    return (
      <div className="page">
        <ErrorMessage message={error ?? 'No se encontró la clase.'} />
        <Link to="/transcriptions" className="button">
          <IconArrowLeft size={16} className="button__icon" />
          Volver a la biblioteca
        </Link>
      </div>
    );
  }

  const back = `/transcriptions/${encodeURIComponent(detail.id)}`;

  const handleSubmit = async (values: SaveProductValues) => {
    setSubmitting(true);
    setSubmitError(null);
    try {
      const created = await splitRecording({
        source: detail.id,
        cuts: sortedCuts,
        products: values.products.map((product) => ({
          title: product.title,
          subject: values.inbox ? null : product.subject || null,
        })),
        inbox: values.inbox,
        reuse_transcription: values.reuseTranscription,
        transcribe_after: values.transcribeAfter,
        model: values.model,
        exact: values.exact,
      });
      setJob(created);
      setDialogOpen(false);
    } catch (cause: unknown) {
      setSubmitError(describeApiError(cause, 'No se pudo lanzar la división.'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="page">
      <header className="page__header detail__header">
        <Link to={back} className="detail__back">
          <IconArrowLeft size={15} />
          {detail.title}
        </Link>
        <h1 className="page__title">Dividir «{detail.title}»</h1>
        <p className="page__subtitle">
          {formatDurationLong(duration)} · cada parte será una clase nueva; la original no se
          modifica.
        </p>
      </header>

      {job ? (
        <JobPanel
          jobId={job.id}
          initial={job}
          runtime={runtime}
          onFinished={afterFinished}
          onReset={() => setJob(null)}
          resetLabel="Dividir de otra forma"
        />
      ) : !hasAudio ? (
        <ErrorMessage message="Esta clase no conserva su grabación: no se puede dividir." />
      ) : (
        <>
          <AudioPlayer ref={playerRef} src={audioUrl(detail.id)} onTimeUpdate={setCurrentTime} />
          <Waveform
            waveform={waveform}
            duration={duration}
            currentTime={currentTime}
            loading={waveformLoading}
            error={waveformError}
            markers={sortedCuts.map((time, index) => ({ id: String(cuts.indexOf(time)), time, label: String(index + 1) }))}
            onSeek={(seconds) => playerRef.current?.seekTo(seconds)}
            onMarkerChange={(markerId, seconds) =>
              setCuts((current) =>
                current.map((time, index) => (String(index) === markerId ? clampTime(seconds, duration) : time)),
              )
            }
            onAddMarker={(seconds) =>
              setCuts((current) => (current.length + 1 < MAX_PARTS ? [...current, seconds] : current))
            }
          />

          <section className="panel">
            <header className="panel__header">
              <h2 className="panel__title">Cortes</h2>
              <span className="panel__subtitle">
                {parts.length} parte{parts.length === 1 ? '' : 's'}
              </span>
            </header>
            <CutEditor
              duration={duration}
              cuts={cuts}
              currentTime={currentTime}
              minGap={MIN_GAP}
              maxParts={MAX_PARTS}
              onChange={setCuts}
            />
            {cuts.length > 0 && (
              <ol className="parts">
                {parts.map(([start, end], index) => (
                  <li key={index} className="parts__item">
                    <span className="mono">
                      {formatClock(start)} → {formatClock(end)}
                    </span>
                    <span className="parts__meta">
                      parte {index + 1}: {formatDurationLong(Math.max(0, end - start))}
                    </span>
                  </li>
                ))}
              </ol>
            )}
            <div className="form__actions">
              <button
                type="button"
                className="button button--primary"
                disabled={problems.length > 0}
                onClick={() => {
                  setSubmitError(null);
                  setDialogOpen(true);
                }}
              >
                <IconScissors size={15} className="button__icon" />
                Continuar: nombrar las partes
              </button>
            </div>
          </section>

          {detail.transcription && (
            <section className="panel">
              <header className="panel__header">
                <h2 className="panel__title">Cortar desde la transcripción</h2>
                <span className="panel__subtitle">«✂ cortar aquí» añade un corte justo antes del segmento.</span>
              </header>
              <TranscriptView
                segments={detail.transcription.segments}
                currentTime={currentTime}
                showSpeakers={detail.transcription.diarization.status === 'applied'}
                onSeek={(seconds) => playerRef.current?.seekTo(seconds)}
                onCutHere={(seconds) =>
                  setCuts((current) =>
                    current.length + 1 < MAX_PARTS && !current.includes(seconds) ? [...current, seconds] : current,
                  )
                }
              />
            </section>
          )}

          <SaveProductDialog
            open={dialogOpen}
            title="Guardar las partes"
            description="Cada parte es una clase nueva. Elige su nombre y su asignatura, o déjalas en la bandeja."
            submitLabel={`Dividir en ${parts.length} partes`}
            initialProducts={parts.map((_, index) => ({
              title: `${detail.title} (parte ${index + 1}/${parts.length})`,
              subject: detail.subject ?? '',
            }))}
            subjects={subjects}
            canReuse={detail.transcription_status === 'transcribed'}
            reuseHint="El texto de cada parte se recorta de la transcripción actual; la vista «profesor» se conserva."
            allowExact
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
