/**
 * Pinta la respuesta del modelo: párrafos, viñetas, listas numeradas, negritas
 * y marcas de tiempo.
 *
 * No es un Markdown completo (ni hace falta una librería para esto): cubre lo
 * que un modelo escribe al resumir. Nunca se inyecta HTML: todo son nodos de
 * React, así que el texto del modelo no puede colar marcado.
 *
 * Las marcas de tiempo entre corchetes (`[12:34]`, `[1:02:31]`) se convierten
 * en botones que saltan el reproductor a ese instante.
 */

import type { ReactNode } from 'react';

interface ChatMarkdownProps {
  text: string;
  /** Si se da, las marcas de tiempo son pulsables. */
  onSeek?: (seconds: number) => void;
}

type Block =
  | { kind: 'paragraph'; lines: string[] }
  | { kind: 'heading'; text: string }
  | { kind: 'list'; ordered: boolean; items: string[] };

const BULLET = /^\s*[-*•]\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;
const HEADING = /^\s*#{1,6}\s+(.*)$/;
const BRACKETS = /\[([^\]\n]{1,60})\]/g;
const TIMECODE = /(?:\d{1,2}:)?\d{1,2}:\d{2}/g;
const BOLD = /\*\*([^*\n]+)\*\*/g;

function parseBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  for (const line of text.split('\n')) {
    const last = blocks[blocks.length - 1];
    if (!line.trim()) {
      blocks.push({ kind: 'paragraph', lines: [] }); // separador
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      blocks.push({ kind: 'heading', text: heading[1] ?? '' });
      continue;
    }
    const bullet = BULLET.exec(line);
    const numbered = bullet ? null : NUMBERED.exec(line);
    const item = bullet ?? numbered;
    if (item) {
      const ordered = numbered !== null;
      if (last && last.kind === 'list' && last.ordered === ordered) {
        last.items.push(item[1] ?? '');
      } else {
        blocks.push({ kind: 'list', ordered, items: [item[1] ?? ''] });
      }
      continue;
    }
    if (last && last.kind === 'list' && /^\s{2,}\S/.test(line)) {
      // Línea de continuación de la viñeta anterior.
      const index = last.items.length - 1;
      last.items[index] = `${last.items[index] ?? ''} ${line.trim()}`;
      continue;
    }
    if (last && last.kind === 'paragraph' && last.lines.length > 0) {
      last.lines.push(line.trim());
    } else {
      blocks.push({ kind: 'paragraph', lines: [line.trim()] });
    }
  }
  return blocks.filter((block) => block.kind !== 'paragraph' || block.lines.length > 0);
}

function toSeconds(timecode: string): number {
  return timecode.split(':').reduce((total, part) => total * 60 + Number(part), 0);
}

/** Convierte las marcas de tiempo de un tramo entre corchetes en botones. */
function renderBracket(
  inner: string,
  key: string,
  onSeek: ((seconds: number) => void) | undefined,
): ReactNode {
  const codes = inner.match(TIMECODE);
  if (!codes || !onSeek) {
    return `[${inner}]`;
  }
  const nodes: ReactNode[] = [];
  let cursor = 0;
  let position = 0;
  for (const match of inner.matchAll(TIMECODE)) {
    const start = match.index ?? 0;
    if (start > cursor) {
      nodes.push(inner.slice(cursor, start));
    }
    const code = match[0];
    nodes.push(
      <button
        key={`${key}-t${position}`}
        type="button"
        className="chat__time"
        onClick={() => onSeek(toSeconds(code))}
        title="Saltar a este instante de la grabación"
      >
        {code}
      </button>,
    );
    cursor = start + code.length;
    position += 1;
  }
  if (cursor < inner.length) {
    nodes.push(inner.slice(cursor));
  }
  return <span key={key}>{nodes}</span>;
}

function renderTimecodes(
  text: string,
  key: string,
  onSeek: ((seconds: number) => void) | undefined,
): ReactNode[] {
  const nodes: ReactNode[] = [];
  let cursor = 0;
  let position = 0;
  for (const match of text.matchAll(BRACKETS)) {
    const start = match.index ?? 0;
    if (start > cursor) {
      nodes.push(text.slice(cursor, start));
    }
    nodes.push(renderBracket(match[1] ?? '', `${key}-b${position}`, onSeek));
    cursor = start + match[0].length;
    position += 1;
  }
  if (cursor < text.length) {
    nodes.push(text.slice(cursor));
  }
  return nodes;
}

function renderInline(
  text: string,
  key: string,
  onSeek: ((seconds: number) => void) | undefined,
): ReactNode[] {
  const nodes: ReactNode[] = [];
  let cursor = 0;
  let position = 0;
  for (const match of text.matchAll(BOLD)) {
    const start = match.index ?? 0;
    if (start > cursor) {
      nodes.push(...renderTimecodes(text.slice(cursor, start), `${key}-p${position}`, onSeek));
    }
    nodes.push(
      <strong key={`${key}-s${position}`}>
        {renderTimecodes(match[1] ?? '', `${key}-s${position}`, onSeek)}
      </strong>,
    );
    cursor = start + match[0].length;
    position += 1;
  }
  if (cursor < text.length) {
    nodes.push(...renderTimecodes(text.slice(cursor), `${key}-p${position}`, onSeek));
  }
  return nodes;
}

export function ChatMarkdown({ text, onSeek }: ChatMarkdownProps) {
  const blocks = parseBlocks(text);
  return (
    <div className="chat__prose">
      {blocks.map((block, index) => {
        const key = `b${index}`;
        if (block.kind === 'heading') {
          return (
            <p key={key} className="chat__heading">
              {renderInline(block.text, key, onSeek)}
            </p>
          );
        }
        if (block.kind === 'list') {
          const List = block.ordered ? 'ol' : 'ul';
          return (
            <List key={key}>
              {block.items.map((item, position) => (
                <li key={`${key}-i${position}`}>{renderInline(item, `${key}-i${position}`, onSeek)}</li>
              ))}
            </List>
          );
        }
        return <p key={key}>{renderInline(block.lines.join(' '), key, onSeek)}</p>;
      })}
    </div>
  );
}
