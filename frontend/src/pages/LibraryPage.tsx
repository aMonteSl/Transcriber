/** Biblioteca: todas las clases (transcritas o no), de la más reciente a la más antigua. */

import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import { ErrorMessage } from '../components/ErrorMessage';
import { LibraryCard } from '../components/LibraryCard';
import { LiveJobCard } from '../components/LiveJobCard';
import { MoveToSubjectDialog } from '../components/MoveToSubjectDialog';
import { Notice, type NoticeKind } from '../components/Notice';
import { IconFolder, IconLibrary, IconPlus, IconSearch } from '../components/icons';
import { useLibrary } from '../hooks/useLibrary';
import { reloadSubjects, useSubjects } from '../hooks/useSubjects';
import { describeApiError } from '../services/api';
import { updateTranscription } from '../services/transcriptions';
import { formatDate } from '../utils/format';
import { jobTitle } from '../utils/jobs';

const STATUS_FILTERS = [
  { value: '', label: 'Todas las clases' },
  { value: 'transcribed', label: 'Transcritas' },
  { value: 'untranscribed', label: 'Sin transcribir' },
  { value: 'processing', label: 'Procesando' },
  { value: 'failed', label: 'Con error' },
] as const;

export function LibraryPage() {
  const { transcriptions, jobs, loading, error, reload } = useLibrary();
  const { subjects } = useSubjects();
  const [params, setParams] = useSearchParams();
  // Seleccion multiple: solo para mover clases de asignatura de una tacada.
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [moving, setMoving] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: NoticeKind; message: string } | null>(null);

  const query = params.get('q') ?? '';
  const subjectFilter = params.get('subject') ?? '';
  const statusFilter = params.get('status') ?? '';

  const subjectNames = useMemo(
    () => new Map(subjects.map((subject) => [subject.id, subject.name])),
    [subjects],
  );

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return transcriptions.filter((item) => {
      if (subjectFilter && item.subject !== subjectFilter) {
        return false;
      }
      if (statusFilter && item.transcription_status !== statusFilter) {
        return false;
      }
      if (!needle) {
        return true;
      }
      const haystack = [item.title, item.original_filename ?? '', item.lecture ?? '']
        .join(' ')
        .toLowerCase();
      return haystack.includes(needle);
    });
  }, [transcriptions, query, subjectFilter, statusFilter]);

  const chosen = useMemo(
    () => visible.filter((item) => selected.includes(item.id)),
    [visible, selected],
  );
  const sharedSubject =
    chosen.length > 0 && chosen.every((item) => item.subject === chosen[0]?.subject)
      ? (chosen[0]?.subject ?? null)
      : null;

  const stopSelecting = () => {
    setSelecting(false);
    setSelected([]);
    setDialogOpen(false);
    setDialogError(null);
  };

  const handleMove = async (subject: string | null) => {
    setMoving(true);
    setDialogError(null);
    // Una peticion por clase: si alguna esta ocupada (409) las demas se mueven
    // igual y se dice cuantas han fallado.
    const results = await Promise.allSettled(
      chosen.map((item) => updateTranscription(item.id, { subject })),
    );
    const failed = results.filter((result) => result.status === 'rejected');
    setMoving(false);
    if (failed.length === chosen.length) {
      const [first] = failed;
      setDialogError(
        describeApiError(
          first?.status === 'rejected' ? first.reason : null,
          'No se pudo mover ninguna clase.',
        ),
      );
      return;
    }
    const moved = chosen.length - failed.length;
    const target = subject
      ? (subjectNames.get(subject) ?? subject)
      : 'sin asignatura';
    setNotice({
      kind: failed.length > 0 ? 'error' : 'success',
      message:
        `${moved} clase${moved === 1 ? '' : 's'} ${moved === 1 ? 'movida' : 'movidas'} a ${target}.` +
        (failed.length > 0
          ? ` ${failed.length} no se ${failed.length === 1 ? 'pudo' : 'pudieron'} mover (¿hay un trabajo en curso?).`
          : ''),
    });
    stopSelecting();
    reloadSubjects();
    reload();
  };

  const updateParam = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) {
      next.set(key, value);
    } else {
      next.delete(key);
    }
    setParams(next, { replace: true });
  };

  const liveJobs = jobs.filter((job) => job.status === 'queued' || job.status === 'processing');
  const failedJobs = jobs.filter((job) => job.status === 'failed');
  const filtered = Boolean(query.trim() || subjectFilter || statusFilter);
  const untranscribed = transcriptions.filter((item) => item.transcription_status !== 'transcribed').length;

  return (
    <div className="page">
      <header className="page__header page__header--row">
        <div>
          <h1 className="page__title">Biblioteca</h1>
          <p className="page__subtitle">
            {transcriptions.length === 0
              ? 'Aún no hay clases.'
              : `${transcriptions.length} clase${transcriptions.length === 1 ? '' : 's'}${
                  untranscribed > 0 ? ` · ${untranscribed} sin transcribir` : ''
                }.`}
          </p>
        </div>
        <div className="page__actions">
          {transcriptions.length > 0 && (
            <button
              type="button"
              className="button"
              onClick={() => (selecting ? stopSelecting() : setSelecting(true))}
            >
              <IconFolder size={16} className="button__icon" />
              {selecting ? 'Cancelar selección' : 'Mover a asignatura'}
            </button>
          )}
          <Link
            to={subjectFilter ? `/new?subject=${encodeURIComponent(subjectFilter)}` : '/new'}
            className="button button--primary"
          >
            <IconPlus size={16} className="button__icon" />
            Nueva clase
          </Link>
        </div>
      </header>

      <Notice
        kind={notice?.kind}
        message={notice?.message ?? null}
        onDismiss={() => setNotice(null)}
      />

      {selecting && (
        <div className="selection-bar">
          <span className="selection-bar__count">
            {selected.length === 0
              ? 'Marca las clases que quieras mover'
              : `${selected.length} clase${selected.length === 1 ? '' : 's'} seleccionada${
                  selected.length === 1 ? '' : 's'
                }`}
          </span>
          <div className="selection-bar__actions">
            <button
              type="button"
              className="button"
              disabled={visible.length === 0}
              onClick={() =>
                setSelected(
                  selected.length === visible.length ? [] : visible.map((item) => item.id),
                )
              }
            >
              {selected.length === visible.length && visible.length > 0
                ? 'Quitar todas'
                : 'Seleccionar todas'}
            </button>
            <button
              type="button"
              className="button button--primary"
              disabled={selected.length === 0}
              onClick={() => {
                setDialogError(null);
                setDialogOpen(true);
              }}
            >
              Mover
            </button>
          </div>
        </div>
      )}

      {transcriptions.length > 0 && (
        <div className="filters filters--three">
          <div className="filters__search">
            <IconSearch size={16} className="filters__icon" />
            <input
              type="search"
              className="field__control"
              placeholder="Buscar por nombre..."
              value={query}
              onChange={(event) => updateParam('q', event.target.value)}
              aria-label="Buscar por nombre"
            />
          </div>
          <select
            className="field__control"
            value={subjectFilter}
            onChange={(event) => updateParam('subject', event.target.value)}
            aria-label="Filtrar por asignatura"
          >
            <option value="">Todas las asignaturas</option>
            {subjects.map((subject) => (
              <option key={subject.id} value={subject.id}>
                {subject.name}
              </option>
            ))}
          </select>
          <select
            className="field__control"
            value={statusFilter}
            onChange={(event) => updateParam('status', event.target.value)}
            aria-label="Filtrar por estado"
          >
            {STATUS_FILTERS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
      )}

      <ErrorMessage message={error} />

      {liveJobs.length > 0 && (
        <section className="library-section">
          <h2 className="library-section__title">En curso</h2>
          {liveJobs.map((job) => (
            <LiveJobCard key={job.id} job={job} />
          ))}
        </section>
      )}

      {failedJobs.length > 0 && (
        <section className="library-section">
          <h2 className="library-section__title">Fallidos en esta sesión</h2>
          {failedJobs.map((job) => (
            <div key={job.id} className="card card--failed">
              <div className="card__top">
                <span className="card__title">{jobTitle(job)}</span>
                <span className="badge badge--failed">Error</span>
              </div>
              <span className="card__meta">
                {job.error?.message ?? 'Error'} · {formatDate(job.created_at)}
              </span>
            </div>
          ))}
        </section>
      )}

      {loading && transcriptions.length === 0 && (
        <div className="library" aria-hidden="true">
          <div className="skeleton" />
          <div className="skeleton" />
          <div className="skeleton" />
        </div>
      )}

      {!loading && transcriptions.length === 0 && (
        <div className="empty">
          <IconLibrary size={30} className="empty__icon" />
          <p className="empty__title">La biblioteca está vacía</p>
          <p className="empty__text">
            Sube la grabación de una clase y aparecerá aquí con su audio, su transcripción y sus
            descargas.
          </p>
          <Link to="/new" className="button button--primary">
            <IconPlus size={16} className="button__icon" />
            Transcribir una clase
          </Link>
        </div>
      )}

      {!loading && visible.length === 0 && filtered && transcriptions.length > 0 && (
        <div className="empty">
          <IconSearch size={26} className="empty__icon" />
          <p className="empty__title">Ninguna clase coincide con el filtro</p>
          <button type="button" className="button" onClick={() => setParams({}, { replace: true })}>
            Quitar filtros
          </button>
        </div>
      )}

      <section className="library">
        {visible.map((item) => (
          <LibraryCard
            key={item.id}
            item={item}
            subjectName={item.subject ? (subjectNames.get(item.subject) ?? null) : null}
            selected={selecting ? selected.includes(item.id) : undefined}
            onToggle={
              selecting
                ? () =>
                    setSelected((current) =>
                      current.includes(item.id)
                        ? current.filter((id) => id !== item.id)
                        : [...current, item.id],
                    )
                : undefined
            }
          />
        ))}
      </section>

      {dialogOpen && (
        <MoveToSubjectDialog
          open
          titles={chosen.map((item) => item.title)}
          current={sharedSubject}
          subjects={subjects}
          busy={moving}
          error={dialogError}
          onSubmit={(subject) => void handleMove(subject)}
          onCancel={() => {
            setDialogOpen(false);
            setDialogError(null);
          }}
        />
      )}
    </div>
  );
}
