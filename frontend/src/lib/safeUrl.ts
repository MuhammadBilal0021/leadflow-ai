/** Returns a normalised http(s) URL, or null for anything that could execute, embed credentials or inject attributes. */
export function safeUrl(value: unknown): string | null {
  // eslint-disable-next-line no-control-regex
  if (typeof value !== 'string' || /[\s\\<>"\u0000-\u001f\u007f]/.test(value)) return null;
  try {
    const url = new URL(value);
    if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password || url.port) return null;
    return url.href;
  } catch {
    return null;
  }
}

export function hostname(value: unknown): string {
  const href = safeUrl(value);
  if (!href) return '';
  return new URL(href).hostname.replace(/^www\./, '');
}
