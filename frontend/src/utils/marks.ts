/**
 * Nombres en español de las familias de marca que detecta el limpiador.
 *
 * El backend devuelve códigos estables (`zero_width`, `metadata`...); aquí se
 * traducen y se explican. Si aparece un código nuevo que esta tabla no
 * conozca, se muestra tal cual en lugar de romper la página.
 */

import type { MarkKind, SanitizeFinding, SanitizeOptions } from '../types/api';

interface MarkLabel {
  label: string;
  hint: string;
}

/**
 * Opción que controla cada familia.
 *
 * Sirve para dos cosas: explicar por qué algo no se ha eliminado y ofrecer
 * quitarlo de un clic sin que haya que adivinar qué casilla toca.
 */
const CONTROLLED_BY: Record<MarkKind, keyof SanitizeOptions> = {
  zero_width: 'removeInvisible',
  variation_selector: 'removeInvisible',
  tag: 'removeInvisible',
  bidi_control: 'removeInvisible',
  soft_hyphen: 'removeInvisible',
  private_use: 'removeInvisible',
  noncharacter: 'removeInvisible',
  control: 'removeInvisible',
  exotic_space: 'normalizeSpaces',
  line_separator: 'normalizeSpaces',
  typography: 'normalizePunctuation',
  homoglyph: 'normalizeHomoglyphs',
  styled_ascii: 'normalizeHomoglyphs',
  metadata: 'stripMetadata',
  hidden_text: 'removeHiddenContent',
  annotation: 'removeHiddenContent',
  embedded_script: 'removeHiddenContent',
  white_text: 'removeWhiteText',
  provenance: 'stripMetadata',
  appended_data: 'removeHiddenContent',
};

/** Por qué una familia se queda en el documento aunque se haya detectado. */
const KEPT_BECAUSE: Partial<Record<MarkKind, string>> = {
  typography: 'En español la raya de diálogo y las comillas curvas son correctas, así que no se tocan por defecto.',
  homoglyph: 'Cambiar letras es alterar el texto, así que no se hace sin pedirlo.',
  styled_ascii: 'Cambiar letras es alterar el texto, así que no se hace sin pedirlo.',
  white_text: 'Sobre un fondo oscuro o una imagen ese texto se lee perfectamente: borrarlo sería borrar contenido.',
};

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
  provenance: {
    label: 'Credenciales de contenido',
    hint: 'El manifiesto C2PA que acompaña a muchas imágenes y dice con qué se generaron o editaron.',
  },
  appended_data: {
    label: 'Datos pegados al final',
    hint: 'Bytes escondidos detrás del final del fichero: ningún visor los muestra, pero viajan con él.',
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

/** Casilla que gobierna esa familia, para activarla desde el propio informe. */
export function markOption(kind: MarkKind): keyof SanitizeOptions | null {
  return CONTROLLED_BY[kind] ?? null;
}

/** Qué se ha hecho con la familia, en una línea. */
export function markOutcome(finding: SanitizeFinding): string {
  if (finding.removed) {
    return finding.count === 1 ? 'Se ha quitado.' : `Se han quitado las ${finding.count}.`;
  }
  return KEPT_BECAUSE[finding.kind] ?? 'Se ha dejado tal cual: activa su casilla si quieres quitarlo.';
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
