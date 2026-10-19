/** Textos compartidos por varias pantallas. */

/** Aviso del diálogo de borrado de una asignatura, según cuántas clases arrastra. */
export function cascadeMessage(classCount: number): string {
  if (classCount === 0) {
    return 'No tiene clases. Podrás restaurarla desde Ajustes hasta que caduque.';
  }
  if (classCount === 1) {
    return 'Su única clase irá también a la papelera. Podrás restaurarlo todo desde Ajustes hasta que caduque.';
  }
  return `Sus ${classCount} clases irán también a la papelera. Podrás restaurarlo todo desde Ajustes hasta que caduque.`;
}
