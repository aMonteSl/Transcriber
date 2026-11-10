/** Servicio del chat sobre la transcripción de una clase (modelo local, Ollama). */

import { api } from './api';
import type { ChatConversation, ChatEvent, ChatMessage, ChatStatus } from '../types/api';

/** Si Ollama responde y tiene descargado el modelo configurado. */
export function fetchChatStatus(signal?: AbortSignal): Promise<ChatStatus> {
  return api.get<ChatStatus>('/chat/status', signal);
}

/** Conversación guardada de la clase (vacía si nunca se le ha preguntado). */
export async function fetchConversation(
  recordingId: string,
  signal?: AbortSignal,
): Promise<ChatMessage[]> {
  const response = await api.get<ChatConversation>(
    `/transcriptions/${encodeURIComponent(recordingId)}/chat`,
    signal,
  );
  return response.messages;
}

/** Borra los mensajes de la clase para empezar una conversación nueva. */
export function clearConversation(recordingId: string, signal?: AbortSignal): Promise<void> {
  return api.remove(`/transcriptions/${encodeURIComponent(recordingId)}/chat`, signal);
}

/**
 * Pregunta sobre la clase. `onEvent` recibe la respuesta según se genera;
 * abortar `signal` la detiene (el servidor guarda lo generado hasta entonces).
 */
export function askClass(
  recordingId: string,
  message: string,
  onEvent: (event: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return api.streamJson<ChatEvent>(
    `/transcriptions/${encodeURIComponent(recordingId)}/chat`,
    { message },
    onEvent,
    signal,
  );
}
