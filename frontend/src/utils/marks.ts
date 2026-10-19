/**
 * Nombres en español de las familias de marca que detecta el limpiador.
 *
 * El backend devuelve códigos estables (`zero_width`, `metadata`...); aquí se
 * traducen y se explican. Si aparece un código nuevo que esta tabla no
 * conozca, se muestra tal cual en lugar de romper la página.
 */

import type { MarkKind, SanitizeFinding } from '../types/api';

interface MarkLabel {
  label: string;
  hint: string;
}

const LABELS: Record<MarkKind, MarkLabel> = {
  zero_width: {
    label: 'Caracteres de ancho cero',
    hint: 'No se ven ni ocupan sitio. El portador clásico de mensajes ocultos.',
  },
  variation_selector: {
    label: 'Selectores de variación',
    hint: 'Invisibles detrás de una letra normal: hoy son el canal favorito para esconder datos.',
  },
  tag: {
    label: 'Bloque de etiquetas',
    hint: 'Copia invisible del ASCII: puede esconder texto entero, incluso instrucciones para una IA.',
  },
  bidi_control: {
    label: 'Controles de dirección',
    hint: 'Invisibles que reordenan lo que lees respecto a lo que está escrito.',
  },
  soft_hyphen: {
    label: 'Guiones opcionales',
    hint: 'Invisibles salvo al partir palabra; rompen las búsquedas dentro del documento.',
  },
  private_use: {
    label: 'Caracteres de uso privado',
    hint: 'Sin significado estándar: cada programa dibuja lo que quiere.',
  },
  noncharacter: {
    label: 'No-caracteres',
    hint: 'Posiciones que Unicode reserva para que nunca sean letras.',
  },
  control: {
    label: 'Caracteres de control',
    hint: 'Restos de control sin función en un documento (se conservan tabuladores y saltos).',
  },
  exotic_space: {
    label: 'Espacios especiales',
    hint: 'Espacios no separables, finos o de otro ancho; parecen normales y rompen los saltos de línea.',
  },
  line_separator: {
    label: 'Separadores de línea',
    hint: 'Saltos de línea que casi ningún editor muestra como tales.',
  },
  typography: {
    label: 'Puntuación tipográfica',
    hint: 'Rayas, comillas curvas y puntos suspensivos. En español son correctos: solo se cambian si lo pides.',
  },
  homoglyph: {
    label: 'Letras de otro alfabeto',
    hint: 'Letras cirílicas o griegas con forma de latinas, infiltradas en palabras normales.',
  },
  styled_ascii: {
    label: 'Letras estilizadas',
    hint: 'Letras de ancho completo o matemáticas que imitan el alfabeto normal.',
  },
  metadata: {
    label: 'Metadatos del archivo',
    hint: 'Autor, empresa, programa que lo generó, rutas de tu disco e identificadores de edición.',
  },
  hidden_text: {
    label: 'Contenido oculto',
    hint: 'Texto marcado como oculto, revisiones, campos y texto dibujado en modo invisible.',
  },
  white_text: {
    label: 'Texto en blanco',
    hint: 'Solo se avisa: sobre un fondo oscuro es texto perfectamente visible.',
  },
  annotation: {
    label: 'Comentarios y anotaciones',
    hint: 'Comentarios del documento y notas adjuntas, con el nombre de quien los escribió.',
  },
  embedded_script: {
    label: 'Scripts incrustados',
    hint: 'JavaScript y acciones automáticas que el documento ejecutaría al abrirse.',
  },
};

/** Nombre legible de una familia de marca. */
export function markLabel(kind: MarkKind): string {
  return LABELS[kind]?.label ?? kind;
}

/** Explicación de una línea de qué es esa familia. */
export function markHint(kind: MarkKind): string {
  return LABELS[kind]?.hint ?? 'Marca detectada por el limpiador.';
}

/** `['U+200B', 'U+FE0F']` → `'U+200B, U+FE0F'` (vacío si no hay ejemplos). */
export function describeSamples(finding: SanitizeFinding): string {
  return finding.samples.join(', ');
}

/** Resumen de una línea para la cabecera del informe. */
export function summarizeReport(total: number, removed: number): string {
  if (total === 0) {
    return 'No se ha encontrado ninguna marca.';
  }
  if (removed === 0) {
    return `${total} ${total === 1 ? 'marca encontrada' : 'marcas encontradas'}, ninguna eliminada.`;
  }
  if (removed === total) {
    return `${removed} ${removed === 1 ? 'marca eliminada' : 'marcas eliminadas'}.`;
  }
  return `${removed} de ${total} marcas eliminadas; el resto solo se ha detectado.`;
}
