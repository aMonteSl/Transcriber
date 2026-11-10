/**
 * Chat con una clase: estado del modelo local, conversación guardada y la
 * respuesta que se está generando.
 *
 * La respuesta llega en streaming; `stop()` corta la conexión y el servidor
 * deja de generar. Lo ya escrito se conserva en pantalla (y en el servidor)
 * marcado como interrumpido.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, describeApiError } from '../services/api';
import { askClass, clearConversation, fetchChatStatus, fetchConversation } from '../services/chat';
import type { ChatEvent, ChatMessage, ChatStatus } from '../types/api';

/** Respuesta en curso. */
export interface PendingAnswer {
  question: string;
  text: string;
  /** Aviso de progreso mientras aún no hay texto (p. ej. preparando una clase larga). */
  note: string | null;
}

interface UseClassChatResult {
  status: ChatStatus | null;
  statusLoading: boolean;
  messages: ChatMessage[];
  pending: PendingAnswer | null;
  error: string | null;
  send: (question: string) => void;
  stop: () => void;
  clear: () => Promise<void>;
  recheck: () => void;
  dismissError: () => void;
}

function localMessage(role: ChatMessage['role'], content: string, interrupted = false): ChatMessage {
  return {
    id: `local-${role}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    role,
    content,
    created_at: new Date().toISOString(),
    model: null,
    interrupted,
  };
}

export function useClassChat(
  recordingId: string | null,
  /** Una pregunta se quedó sin respuesta (detenida o fallida antes de empezar). */
  onUnanswered?: (question: string) => void,
): UseClassChatResult {
  const [status, setStatus] = useState<ChatStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(true);
  const [statusTick, setStatusTick] = useState(0);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pending, setPending] = useState<PendingAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const pendingRef = useRef<PendingAnswer | null>(null);
  const onUnansweredRef = useRef(onUnanswered);
  useEffect(() => {
    onUnansweredRef.current = onUnanswered;
  }, [onUnanswered]);

  const updatePending = useCallback((next: PendingAnswer | null) => {
    pendingRef.current = next;
    setPending(next);
  }, []);

  // Estado del modelo: al montar y cada vez que el usuario pide «volver a comprobar».
  useEffect(() => {
    const controller = new AbortController();
    fetchChatStatus(controller.signal)
      .then((result) => setStatus(result))
      .catch(() => {
        if (!controller.signal.aborted) {
          setStatus(null);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setStatusLoading(false);
        }
      });
    return () => controller.abort();
  }, [statusTick]);

  // Conversación guardada de esta clase. El panel se monta con `key` por
  // clase, así que el estado siempre empieza vacío y no hay que reiniciarlo.
  useEffect(() => {
    if (!recordingId) {
      return;
    }
    const controller = new AbortController();
    fetchConversation(recordingId, controller.signal)
      .then((saved) => setMessages(saved))
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) {
          setError(describeApiError(cause, 'No se pudo cargar la conversación.'));
        }
      });
    return () => {
      controller.abort();
      // Cambiar de clase (o salir) detiene la respuesta en curso.
      controllerRef.current?.abort();
      controllerRef.current = null;
      pendingRef.current = null;
      setPending(null);
    };
  }, [recordingId]);

  const send = useCallback(
    (rawQuestion: string) => {
      const question = rawQuestion.trim();
      if (!recordingId || !question || pendingRef.current) {
        return;
      }
      const controller = new AbortController();
      controllerRef.current = controller;
      setError(null);
      updatePending({ question, text: '', note: null });

      const keepPartial = () => {
        const partial = pendingRef.current;
        if (!partial) {
          return;
        }
        if (partial.text.trim()) {
          setMessages((current) => [
            ...current,
            localMessage('user', partial.question),
            localMessage('assistant', partial.text.trim(), true),
          ]);
        } else {
          // Sin respuesta no se guarda nada: la pregunta vuelve al redactor.
          onUnansweredRef.current?.(partial.question);
        }
      };

      const onEvent = (event: ChatEvent) => {
        const current = pendingRef.current;
        if (!current || controllerRef.current !== controller) {
          return;
        }
        switch (event.type) {
          case 'status':
            updatePending({ ...current, note: event.message });
            break;
          case 'start':
            updatePending({ ...current, note: null });
            break;
          case 'delta':
            updatePending({ ...current, note: null, text: current.text + event.text });
            break;
          case 'done':
            setMessages((list) => [
              ...list,
              event.user_message,
              event.message ?? localMessage('assistant', current.text.trim()),
            ]);
            updatePending(null);
            break;
          case 'error':
            keepPartial();
            updatePending(null);
            setError(
              describeApiError(
                new ApiError(event.message, 200, event.error, event.detail),
                'El modelo de lenguaje no ha podido responder.',
              ),
            );
            break;
        }
      };

      askClass(recordingId, question, onEvent, controller.signal)
        .then(() => {
          // El stream se cerró sin `done` ni `error` (backend reiniciado a medias).
          if (controllerRef.current === controller && pendingRef.current) {
            keepPartial();
            updatePending(null);
            setError('La respuesta se ha cortado antes de terminar.');
          }
        })
        .catch((cause: unknown) => {
          if (controllerRef.current !== controller) {
            return;
          }
          keepPartial();
          updatePending(null);
          if (!controller.signal.aborted) {
            setError(describeApiError(cause, 'No se pudo enviar la pregunta.'));
            if (cause instanceof ApiError && cause.status === 503) {
              setStatusTick((tick) => tick + 1); // Ollama se ha parado: refrescar el estado
            }
          }
        })
        .finally(() => {
          if (controllerRef.current === controller) {
            controllerRef.current = null;
          }
        });
    },
    [recordingId, updatePending],
  );

  const stop = useCallback(() => {
    controllerRef.current?.abort();
  }, []);

  const clear = useCallback(async () => {
    if (!recordingId) {
      return;
    }
    await clearConversation(recordingId);
    setMessages([]);
    setError(null);
  }, [recordingId]);

  const recheck = useCallback(() => {
    setStatusLoading(true);
    setStatusTick((tick) => tick + 1);
  }, []);
  const dismissError = useCallback(() => setError(null), []);

  return { status, statusLoading, messages, pending, error, send, stop, clear, recheck, dismissError };
}
