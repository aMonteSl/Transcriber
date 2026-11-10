/**
 * Detalle de una clase: grabación (reproductor y forma de onda), estado de la
 * transcripción, chat con la clase, texto, descargas, versiones y operaciones
 * de audio.
 *
 * Estados: sin transcribir (botón Transcribir), procesando (progreso real),
 * error (reintentar), transcrita (texto, exports, versiones).
 */

import { useCallback, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';

import { AudioPlayer, type AudioPlayerHandle } from '../components/AudioPlayer';
import { ChatPanel } from '../components/ChatPanel';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { DownloadDialog } from '../components/DownloadDialog';
import { EnhanceDialog, type EnhanceValues } from '../components/EnhanceDialog';
import { ErrorMessage } from '../components/ErrorMessage';
import { JobPanel } from '../components/JobPanel';
import { JobProgress } from '../components/JobProgress';
import { Notice, type NoticeKind } from '../components/Notice';
import { OperationsPanel } from '../components/OperationsPanel';
import { SpeakerSummary } from '../components/SpeakerSummary';
import { StatusBadge } from '../components/StatusBadge';
import { TranscribeDialog, type TranscribeValues } from '../components/TranscribeDialog';
import { TranscriptView } from '../components/TranscriptView';
import { MoveToSubjectDialog } from '../components/MoveToSubjectDialog';
import { TranscriptionEditForm } from '../components/TranscriptionEditForm';
import { VersionsPanel } from '../components/VersionsPanel';
import { Waveform } from '../components/Waveform';
import {
  IconAlert,
  IconArrowLeft,
  IconDownload,
  IconEdit,
  IconFolder,
  IconTrash,
  IconWaveform,
} from '../components/icons';
import { useClassDetail } from '../hooks/useClassDetail';
import { reloadInbox } from '../hooks/useInbox';
import { useRuntime } from '../hooks/useRuntime';
import { reloadSubjects, subjectName, useSubjects } from '../hooks/useSubjects';
import { useWaveform } from '../hooks/useWaveform';
import { describeApiError } from '../services/api';
import { enhanceRecording } from '../services/operations';
import {
  activateVersion,
  audioUrl,
  deleteTranscription,
  exportUrl,
  transcribeRecording,
  updateTranscription,
} from '../services/transcriptions';
import type { ExportFormat, Job, TranscriptView as ViewName, TranscriptionUpdateInput } from '../types/api';
import { classDate, recordedAtHint } from '../utils/dates';
import { formatDateLong, formatDurationLong, formatTimecode } from '../utils/format';
import { ORIGIN_LABEL } from '../utils/jobs';
import { formatLanguageShares, languageLabel } from '../utils/languages';

const FORMATS: { format: ExportFormat; label: string }[] = [
  { format: 'md', label: 'Markdown' },
  { format: 'txt', label: 'TXT' },
  { format: 'json', label: 'JSON' },
  { format: 'srt', label: 'SRT' },
  { format: 'vtt', label: 'VTT' },
];

type Dialog = 'enhance' | 'download' | 'transcribe' | 'move' | null;
type Editing = 'edit' | 'classify' | null;

export function TranscriptionDetailPage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { detail, job, loading, error, applyDetail, reload } = useClassDetail(id);
  const { subjects } = useSubjects();
  const { health } = useRuntime();
  const runtime = health?.transcription ?? null;

  const [chosenView, setView] = useState<ViewName | null>(null);
  const [currentTime, setCurrentTime] = useState<number | null>(null);
  const [editing, setEditing] = useState<Editing>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: NoticeKind; message: string } | null>(null);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [operationJob, setOperationJob] = useState<Job | null>(null);
  const playerRef = useRef<AudioPlayerHandle>(null);

  const hasAudio = detail?.audio !== null && detail?.audio !== undefined;
  const { waveform, loading: waveformLoading, error: waveformError } = useWaveform(
    detail && hasAudio ? detail.id : null,
  );

  const transcription = detail?.transcription ?? null;
  // La vista por defecto la decide el backend (profesor si la detección fue fiable);
  // el usuario puede cambiarla y su elección manda.
  const view: ViewName = chosenView ?? transcription?.primary_view ?? 'primary';

  const segments = useMemo(() => {
    if (!transcription) {
      return [];
    }
    if (view === 'professor' && transcription.has_professor_view) {
      return transcription.segments.filter((segment) => segment.speaker_role === 'professor');
    }
    return transcription.segments;
  }, [transcription, view]);

  const afterOperation = useCallback(() => {
    reload();
    void reloadInbox();
    void reloadSubjects();
  }, [reload]);

  if (loading && !detail) {
    return (
      <div className="page">
        <div className="skeleton" style={{ height: 120 }} />
        <div className="skeleton" style={{ height: 260 }} />
      </div>
    );
  }

  if (error && !detail) {
    return (
      <div className="page">
        <ErrorMessage message={error} />
        <Link to="/transcriptions" className="button">
          <IconArrowLeft size={16} className="button__icon" />
          Volver a la biblioteca
        </Link>
      </div>
    );
  }

  if (!detail) {
    return null;
  }

  const working = job !== null || (operationJob !== null && operationJob.status !== 'completed' && operationJob.status !== 'failed');

  const handleSave = async (input: TranscriptionUpdateInput) => {
    if (Object.keys(input).length === 0) {
      setEditing(null);
      return;
    }
    setBusy(true);
    setEditError(null);
    try {
      const updated = await updateTranscription(detail.id, input);
      applyDetail(updated);
      if ('subject' in input || 'inbox' in input) {
        void reloadSubjects(); // cambian los contadores de clases
        void reloadInbox();
      }
      setEditing(null);
      setNotice({
        kind: 'success',
        message:
          'inbox' in input
            ? 'Grabación clasificada: ya está en la biblioteca.'
            : transcription
              ? 'Clase guardada. Los exports se han regenerado.'
              : 'Clase guardada.',
      });
    } catch (cause: unknown) {
      setEditError(describeApiError(cause, 'No se pudo guardar la clase.'));
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    setBusy(true);
    setDeleteError(null);
    // Soltar la grabación: en Windows un archivo abierto no se puede mover.
    playerRef.current?.unload();
    try {
      await deleteTranscription(detail.id);
      void reloadSubjects();
      void reloadInbox();
      navigate(detail.inbox ? '/inbox' : '/transcriptions', { replace: true });
    } catch (cause: unknown) {
      setDeleteError(describeApiError(cause, 'No se pudo enviar la clase a la papelera.'));
      playerRef.current?.reload();
      setBusy(false);
    }
  };

  const handleTranscribe = async (values: TranscribeValues) => {
    setBusy(true);
    setDialogError(null);
    try {
      await transcribeRecording(detail.id, values);
      setDialog(null);
      setNotice({ kind: 'info', message: 'Transcripción en cola. Puedes seguir usando la aplicación.' });
      reload();
    } catch (cause: unknown) {
      setDialogError(describeApiError(cause, 'No se pudo lanzar la transcripción.'));
    } finally {
      setBusy(false);
    }
  };

  const handleMove = async (subject: string | null) => {
    setBusy(true);
    setDialogError(null);
    try {
      const updated = await updateTranscription(detail.id, { subject });
      applyDetail(updated);
      setDialog(null);
      setNotice({
        kind: 'success',
        message: subject
          ? `Clase movida a ${subjectName(subjects, subject) ?? subject}.`
          : 'La clase ya no pertenece a ninguna asignatura.',
      });
      reloadSubjects();
    } catch (cause: unknown) {
      setDialogError(describeApiError(cause, 'No se pudo mover la clase.'));
    } finally {
      setBusy(false);
    }
  };

  const handleEnhance = async (values: EnhanceValues) => {
    setBusy(true);
    setDialogError(null);
    try {
      const created = await enhanceRecording({
        source: detail.id,
        normalize: values.normalize,
        denoise: values.denoise,
        highpass: values.highpass,
        remove_silence: values.removeSilence,
        product: { title: values.title, subject: values.subject || null },
        inbox: values.inbox,
        reuse_transcription: values.reuseTranscription,
        transcribe_after: values.transcribeAfter,
        model: values.model,
      });
      setOperationJob(created);
      setDialog(null);
      reload();
    } catch (cause: unknown) {
      setDialogError(describeApiError(cause, 'No se pudo lanzar la mejora del audio.'));
    } finally {
      setBusy(false);
    }
  };

  const handleActivate = async (versionId: string) => {
    setBusy(true);
    try {
      const updated = await activateVersion(detail.id, versionId);
      applyDetail(updated);
      setView(null);
      setNotice({ kind: 'success', message: 'Versión activada. Los exports se han regenerado.' });
    } catch (cause: unknown) {
      setNotice({ kind: 'error', message: describeApiError(cause, 'No se pudo activar la versión.') });
    } finally {
      setBusy(false);
    }
  };

  const currentSubjectName = subjectName(subjects, detail.subject);
  const dateHint = recordedAtHint(detail.recorded_at_source);
  const showSpeakers = transcription?.diarization.status === 'applied' && view === 'full';
  const backTo = detail.inbox ? '/inbox' : '/transcriptions';
  const derived = detail.origin.operation !== 'upload';

  return (
    <div className="page detail">
      <header className="page__header detail__header">
        <Link to={backTo} className="detail__back">
          <IconArrowLeft size={15} />
          {detail.inbox ? 'Grabaciones sin clasificar' : 'Biblioteca'}
        </Link>
        <div className="detail__headline">
          <div>
            {detail.inbox ? (
              <p className="page__eyebrow">Sin clasificar</p>
            ) : (
              currentSubjectName &&
              detail.subject && (
                <Link to={`/subjects/${encodeURIComponent(detail.subject)}`} className="detail__subject">
                  {currentSubjectName}
                </Link>
              )
            )}
            <h1 className="page__title">{detail.title}</h1>
            <p className="page__subtitle">
              {formatDateLong(classDate(detail))} · {formatDurationLong(detail.duration_seconds)}
              {detail.lecture ? ` · ${detail.lecture}` : ''}
            </p>
            <p className="detail__hint">
              <StatusBadge status={detail.transcription_status} />
              {dateHint ? ` Fecha de la clase ${dateHint}.` : ''}
              {derived && (
                <>
                  {' '}
                  {ORIGIN_LABEL[detail.origin.operation]}
                  {detail.origin.sources.length > 0 && (
                    <>
                      {' de '}
                      {detail.origin.sources.map((sourceId, index) => (
                        <span key={sourceId}>
                          {index > 0 ? ', ' : ''}
                          <Link to={`/transcriptions/${encodeURIComponent(sourceId)}`}>{sourceId.slice(0, 8)}…</Link>
                        </span>
                      ))}
                    </>
                  )}
                  {detail.origin.detail ? ` (${detail.origin.detail})` : ''}.
                </>
              )}
            </p>
          </div>
          <div className="page__actions">
            {detail.inbox && (
              <button
                type="button"
                className="button button--primary"
                disabled={busy || working}
                onClick={() => {
                  setEditError(null);
                  setEditing((value) => (value === 'classify' ? null : 'classify'));
                }}
              >
                Clasificar
              </button>
            )}
            {!detail.inbox && (
              <button
                type="button"
                className="button"
                disabled={busy || working}
                onClick={() => {
                  setDialogError(null);
                  setDialog('move');
                }}
              >
                <IconFolder size={15} className="button__icon" />
                {detail.subject ? 'Cambiar de asignatura' : 'Mover a asignatura'}
              </button>
            )}
            <button
              type="button"
              className="button"
              disabled={busy || working}
              onClick={() => {
                setEditError(null);
                setEditing((value) => (value === 'edit' ? null : 'edit'));
              }}
            >
              <IconEdit size={15} className="button__icon" />
              Editar
            </button>
            <button
              type="button"
              className="button button--quiet-danger"
              disabled={busy || working}
              onClick={() => {
                setDeleteError(null);
                setConfirmDelete(true);
              }}
            >
              <IconTrash size={15} className="button__icon" />
              Eliminar
            </button>
          </div>
        </div>
      </header>

      <Notice kind={notice?.kind} message={notice?.message ?? null} onDismiss={() => setNotice(null)} />

      {editing !== null && (
        <TranscriptionEditForm
          key={`${detail.id}-${editing}`}
          detail={detail}
          subjects={subjects}
          busy={busy}
          error={editError}
          classify={editing === 'classify'}
          onSave={(input) => void handleSave(input)}
          onCancel={() => {
            setEditing(null);
            setEditError(null);
          }}
        />
      )}

      {job && <JobProgress job={job} runtime={runtime} />}

      {!job && detail.transcription_status === 'failed' && detail.last_error && (
        <section className="panel panel--error" role="alert">
          <header className="panel__header">
            <h2 className="panel__title">La última transcripción falló</h2>
            <span className="badge badge--failed">
              <IconAlert size={13} />
              Error
            </span>
          </header>
          <p>{detail.last_error.message}</p>
          <p className="error-detail__code">
            Código: <code>{detail.last_error.code}</code>. La grabación no se ha perdido.
          </p>
          <button type="button" className="button button--primary" onClick={() => setDialog('transcribe')}>
            <IconWaveform size={15} className="button__icon" />
            Reintentar
          </button>
        </section>
      )}

      {hasAudio ? (
        <>
          <AudioPlayer ref={playerRef} src={audioUrl(detail.id)} onTimeUpdate={setCurrentTime} />
          <Waveform
            waveform={waveform}
            duration={detail.audio?.duration_seconds ?? detail.duration_seconds}
            currentTime={currentTime}
            loading={waveformLoading}
            error={waveformError}
            height={72}
            onSeek={(seconds) => playerRef.current?.seekTo(seconds)}
          />
        </>
      ) : (
        <p className="field__hint">Esta clase no conserva su grabación.</p>
      )}

      {transcription ? (
        <>
          <section className="panel">
            <SpeakerSummary summary={transcription.diarization} />
            <hr className="divider" />
            <dl className="details">
              <div>
                <dt>Modelo</dt>
                <dd>{transcription.processing.model}</dd>
              </div>
              <div>
                <dt>Procesamiento</dt>
                <dd>
                  {transcription.processing.gpu_name
                    ? `${transcription.processing.gpu_name} · `
                    : ''}
                  {transcription.processing.resolved_device.toUpperCase()} ·{' '}
                  {transcription.processing.compute_type}
                </dd>
              </div>
              {transcription.metrics?.total_processing_seconds != null && (
                <div>
                  <dt>Tiempo de proceso</dt>
                  <dd className="mono">{formatTimecode(transcription.metrics.total_processing_seconds)}</dd>
                </div>
              )}
              {transcription.languages.length > 1 ? (
                <div>
                  <dt>Idiomas</dt>
                  <dd>{formatLanguageShares(transcription.languages)}</dd>
                </div>
              ) : (
                transcription.detected_language && (
                  <div>
                    <dt>Idioma</dt>
                    <dd>{languageLabel(transcription.detected_language)}</dd>
                  </div>
                )
              )}
              <div>
                <dt>Transcrita</dt>
                <dd>{formatDateLong(transcription.completed_at ?? transcription.created_at)}</dd>
              </div>
            </dl>
          </section>

          <ChatPanel
            key={detail.id}
            recordingId={detail.id}
            onSeek={hasAudio ? (seconds) => playerRef.current?.seekTo(seconds) : undefined}
          />

          <section className="panel">
            <header className="panel__header">
              <h2 className="panel__title">Transcripción</h2>
              {transcription.has_professor_view && (
                <div className="view-toggle" role="group" aria-label="Vista de la transcripción">
                  <button
                    type="button"
                    className={`view-toggle__button${view !== 'full' ? ' view-toggle__button--active' : ''}`}
                    onClick={() => setView('professor')}
                  >
                    Profesor
                  </button>
                  <button
                    type="button"
                    className={`view-toggle__button${view === 'full' ? ' view-toggle__button--active' : ''}`}
                    onClick={() => setView('full')}
                  >
                    Completa
                  </button>
                </div>
              )}
            </header>

            <TranscriptView
              segments={segments}
              currentTime={currentTime}
              showSpeakers={showSpeakers}
              showLanguages={transcription.languages.length > 1}
              onSeek={(seconds) => playerRef.current?.seekTo(seconds)}
            />
          </section>

          <section className="panel">
            <header className="panel__header">
              <h2 className="panel__title">Descargar la transcripción</h2>
              <span className="panel__subtitle">Vista {view === 'full' ? 'completa' : 'solo profesor'}</span>
            </header>
            <div className="export">
              {FORMATS.map(({ format, label }) => (
                <a
                  key={format}
                  className="button button--link"
                  href={exportUrl(detail.id, format, view === 'full' ? 'full' : 'primary')}
                >
                  <IconDownload size={14} className="button__icon" />
                  {label}
                </a>
              ))}
            </div>
            {transcription.has_professor_view && (
              <p className="field__hint">Cambia de vista arriba para descargar la otra versión.</p>
            )}
          </section>

          <VersionsPanel versions={detail.versions} busy={busy || working} onActivate={(vid) => void handleActivate(vid)} />
        </>
      ) : (
        !job &&
        detail.transcription_status !== 'failed' && (
          <section className="panel empty">
            <IconWaveform size={28} className="empty__icon" />
            <p className="empty__title">Esta grabación todavía no está transcrita</p>
            <p className="empty__text">
              Puedes transcribirla ahora o antes dividirla, recortarla, unirla con otras o mejorar su sonido.
            </p>
            {hasAudio && (
              <button type="button" className="button button--primary" onClick={() => setDialog('transcribe')}>
                <IconWaveform size={15} className="button__icon" />
                Transcribir
              </button>
            )}
          </section>
        )
      )}

      <OperationsPanel
        detail={detail}
        busy={busy || working}
        onEnhance={() => {
          setDialogError(null);
          setDialog('enhance');
        }}
        onDownload={() => setDialog('download')}
        onTranscribe={() => {
          setDialogError(null);
          setDialog('transcribe');
        }}
      />

      {operationJob && (
        <JobPanel
          jobId={operationJob.id}
          initial={operationJob}
          runtime={runtime}
          onFinished={afterOperation}
          onReset={() => setOperationJob(null)}
          resetLabel="Cerrar"
        />
      )}

      {dialog === 'enhance' && (
        <EnhanceDialog
          open
          detail={detail}
          subjects={subjects}
          models={runtime?.available_models ?? []}
          defaultModel={runtime?.model ?? 'large-v3'}
          busy={busy}
          error={dialogError}
          onSubmit={(values) => void handleEnhance(values)}
          onCancel={() => setDialog(null)}
        />
      )}
      {dialog === 'download' && <DownloadDialog open detail={detail} onClose={() => setDialog(null)} />}
      {dialog === 'move' && (
        <MoveToSubjectDialog
          open
          titles={[detail.title]}
          current={detail.subject}
          subjects={subjects}
          busy={busy}
          error={dialogError}
          onSubmit={(subject) => void handleMove(subject)}
          onCancel={() => setDialog(null)}
        />
      )}
      {dialog === 'transcribe' && (
        <TranscribeDialog
          open
          detail={detail}
          runtime={runtime}
          diarization={health?.diarization ?? null}
          subjectLanguages={subjects.find((item) => item.id === detail.subject)?.languages ?? []}
          busy={busy}
          error={dialogError}
          onSubmit={(values) => void handleTranscribe(values)}
          onCancel={() => setDialog(null)}
        />
      )}

      <ConfirmDialog
        open={confirmDelete}
        title={`¿Enviar «${detail.title}» a la papelera?`}
        message="Se moverán la grabación, sus transcripciones (todas las versiones) y los exports. Podrás restaurarla desde Ajustes hasta que caduque."
        confirmLabel="Enviar a la papelera"
        destructive
        busy={busy}
        error={deleteError}
        onConfirm={() => void handleDelete()}
        onCancel={() => {
          setConfirmDelete(false);
          setDeleteError(null);
        }}
      />
    </div>
  );
}
