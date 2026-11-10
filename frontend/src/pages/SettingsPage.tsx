/** Ajustes: apariencia, papelera, chat y estado del backend. */

import { useEffect, useState } from 'react';

import { ErrorMessage } from '../components/ErrorMessage';
import { ThemeToggle } from '../components/ThemeToggle';
import { TrashPanel } from '../components/TrashPanel';
import { useRuntime } from '../hooks/useRuntime';
import { useTheme } from '../hooks/useTheme';
import { fetchChatStatus } from '../services/chat';
import type { ChatStatus } from '../types/api';

const THEME_LABEL = {
  system: 'Automático: sigue al sistema operativo',
  light: 'Claro, siempre',
  dark: 'Oscuro, siempre',
} as const;

/** Insignia de sí/no con el color del estado. */
function StatusBadge({ ok, yes = 'Sí', no = 'No' }: { ok: boolean; yes?: string; no?: string }) {
  return (
    <span className={`badge ${ok ? 'badge--completed' : 'badge--failed'}`}>{ok ? yes : no}</span>
  );
}

const CHAT_ISSUE_LABEL = {
  disabled: 'Desactivado',
  unreachable: 'Ollama no responde',
  model_missing: 'Falta el modelo',
} as const;

export function SettingsPage() {
  const { health, loading, error } = useRuntime();
  const [chat, setChat] = useState<ChatStatus | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchChatStatus(controller.signal)
      .then(setChat)
      .catch(() => undefined); // el fallo del backend ya lo muestra `useRuntime`
    return () => controller.abort();
  }, []);
  const { preference, theme } = useTheme();

  return (
    <div className="page page--narrow">
      <header className="page__header">
        <h1 className="page__title">Ajustes</h1>
        <p className="page__subtitle">
          Apariencia, papelera y estado del backend. La configuración del servidor se cambia en{' '}
          <code>backend/.env</code>.
        </p>
      </header>

      <section className="panel">
        <header className="panel__header">
          <h2 className="panel__title">Apariencia</h2>
          <ThemeToggle />
        </header>
        <p className="field__hint">
          {THEME_LABEL[preference]}
          {preference === 'system' ? ` (ahora mismo, ${theme === 'dark' ? 'oscuro' : 'claro'})` : ''}
        </p>
      </section>

      <TrashPanel />

      {loading && <p className="field__hint">Consultando el backend...</p>}
      <ErrorMessage message={error} />

      {health && (
        <>
          <section className="panel">
            <header className="panel__header">
              <h2 className="panel__title">Servicio</h2>
              <StatusBadge
                ok={health.status === 'ok'}
                yes="Operativo"
                no="Degradado"
              />
            </header>
            <dl className="details">
              <div>
                <dt>Versión</dt>
                <dd>{health.version}</dd>
              </div>
              <div>
                <dt>Entorno</dt>
                <dd>{health.environment}</dd>
              </div>
              <div>
                <dt>FFmpeg</dt>
                <dd>
                  <StatusBadge ok={health.ffmpeg.available} yes="Disponible" no="No encontrado" />
                </dd>
              </div>
            </dl>
            {!health.ffmpeg.available && health.ffmpeg.detail && (
              <p className="field__hint field__hint--error">{health.ffmpeg.detail}</p>
            )}
          </section>

          <section className="panel">
            <header className="panel__header">
              <h2 className="panel__title">Transcripción</h2>
              <StatusBadge
                ok={health.transcription.available}
                yes="Lista"
                no="No disponible"
              />
            </header>
            <dl className="details">
              <div>
                <dt>Motor</dt>
                <dd>{health.transcription.engine}</dd>
              </div>
              <div>
                <dt>Modelo</dt>
                <dd>{health.transcription.model}</dd>
              </div>
              <div>
                <dt>Dispositivo</dt>
                <dd>
                  {health.transcription.requested_device} → {health.transcription.resolved_device} ·{' '}
                  {health.transcription.compute_type}
                </dd>
              </div>
              <div>
                <dt>GPU (CTranslate2)</dt>
                <dd>
                  {health.transcription.gpu.name ??
                    (health.transcription.gpu_available ? 'Disponible' : 'No disponible')}
                </dd>
              </div>
            </dl>
            {health.transcription.detail && (
              <p className="field__hint field__hint--error">{health.transcription.detail}</p>
            )}
          </section>

          <section className="panel">
            <header className="panel__header">
              <h2 className="panel__title">Diarización de hablantes</h2>
              <StatusBadge
                ok={health.diarization.available}
                yes="Lista"
                no="No disponible"
              />
            </header>
            <dl className="details">
              <div>
                <dt>Activada</dt>
                <dd>
                  <StatusBadge ok={health.diarization.enabled} />
                </dd>
              </div>
              <div>
                <dt>Modelo</dt>
                <dd>{health.diarization.model ?? '-'}</dd>
              </div>
              <div>
                <dt>Dispositivo</dt>
                <dd>
                  {health.diarization.requested_device ?? '-'} →{' '}
                  {health.diarization.resolved_device ?? '-'}
                </dd>
              </div>
              <div>
                <dt>GPU (PyTorch)</dt>
                <dd>
                  {health.diarization.gpu_available ? 'Disponible' : 'No disponible'}
                  {health.transcription.gpu.torch_version
                    ? ` · torch ${health.transcription.gpu.torch_version}`
                    : ''}
                </dd>
              </div>
              <div>
                <dt>Token de Hugging Face</dt>
                <dd>
                  <StatusBadge
                    ok={health.diarization.token_configured}
                    yes="Configurado"
                    no="Falta HF_TOKEN"
                  />
                </dd>
              </div>
            </dl>
            {health.diarization.detail && (
              <p className="field__hint">{health.diarization.detail}</p>
            )}
          </section>
        </>
      )}

      {chat && (
        <section className="panel">
          <header className="panel__header">
            <h2 className="panel__title">Chat con la clase</h2>
            <StatusBadge
              ok={chat.available}
              yes="Listo"
              no={chat.issue ? CHAT_ISSUE_LABEL[chat.issue] : 'No disponible'}
            />
          </header>
          <dl className="details">
            <div>
              <dt>Motor</dt>
              <dd>
                {chat.provider} · {chat.base_url}
              </dd>
            </div>
            <div>
              <dt>Modelo</dt>
              <dd>{chat.model}</dd>
            </div>
            <div>
              <dt>Contexto</dt>
              <dd>{chat.context_tokens.toLocaleString('es')} tokens</dd>
            </div>
            <div>
              <dt>Modelos descargados</dt>
              <dd>{chat.installed_models.length > 0 ? chat.installed_models.join(', ') : '-'}</dd>
            </div>
          </dl>
          {chat.issue === 'unreachable' && (
            <p className="field__hint">
              Instala y abre Ollama (<code>winget install Ollama.Ollama</code>) y descarga el modelo
              con <code>ollama pull {chat.model}</code>. El modelo se ejecuta en este equipo.
            </p>
          )}
          {chat.issue === 'model_missing' && (
            <p className="field__hint">
              Descarga el modelo con <code>ollama pull {chat.model}</code> o elige otro en{' '}
              <code>CHAT_MODEL</code>.
            </p>
          )}
        </section>
      )}
    </div>
  );
}
