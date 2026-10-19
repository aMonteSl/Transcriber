/** Descargar la grabación: el original tal cual o convertida al vuelo. */

import { useState } from 'react';

import { audioUrl, downloadUrl } from '../services/transcriptions';
import type { ClassDetail, DownloadFormat } from '../types/api';
import { formatBytes } from '../utils/format';
import { Modal } from './Modal';
import { IconDownload } from './icons';

const FORMATS: { format: DownloadFormat; label: string; hint: string; bitrates: string[] }[] = [
  { format: 'mp3', label: 'MP3', hint: 'Compatible con todo. Con pérdida.', bitrates: ['96k', '128k', '192k'] },
  { format: 'm4a', label: 'M4A (AAC)', hint: 'Mejor calidad que MP3 al mismo tamaño.', bitrates: ['96k', '128k', '160k', '192k'] },
  { format: 'ogg', label: 'OGG (Opus)', hint: 'El más pequeño para voz.', bitrates: ['32k', '48k', '64k', '96k'] },
  { format: 'wav', label: 'WAV', hint: 'Sin comprimir: grande, sin pérdida.', bitrates: [] },
];

interface DownloadDialogProps {
  open: boolean;
  detail: ClassDetail;
  onClose: () => void;
}

export function DownloadDialog({ open, detail, onClose }: DownloadDialogProps) {
  const [format, setFormat] = useState<DownloadFormat>('mp3');
  const [bitrate, setBitrate] = useState('128k');
  const chosen = FORMATS.find((item) => item.format === format) ?? FORMATS[0]!;
  const effectiveBitrate = chosen.bitrates.includes(bitrate) ? bitrate : chosen.bitrates[0];

  return (
    <Modal open={open} title="Descargar la grabación" onClose={onClose}>
      <div className="form">
        {detail.audio && (
          <section className="download__original">
            <div>
              <strong>Archivo original</strong>
              <p className="field__hint">
                {detail.original_filename} · {formatBytes(detail.audio.size_bytes)}
              </p>
            </div>
            <a className="button" href={audioUrl(detail.id, true)} download>
              <IconDownload size={15} className="button__icon" />
              Descargar original
            </a>
          </section>
        )}

        <hr className="divider" />

        <p className="field__label">Convertir a otro formato</p>
        <div className="download__formats" role="radiogroup" aria-label="Formato">
          {FORMATS.map((item) => (
            <label key={item.format} className={`checkbox${format === item.format ? ' checkbox--checked' : ''}`}>
              <input
                type="radio"
                name="download-format"
                checked={format === item.format}
                onChange={() => {
                  setFormat(item.format);
                  if (item.bitrates.length > 0 && !item.bitrates.includes(bitrate)) {
                    setBitrate(item.bitrates[Math.min(1, item.bitrates.length - 1)] ?? '');
                  }
                }}
              />
              <span>
                <span className="checkbox__label">{item.label}</span>
                <span className="checkbox__hint">{item.hint}</span>
              </span>
            </label>
          ))}
        </div>

        {chosen.bitrates.length > 0 && (
          <div className="field">
            <label className="field__label" htmlFor="download-bitrate">
              Calidad
            </label>
            <select
              id="download-bitrate"
              className="field__control"
              value={effectiveBitrate}
              onChange={(event) => setBitrate(event.target.value)}
            >
              {chosen.bitrates.map((value) => (
                <option key={value} value={value}>
                  {value.replace('k', ' kbit/s')}
                </option>
              ))}
            </select>
          </div>
        )}

        <p className="field__hint">
          La conversión se hace al vuelo y no se guarda nada en el servidor: la descarga empieza
          enseguida y termina cuando FFmpeg acaba.
        </p>

        <div className="dialog__actions">
          <button type="button" className="button" onClick={onClose}>
            Cerrar
          </button>
          <a
            className="button button--primary"
            href={downloadUrl(detail.id, format, chosen.bitrates.length > 0 ? effectiveBitrate : undefined)}
            download
          >
            <IconDownload size={15} className="button__icon" />
            Descargar {chosen.label}
          </a>
        </div>
      </div>
    </Modal>
  );
}
