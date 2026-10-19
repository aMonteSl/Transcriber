/**
 * Reproductor de audio nativo con selector de velocidad.
 *
 * Expone `seekTo()`, `unload()` y `reload()` por ref y notifica la posición
 * mediante el evento `timeupdate` del propio `<audio>` (sin sondeos). El
 * servidor sirve la grabación con soporte de `Range`, así que el navegador
 * puede saltar al minuto 56 sin descargarla entera.
 */

import { forwardRef, useCallback, useImperativeHandle, useRef, useState } from 'react';

const SPEEDS = [0.75, 1, 1.25, 1.5, 1.75, 2] as const;

export interface AudioPlayerHandle {
  seekTo: (seconds: number) => void;
  /**
   * Suelta la grabación: en Windows el archivo abierto por el reproductor
   * bloquea moverlo a la papelera. Se llama justo antes de borrar la clase.
   */
  unload: () => void;
  /** Vuelve a cargar la grabación tras un `unload()` que no llegó a nada. */
  reload: () => void;
}

interface AudioPlayerProps {
  src: string;
  onTimeUpdate?: (seconds: number) => void;
}

export const AudioPlayer = forwardRef<AudioPlayerHandle, AudioPlayerProps>(function AudioPlayer(
  { src, onTimeUpdate },
  ref,
) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const [speed, setSpeed] = useState<number>(1);
  const [failed, setFailed] = useState(false);

  useImperativeHandle(
    ref,
    () => ({
      seekTo: (seconds: number) => {
        const audio = audioRef.current;
        if (!audio) {
          return;
        }
        audio.currentTime = Math.max(0, seconds);
        void audio.play().catch(() => undefined);
      },
      unload: () => {
        const audio = audioRef.current;
        if (!audio) {
          return;
        }
        audio.pause();
        audio.removeAttribute('src');
        audio.load();
      },
      reload: () => {
        const audio = audioRef.current;
        if (!audio || audio.getAttribute('src') === src) {
          return;
        }
        audio.src = src;
        audio.load();
      },
    }),
    [src],
  );

  const changeSpeed = useCallback((value: number) => {
    setSpeed(value);
    if (audioRef.current) {
      audioRef.current.playbackRate = value;
    }
  }, []);

  return (
    <div className="player">
      <audio
        ref={audioRef}
        className="player__audio"
        controls
        preload="metadata"
        src={src}
        onTimeUpdate={(event) => onTimeUpdate?.(event.currentTarget.currentTime)}
        onSeeked={(event) => onTimeUpdate?.(event.currentTarget.currentTime)}
        onLoadedMetadata={(event) => {
          event.currentTarget.playbackRate = speed;
          setFailed(false);
        }}
        onError={() => setFailed(true)}
      >
        Tu navegador no puede reproducir este audio.
      </audio>

      <label className="player__speed">
        Velocidad
        <select value={speed} onChange={(event) => changeSpeed(Number(event.target.value))}>
          {SPEEDS.map((value) => (
            <option key={value} value={value}>
              {value}x
            </option>
          ))}
        </select>
      </label>

      {failed && (
        <p className="field__hint field__hint--error">
          No se pudo cargar la grabación. ¿Está arrancado el backend?
        </p>
      )}
    </div>
  );
});
