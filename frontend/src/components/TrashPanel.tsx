/**
 * Papelera (Ajustes).
 *
 * Lo borrado desde la aplicación no se destruye: se lista aquí hasta que se
 * restaura, se elimina a mano o caduca. Las entradas de un borrado en cascada
 * (una asignatura con sus clases) comparten `batch_id` y se muestran juntas.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';

import { reloadSubjects } from '../hooks/useSubjects';
import { describeApiError } from '../services/api';
import { emptyTrash, fetchTrash, purgeTrashEntry, restoreTrashEntry } from '../services/trash';
import type { TrashEntry } from '../types/api';
import { formatBytes, formatDateTime, pluralize } from '../utils/format';
import { ConfirmDialog } from './ConfirmDialog';
import { ErrorMessage } from './ErrorMessage';
import { Notice, type NoticeKind } from './Notice';
import { IconRestore, IconTrash } from './icons';

interface TrashGroup {
  key: string;
  /** Entrada de la asignatura, si el lote viene de borrar una. */
  subject: TrashEntry | null;
  classes: TrashEntry[];
  deletedAt: string;
  expiresAt: string | null;
  sizeBytes: number;
}

type Pending = { kind: 'purge'; entry: TrashEntry } | { kind: 'empty' } | null;

function groupEntries(entries: TrashEntry[]): TrashGroup[] {
  const batches = new Map<string, TrashEntry[]>();
  const groups: TrashGroup[] = [];

  for (const entry of entries) {
    if (entry.batch_id) {
      const list = batches.get(entry.batch_id) ?? [];
      list.push(entry);
      batches.set(entry.batch_id, list);
      continue;
    }
    groups.push({
      key: entry.entry_id,
      subject: entry.kind === 'subject' ? entry : null,
      classes: entry.kind === 'subject' ? [] : [entry],
      deletedAt: entry.deleted_at,
      expiresAt: entry.expires_at,
      sizeBytes: entry.size_bytes,
    });
  }

  for (const [batchId, list] of batches) {
    const first = list[0];
    if (!first) {
      continue;
    }
    groups.push({
      key: batchId,
      subject: list.find((entry) => entry.kind === 'subject') ?? null,
      classes: list.filter((entry) => entry.kind === 'transcription'),
      deletedAt: first.deleted_at,
      expiresAt: first.expires_at,
      sizeBytes: list.reduce((total, entry) => total + entry.size_bytes, 0),
    });
  }

  return groups.sort((a, b) => b.deletedAt.localeCompare(a.deletedAt));
}

export function TrashPanel() {
  const [entries, setEntries] = useState<TrashEntry[]>([]);
  const [retentionDays, setRetentionDays] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: NoticeKind; message: string } | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [pending, setPending] = useState<Pending>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  const reload = useCallback(() => setVersion((value) => value + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    fetchTrash(controller.signal)
      .then((result) => {
        setEntries(result.entries);
        setRetentionDays(result.retention_days);
        setError(null);
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) {
          setError(describeApiError(cause, 'No se pudo cargar la papelera.'));
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, [version]);

  const groups = useMemo(() => groupEntries(entries), [entries]);

  const restoreMany = async (key: string, targets: TrashEntry[]) => {
    setBusyKey(key);
    setNotice(null);
    const restored: string[] = [];
    let failure: string | null = null;
    // La asignatura primero: sus clases deben encontrarla al volver.
    const ordered = [...targets].sort((a, b) => (a.kind === 'subject' ? -1 : b.kind === 'subject' ? 1 : 0));
    for (const entry of ordered) {
      try {
        await restoreTrashEntry(entry.entry_id);
        restored.push(entry.title);
      } catch (cause: unknown) {
        failure = `«${entry.title}»: ${describeApiError(cause, 'no se pudo restaurar.')}`;
        break;
      }
    }
    setBusyKey(null);
    if (restored.length > 0) {
      void reloadSubjects();
    }
    if (failure) {
      setNotice({ kind: 'error', message: failure });
    } else {
      setNotice({
        kind: 'success',
        message:
          restored.length === 1
            ? `«${restored[0]}» restaurada.`
            : `${restored.length} elementos restaurados.`,
      });
    }
    reload();
  };

  const confirmPending = async () => {
    if (!pending) {
      return;
    }
    setBusyKey(pending.kind === 'empty' ? 'all' : pending.entry.entry_id);
    setActionError(null);
    try {
      if (pending.kind === 'empty') {
        await emptyTrash();
        setNotice({ kind: 'info', message: 'Papelera vaciada.' });
      } else {
        await purgeTrashEntry(pending.entry.entry_id);
        setNotice({ kind: 'info', message: `«${pending.entry.title}» eliminada definitivamente.` });
      }
      setPending(null);
      reload();
    } catch (cause: unknown) {
      setActionError(describeApiError(cause, 'No se pudo eliminar.'));
    } finally {
      setBusyKey(null);
    }
  };

  const retentionText =
    retentionDays === null
      ? ''
      : retentionDays > 0
        ? `Lo que lleve más de ${pluralize(retentionDays, 'día')} se elimina solo al arrancar el backend.`
        : 'Nada se elimina solo: solo al vaciar la papelera.';

  return (
    <section className="panel">
      <header className="panel__header">
        <div>
          <h2 className="panel__title">Papelera</h2>
          <p className="panel__subtitle">
            {entries.length === 0 ? 'Vacía.' : `${pluralize(entries.length, 'elemento')}.`}{' '}
            {retentionText}
          </p>
        </div>
        <button
          type="button"
          className="button button--quiet-danger"
          disabled={entries.length === 0 || busyKey !== null}
          onClick={() => {
            setActionError(null);
            setPending({ kind: 'empty' });
          }}
        >
          <IconTrash size={15} className="button__icon" />
          Vaciar papelera
        </button>
      </header>

      <Notice kind={notice?.kind} message={notice?.message ?? null} onDismiss={() => setNotice(null)} />
      <ErrorMessage message={error} />

      {loading && entries.length === 0 && <div className="skeleton" style={{ height: 56 }} />}

      {!loading && !error && entries.length === 0 && (
        <p className="field__hint">
          Las clases y asignaturas que elimines aparecerán aquí y podrás restaurarlas.
        </p>
      )}

      {groups.length > 0 && (
        <div className="trash-list">
          {groups.map((group) => {
            const isBatch = group.subject !== null || group.classes.length > 1;
            const busy = busyKey === group.key || busyKey === 'all';
            return (
              <div key={group.key} className="trash-group">
                <div className="trash-group__header">
                  <div>
                    <p className="trash-group__title">
                      {group.subject
                        ? `Asignatura «${group.subject.title}»${
                            group.classes.length > 0
                              ? ` · ${pluralize(group.classes.length, 'clase')}`
                              : ''
                          }`
                        : isBatch
                          ? `Lote · ${pluralize(group.classes.length, 'clase')}`
                          : `Clase «${group.classes[0]?.title ?? ''}»`}
                    </p>
                    <p className="trash-group__meta">
                      Eliminado el {formatDateTime(group.deletedAt)}
                      {group.expiresAt ? ` · caduca el ${formatDateTime(group.expiresAt)}` : ''}
                      {group.sizeBytes > 0 ? ` · ${formatBytes(group.sizeBytes)}` : ''}
                    </p>
                  </div>
                  <div className="trash-entry__actions">
                    <button
                      type="button"
                      className="button button--primary"
                      disabled={busyKey !== null}
                      onClick={() =>
                        void restoreMany(group.key, [
                          ...(group.subject ? [group.subject] : []),
                          ...group.classes,
                        ])
                      }
                    >
                      <IconRestore size={15} className="button__icon" />
                      {busy ? 'Restaurando...' : isBatch ? 'Restaurar todo' : 'Restaurar'}
                    </button>
                    {!isBatch && group.classes[0] && (
                      <button
                        type="button"
                        className="button button--quiet-danger"
                        disabled={busyKey !== null}
                        onClick={() => {
                          setActionError(null);
                          setPending({ kind: 'purge', entry: group.classes[0] as TrashEntry });
                        }}
                      >
                        <IconTrash size={15} className="button__icon" />
                        Eliminar
                      </button>
                    )}
                    {!isBatch && group.subject && (
                      <button
                        type="button"
                        className="button button--quiet-danger"
                        disabled={busyKey !== null}
                        onClick={() => {
                          setActionError(null);
                          setPending({ kind: 'purge', entry: group.subject as TrashEntry });
                        }}
                      >
                        <IconTrash size={15} className="button__icon" />
                        Eliminar
                      </button>
                    )}
                  </div>
                </div>

                {isBatch && group.classes.length > 0 && (
                  <div className="trash-list">
                    {group.classes.map((entry) => (
                      <div key={entry.entry_id} className="trash-entry">
                        <div className="trash-entry__main">
                          <span className="trash-entry__title">{entry.title}</span>
                          <span className="trash-entry__meta">
                            Clase{entry.size_bytes > 0 ? ` · ${formatBytes(entry.size_bytes)}` : ''}
                          </span>
                        </div>
                        <div className="trash-entry__actions">
                          <button
                            type="button"
                            className="button button--link"
                            disabled={busyKey !== null}
                            onClick={() => void restoreMany(entry.entry_id, [entry])}
                          >
                            <IconRestore size={14} className="button__icon" />
                            Restaurar
                          </button>
                          <button
                            type="button"
                            className="button button--quiet-danger"
                            disabled={busyKey !== null}
                            onClick={() => {
                              setActionError(null);
                              setPending({ kind: 'purge', entry });
                            }}
                          >
                            <IconTrash size={14} className="button__icon" />
                            Eliminar
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      <ConfirmDialog
        open={pending !== null}
        title={pending?.kind === 'empty' ? '¿Vaciar la papelera?' : '¿Eliminar definitivamente?'}
        message={
          pending?.kind === 'empty'
            ? `Se eliminarán para siempre ${pluralize(entries.length, 'elemento')}, incluidas sus grabaciones. No se puede deshacer.`
            : pending
              ? `«${pending.entry.title}» y su grabación se borrarán del disco. No se puede deshacer.`
              : ''
        }
        confirmLabel={pending?.kind === 'empty' ? 'Vaciar' : 'Eliminar para siempre'}
        destructive
        busy={busyKey !== null}
        error={actionError}
        onConfirm={() => void confirmPending()}
        onCancel={() => {
          setPending(null);
          setActionError(null);
        }}
      />
    </section>
  );
}
