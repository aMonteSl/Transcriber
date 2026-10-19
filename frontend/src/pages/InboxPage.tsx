/**
 * «Grabaciones sin clasificar»: audios subidos para operar con ellos (o
 * clasificar más tarde). Sin asignatura, sin transcripción y fuera de la
 * biblioteca hasta que el usuario decida.
 */

import { useMemo, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { ErrorMessage } from '../components/ErrorMessage';
import { LibraryCard } from '../components/LibraryCard';
import { Notice, type NoticeKind } from '../components/Notice';
import { IconInbox, IconMerge, IconUpload } from '../components/icons';
import { useInbox } from '../hooks/useInbox';
import { describeApiError } from '../services/api';
import { createTranscription } from '../services/transcriptions';
import { acceptAttribute, validateFile } from '../utils/validation';

interface UploadState {
  name: string;
  status: 'uploading' | 'done' | 'error';
  message: string | null;
}

export function InboxPage() {
  const navigate = useNavigate();
  const { recordings, loading, error, reload } = useInbox();
  const [uploads, setUploads] = useState<UploadState[]>([]);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [notice, setNotice] = useState<{ kind: NoticeKind; message: string } | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const selectedSet = useMemo(() => new Set(selected), [selected]);

  const uploadFiles = async (files: FileList | File[]) => {
    const list = Array.from(files);
    if (list.length === 0) {
      return;
    }
    setUploading(true);
    setNotice(null);
    setUploads(list.map((file) => ({ name: file.name, status: 'uploading', message: null })));
    let done = 0;
    for (let index = 0; index < list.length; index += 1) {
      const file = list[index];
      if (!file) {
        continue;
      }
      const check = validateFile(file);
      if (!check.valid) {
        setUploads((current) =>
          current.map((item, position) =>
            position === index ? { ...item, status: 'error', message: check.error ?? 'Archivo no válido.' } : item,
          ),
        );
        continue;
      }
      try {
        await createTranscription({
          file,
          inbox: true,
          transcribe: false,
          fileModified: file.lastModified,
        });
        done += 1;
        setUploads((current) =>
          current.map((item, position) => (position === index ? { ...item, status: 'done' } : item)),
        );
      } catch (cause: unknown) {
        setUploads((current) =>
          current.map((item, position) =>
            position === index
              ? { ...item, status: 'error', message: describeApiError(cause, 'No se pudo subir.') }
              : item,
          ),
        );
      }
    }
    setUploading(false);
    await reload();
    if (done > 0) {
      setNotice({
        kind: 'success',
        message: done === 1 ? 'Grabación guardada en la bandeja.' : `${done} grabaciones guardadas en la bandeja.`,
      });
    }
  };

  const toggle = (id: string) =>
    setSelected((current) => (current.includes(id) ? current.filter((value) => value !== id) : [...current, id]));

  return (
    <div className="page">
      <header className="page__header page__header--row">
        <div>
          <h1 className="page__title">Grabaciones sin clasificar</h1>
          <p className="page__subtitle">
            {recordings.length === 0
              ? 'Sube audios para dividirlos, unirlos, mejorarlos o transcribirlos más tarde.'
              : `${recordings.length} grabación${recordings.length === 1 ? '' : 'es'} pendiente${
                  recordings.length === 1 ? '' : 's'
                } de clasificar.`}
          </p>
        </div>
        <div className="page__actions">
          <button
            type="button"
            className="button"
            disabled={selected.length < 2}
            onClick={() => navigate(`/operations/merge?sources=${selected.map(encodeURIComponent).join(',')}`)}
          >
            <IconMerge size={15} className="button__icon" />
            Unir seleccionadas{selected.length > 0 ? ` (${selected.length})` : ''}
          </button>
          <button
            type="button"
            className="button button--primary"
            disabled={uploading}
            onClick={() => inputRef.current?.click()}
          >
            <IconUpload size={16} className="button__icon" />
            Subir grabaciones
          </button>
        </div>
      </header>

      <div
        className={`dropzone dropzone--wide${dragging ? ' dropzone--active' : ''}${uploading ? ' dropzone--disabled' : ''}`}
        role="button"
        tabIndex={0}
        aria-disabled={uploading}
        onClick={() => !uploading && inputRef.current?.click()}
        onKeyDown={(event) => {
          if (!uploading && (event.key === 'Enter' || event.key === ' ')) {
            event.preventDefault();
            inputRef.current?.click();
          }
        }}
        onDragOver={(event) => {
          event.preventDefault();
          if (!uploading) {
            setDragging(true);
          }
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          if (!uploading) {
            void uploadFiles(event.dataTransfer.files);
          }
        }}
      >
        <IconUpload size={24} className="dropzone__icon" />
        <strong className="dropzone__filename">Arrastra aquí una o varias grabaciones</strong>
        <span className="dropzone__hint">
          Se guardan sin transcribir ni clasificar. Desde su página podrás dividirlas, unirlas,
          mejorarlas, transcribirlas o darles asignatura.
        </span>
      </div>
      <input
        ref={inputRef}
        type="file"
        multiple
        className="visually-hidden"
        accept={acceptAttribute}
        disabled={uploading}
        onChange={(event) => {
          if (event.target.files) {
            void uploadFiles(event.target.files);
          }
          event.target.value = '';
        }}
      />

      {uploads.length > 0 && (
        <ul className="upload-list">
          {uploads.map((item, index) => (
            <li key={`${item.name}-${index}`} className={`upload-list__item upload-list__item--${item.status}`}>
              <span className="upload-list__name">{item.name}</span>
              <span className="upload-list__status">
                {item.status === 'uploading' ? 'Subiendo...' : item.status === 'done' ? 'Guardada' : item.message}
              </span>
            </li>
          ))}
        </ul>
      )}

      <Notice kind={notice?.kind} message={notice?.message ?? null} onDismiss={() => setNotice(null)} />
      <ErrorMessage message={error} />

      {loading && recordings.length === 0 && (
        <div className="library" aria-hidden="true">
          <div className="skeleton" />
          <div className="skeleton" />
        </div>
      )}

      {!loading && recordings.length === 0 && (
        <div className="empty">
          <IconInbox size={30} className="empty__icon" />
          <p className="empty__title">La bandeja está vacía</p>
          <p className="empty__text">
            Aquí van los audios que subes solo para operar con ellos. También puedes subir una clase
            completa desde <Link to="/new">Nueva clase</Link>.
          </p>
        </div>
      )}

      {recordings.length > 0 && (
        <section className="library">
          {recordings.map((item) => (
            <LibraryCard
              key={item.id}
              item={item}
              subjectName={null}
              selected={selectedSet.has(item.id)}
              onToggle={() => toggle(item.id)}
            />
          ))}
        </section>
      )}
    </div>
  );
}
