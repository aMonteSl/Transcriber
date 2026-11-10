/**
 * Chat con la clase: preguntas sobre la transcripción respondidas por un
 * modelo de lenguaje local (Ollama). Nada sale del equipo.
 *
 * - Sugerencias de un toque para lo habitual (resumen, acuerdos, tareas).
 * - La respuesta se pinta según se genera y se puede detener.
 * - Si se le pregunta cuándo se dijo algo, la marca de tiempo de la respuesta
 *   salta el reproductor a ese instante.
 * - Si Ollama no está listo, el panel explica qué falta en lugar de fallar.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { useClassChat } from '../hooks/useClassChat';
import { describeApiError } from '../services/api';
import type { ChatStatus } from '../types/api';
import { ChatMarkdown } from './ChatMarkdown';
import { ConfirmDialog } from './ConfirmDialog';
import { ErrorMessage } from './ErrorMessage';
import { IconChat, IconSend, IconStop } from './icons';

interface ChatPanelProps {
  recordingId: string;
  /** Salta el reproductor (si la clase conserva su grabación). */
  onSeek?: (seconds: number) => void;
}

const SUGGESTIONS: { label: string; question: string }[] = [
  {
    label: 'Resumen por puntos',
    question: 'Hazme un resumen de la clase por puntos, con lo más importante.',
  },
  {
    label: '¿Qué se acordó al final?',
    question: '¿Qué se acordó al final? Dime solo lo importante.',
  },
  {
    label: 'Tareas y fechas',
    question: '¿Qué tareas, entregas, fechas o exámenes se mencionan?',
  },
  {
    label: 'Conceptos clave',
    question: '¿Cuáles son los conceptos clave que se explican y qué significa cada uno?',
  },
];

/** Qué falta para poder chatear y cómo arreglarlo. */
function SetupHelp({ status, onRecheck }: { status: ChatStatus | null; onRecheck: () => void }) {
  const model = status?.model ?? 'qwen3.5:9b';
  return (
    <div className="chat__setup">
      {status === null && (
        <p>No se ha podido consultar el estado del chat. Comprueba que el backend esté arrancado.</p>
      )}
      {status?.issue === 'disabled' && (
        <p>
          El chat está desactivado. Actívalo con <code>CHAT_ENABLED=true</code> en{' '}
          <code>backend/.env</code> y reinicia el backend.
        </p>
      )}
      {status?.issue === 'unreachable' && (
        <>
          <p>
            El chat usa un modelo de lenguaje que se ejecuta en tu equipo con <strong>Ollama</strong>, y
            ahora mismo Ollama no responde en <code>{status.base_url}</code>.
          </p>
          <ol>
            <li>
              Instala Ollama desde <code>ollama.com/download</code> (o{' '}
              <code>winget install Ollama.Ollama</code>) y ábrelo.
            </li>
            <li>
              Descarga el modelo: <code>ollama pull {model}</code>
            </li>
          </ol>
        </>
      )}
      {status?.issue === 'model_missing' && (
        <>
          <p>
            Ollama está arrancado, pero el modelo <code>{model}</code> no está descargado. En una
            terminal:
          </p>
          <p>
            <code>ollama pull {model}</code>
          </p>
          {status.installed_models.length > 0 && (
            <p className="field__hint">
              Modelos ya descargados: {status.installed_models.join(', ')}. Puedes usar uno de ellos
              con <code>CHAT_MODEL</code> en <code>backend/.env</code>.
            </p>
          )}
        </>
      )}
      <button type="button" className="button" onClick={onRecheck}>
        Volver a comprobar
      </button>
    </div>
  );
}

export function ChatPanel({ recordingId, onSeek }: ChatPanelProps) {
  const [draft, setDraft] = useState('');
  const restoreQuestion = useCallback(
    (question: string) => setDraft((current) => current || question),
    [],
  );
  const { status, statusLoading, messages, pending, error, send, stop, clear, recheck, dismissError } =
    useClassChat(recordingId, restoreQuestion);
  const [confirmClear, setConfirmClear] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [clearError, setClearError] = useState<string | null>(null);
  const logRef = useRef<HTMLDivElement>(null);
  const stickRef = useRef(true);

  // Seguir el final de la conversación mientras llega texto, salvo que el
  // usuario haya subido a releer algo.
  useEffect(() => {
    const log = logRef.current;
    if (log && stickRef.current) {
      log.scrollTop = log.scrollHeight;
    }
  }, [messages, pending]);

  const available = status?.available === true;
  const busy = pending !== null;
  const empty = messages.length === 0 && !busy;

  const submit = (question: string) => {
    if (!available || busy || !question.trim()) {
      return;
    }
    stickRef.current = true;
    send(question);
    setDraft('');
  };

  const handleClear = async () => {
    setClearing(true);
    setClearError(null);
    try {
      await clear();
      setConfirmClear(false);
    } catch (cause: unknown) {
      setClearError(describeApiError(cause, 'No se pudo borrar la conversación.'));
    } finally {
      setClearing(false);
    }
  };

  return (
    <section className="panel chat" aria-label="Chat con la clase">
      <header className="panel__header">
        <div>
          <h2 className="panel__title chat__title">
            <IconChat size={18} />
            Pregunta a la clase
          </h2>
          <p className="panel__subtitle">
            {status
              ? `Modelo local ${status.model} (Ollama). Nada sale de tu equipo.`
              : 'Un modelo de lenguaje local responde sobre esta transcripción.'}
          </p>
        </div>
        {messages.length > 0 && (
          <button
            type="button"
            className="button button--ghost"
            disabled={busy}
            onClick={() => {
              setClearError(null);
              setConfirmClear(true);
            }}
          >
            Nueva conversación
          </button>
        )}
      </header>

      {statusLoading && !status ? (
        <p className="field__hint">Comprobando el modelo de lenguaje…</p>
      ) : (
        !available && <SetupHelp status={status} onRecheck={recheck} />
      )}

      {!empty && (
        <div
          ref={logRef}
          className="chat__log"
          role="log"
          aria-live="polite"
          onScroll={(event) => {
            const log = event.currentTarget;
            stickRef.current = log.scrollHeight - log.scrollTop - log.clientHeight < 48;
          }}
        >
          {messages.map((message) =>
            message.role === 'user' ? (
              <div key={message.id} className="chat__message chat__message--user">
                <p>{message.content}</p>
              </div>
            ) : (
              <div key={message.id} className="chat__message chat__message--assistant">
                <ChatMarkdown text={message.content} onSeek={onSeek} />
                {message.interrupted && <p className="chat__note">Respuesta interrumpida.</p>}
              </div>
            ),
          )}
          {pending && (
            <>
              <div className="chat__message chat__message--user">
                <p>{pending.question}</p>
              </div>
              <div className="chat__message chat__message--assistant">
                {pending.text ? (
                  <ChatMarkdown text={pending.text} onSeek={onSeek} />
                ) : (
                  <p className="chat__note chat__note--working">
                    <span className="badge__dot" />
                    {pending.note ?? 'Leyendo la transcripción…'}
                  </p>
                )}
              </div>
            </>
          )}
        </div>
      )}

      <ErrorMessage message={error} onDismiss={dismissError} />

      {available && empty && (
        <div className="chat__suggestions" role="group" aria-label="Preguntas sugeridas">
          {SUGGESTIONS.map((suggestion) => (
            <button
              key={suggestion.label}
              type="button"
              className="chat__suggestion"
              onClick={() => submit(suggestion.question)}
            >
              {suggestion.label}
            </button>
          ))}
        </div>
      )}

      {(available || busy) && (
        <form
          className="chat__composer"
          onSubmit={(event) => {
            event.preventDefault();
            submit(draft);
          }}
        >
          <textarea
            className="field__control chat__input"
            rows={2}
            value={draft}
            maxLength={4000}
            placeholder="Pregunta algo sobre esta clase… (Intro para enviar, Mayús+Intro para salto de línea)"
            aria-label="Pregunta sobre la clase"
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                submit(draft);
              }
            }}
          />
          {busy ? (
            <button type="button" className="button chat__send" onClick={stop}>
              <IconStop size={15} className="button__icon" />
              Detener
            </button>
          ) : (
            <button
              type="submit"
              className="button button--primary chat__send"
              disabled={!draft.trim()}
            >
              <IconSend size={15} className="button__icon" />
              Enviar
            </button>
          )}
        </form>
      )}

      {available && (
        <p className="field__hint">
          Lee la transcripción entera antes de responder, pero es un modelo pequeño y puede
          equivocarse: contrasta lo importante. Si quieres saber cuándo se dijo algo, pregúntale
          «¿en qué minuto…?».
        </p>
      )}

      <ConfirmDialog
        open={confirmClear}
        title="¿Empezar una conversación nueva?"
        message="Se borrarán las preguntas y respuestas de esta clase. La transcripción y la grabación no se tocan."
        confirmLabel="Borrar conversación"
        destructive
        busy={clearing}
        error={clearError}
        onConfirm={() => void handleClear()}
        onCancel={() => setConfirmClear(false)}
      />
    </section>
  );
}
