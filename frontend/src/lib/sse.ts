import type { StreamEvent } from '../types';

/** Parses complete SSE frames out of a buffer; returns the events and the incomplete remainder. */
export function parseFrames(buffer: string): { events: StreamEvent[]; rest: string } {
  const frames = buffer.split(/\r?\n\r?\n/);
  const rest = frames.pop() ?? '';
  const events: StreamEvent[] = [];
  for (const frame of frames) {
    const data = frame
      .split(/\r?\n/)
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).replace(/^ /, ''))
      .join('\n');
    if (!data) continue; // keep-alive comments and empty frames
    try {
      const event = JSON.parse(data) as StreamEvent;
      if (event && typeof event === 'object' && typeof event.type === 'string') events.push(event);
    } catch {
      // Ignore malformed frames rather than aborting the run view.
    }
  }
  return { events, rest };
}

export async function readEventStream(body: ReadableStream<Uint8Array>, onEvent: (event: StreamEvent) => void) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    for (;;) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done });
      if (done) buffer += '\n\n';
      const parsed = parseFrames(buffer);
      buffer = parsed.rest;
      parsed.events.forEach(onEvent);
      if (done) break;
    }
  } finally {
    reader.releaseLock();
  }
}
