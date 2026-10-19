/**
 * Recortar tramos de una grabación: se eligen los tramos a eliminar (en la
 * forma de onda, desde el reproductor o escribiendo tiempos) y el resto se
 * guarda como una clase nueva. La original no se toca.
 */

import { useCallback, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';

import { AudioPlayer, type AudioPlayerHandle } from '../components/AudioPlayer';
import { ErrorMessage } from '../components/ErrorMessage';
import { JobPanel } from '../components/JobPanel';
import { RangeEditor } from '../components/RangeEditor';
import { SaveProductDialog, type SaveProductValues } from '../components/SaveProductDialog';
import { TranscriptView } from '../components/TranscriptView';
import { Waveform } from '../components/Waveform';
import { IconArrowLeft, IconTrim } from '../components/icons';
import { useClassDetail } from '../hooks/useClassDetail';
import { reloadInbox } from '../hooks/useInbox';
import { useRuntime } from '../hooks/useRuntime';
import { reloadSubjects, useSubjects } from '../hooks/useSubjects';
import { useWaveform } from '../hooks/useWaveform';
import { describeApiError } from '../services/api';
import { trimRecording } from '../services/operations';
import { audioUrl } from '../services/transcriptions';
import type { Job } from '../types/api';
import { formatDurationLong } from '../utils/format';
import { type Range, rangeProblems, remainingSeconds } from '../utils/ranges';
import { clampTime } from '../utils/timecode';

const MIN_LENGTH = 1;
const MAX_RANGES = 20;

export function TrimPage() {
  const { id } = useParams<{ id: string }>();
  const { detail, loading, error } = useClassDetail(id);
  const { subjects } = useSubjects();
  const { health } = useRuntime();
  const runtime = health?.transcription ?? null;

  const [ranges, setRanges] = useState<Range[]>([]);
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
  const problems = rangeProblems(ranges, duration, MIN_LENGTH, MAX_RANGES);
  const remaining = remainingSeconds(ranges, duration);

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
    const product = values.products[0];
    setSubmitting(true);
    setSubmitError(null);
    try {
      const created = await trimRecording({
        source: detail.id,
        remove: [...ranges].sort((a, b) => a[0] - b[0]).map(([start, end]) => [start, end]),
        product: product
          ? { title: product.title, subject: values.inbox ? null : product.subject || null }
          : undefined,
        inbox: values.inbox,
        reuse_transcription: values.reuseTranscription,
        transcribe_after: values.transcribeAfter,
        model: values.model,
        exact: values.exact,
      });
      setJob(created);
      setDialogOpen(false);
    } catch (cause: unknown) {
      setSubmitError(describeApiError(cause, 'No se pudo lanzar el recorte.'));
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
        <h1 className="page__title">Recortar «{detail.title}»</h1>
        <p className="page__subtitle">
          {formatDurationLong(duration)} · los tramos marcados se eliminan y el resto se guarda como
          una clase nueva.
        </p>
      </header>

      {job ? (
        <JobPanel
          jobId={job.id}
          initial={job}
          runtime={runtime}
          onFinished={afterFinished}
          onReset={() => setJob(null)}
          resetLabel="Recortar de otra forma"
        />
      ) : !hasAudio ? (
        <ErrorMessage message="Esta clase no conserva su grabación: no se puede recortar." />
      ) : (
        <>
          <AudioPlayer ref={playerRef} src={audioUrl(detail.id)} onTimeUpdate={setCurrentTime} />
          <Waveform
            waveform={waveform}
            duration={duration}
            currentTime={currentTime}
            loading={waveformLoading}
            error={waveformError}
            ranges={ranges.map(([start, end], index) => ({ id: String(index), start, end, label: String(index + 1) }))}
            onSeek={(seconds) => playerRef.current?.seekTo(seconds)}
            onRangeChange={(rangeId, [start, end]) =>
              setRanges((current) =>
                current.map((range, index) =>
                  String(index) === rangeId ? [clampTime(start, duration), clampTime(end, duration)] : range,
                ),
              )
            }
          />

          <section className="panel">
            <header className="panel__header">
              <h2 className="panel__title">Tramos a eliminar</h2>
              <span className="panel__subtitle">
                Quedarán {formatDurationLong(remaining)} de {formatDurationLong(duration)}
              </span>
            </header>
            <RangeEditor
              duration={duration}
              ranges={ranges}
              currentTime={currentTime}
              minLength={MIN_LENGTH}
              maxRanges={MAX_RANGES}
              onChange={setRanges}
            />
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
                <IconTrim size={15} className="button__icon" />
                Continuar: nombrar el resultado
              </button>
            </div>
          </section>

          {detail.transcription && (
            <section className="panel">
              <header className="panel__header">
                <h2 className="panel__title">Transcripción</h2>
                <span className="panel__subtitle">Pulsa una marca de tiempo para ir a ese instante.</span>
              </header>
              <TranscriptView
                segments={detail.transcription.segments}
                currentTime={currentTime}
                showSpeakers={detail.transcription.diarization.status === 'applied'}
                onSeek={(seconds) => playerRef.current?.seekTo(seconds)}
              />
            </section>
          )}

          <SaveProductDialog
            open={dialogOpen}
            title="Guardar el recorte"
            description="El resultado es una clase nueva. Elige su nombre y su asignatura, o déjala en la bandeja."
            submitLabel="Recortar"
            initialProducts={[{ title: `${detail.title} (recortada)`, subject: detail.subject ?? '' }]}
            subjects={subjects}
            canReuse={detail.transcription_status === 'transcribed'}
            reuseHint="Los segmentos de los tramos eliminados desaparecen y el resto se desplaza."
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
