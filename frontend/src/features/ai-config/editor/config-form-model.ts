export function safeCanvasReturn(value: string | null): string | null {
  if (!value || value.includes('\\') || /[\x00-\x20]/.test(value)) return null;
  const rawPath = value.split(/[?#]/, 1)[0];
  if (!/^\/canvas-app\/canvas\/[A-Za-z0-9_-]{1,64}$/.test(rawPath) || /%(?:2f|5c|2e)/i.test(rawPath)) return null;
  const url = new URL(value, 'https://host.invalid');
  return url.origin === 'https://host.invalid' && url.pathname === rawPath
    ? `${url.pathname}${url.search}${url.hash}`
    : null;
}
