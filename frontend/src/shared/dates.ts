// Older API resources still serialize MySQL's naive UTC values.
export function serverDate(value: string): Date {
  return new Date(/(?:Z|[+-]\d\d:\d\d)$/.test(value) ? value : `${value}Z`);
}
