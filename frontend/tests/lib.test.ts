import { describe, expect, it } from 'vitest';
import { safeUrl, hostname } from '../src/lib/safeUrl';
import { formatApiError, relativeTime, requirementShort, scoreTone, splitDraft, validScore } from '../src/lib/format';
import { parseFrames, readEventStream } from '../src/lib/sse';
import type { StreamEvent } from '../src/types';

describe('safeUrl', () => {
  it('rejects executable schemes, credentials, ports and attribute injection', () => {
    for (const url of ['javascript:alert(1)', 'data:text/html,x', 'https://u:p@example.com', 'https://example.com/" onmouseover="alert(1)',
      'https://example.com/\n', 'https://example.com:8443', 'JaVaScRiPt:alert(1)', 42, null]) {
      expect(safeUrl(url)).toBeNull();
    }
    expect(safeUrl('https://example.com/about')).toBe('https://example.com/about');
    expect(hostname('https://www.example.com/x')).toBe('example.com');
    expect(hostname('javascript:alert(1)')).toBe('');
  });
});

describe('format helpers', () => {
  it('rates scores conservatively', () => {
    expect(scoreTone({ qualification_status: 'qualified', score: 90 })).toBe('excellent');
    expect(scoreTone({ qualification_status: 'qualified', score: 65 })).toBe('good');
    expect(scoreTone({ qualification_status: 'needs_review', score: 85 })).toBe('partial');
    expect(scoreTone({ qualification_status: 'qualified', score: 999 })).toBe('partial');
    expect(scoreTone({ qualification_status: 'not_qualified', score: 20 })).toBe('poor');
    expect(validScore({ score: 50.5 })).toBeNull();
    expect(validScore({ score: null })).toBeNull();
  });

  it('formats API validation errors', () => {
    expect(formatApiError({ detail: 'Rate limit' })).toBe('Rate limit');
    expect(formatApiError({ detail: [{ loc: ['body', 'qualification_criteria'], msg: 'List should have at most 8 items' }] }))
      .toBe('qualification_criteria: List should have at most 8 items');
    expect(formatApiError(null)).toBe('Invalid input. Check the field limits.');
  });

  it('splits drafts and shortens requirement labels', () => {
    expect(splitDraft('Subject: Hi there\n\nBody text')).toEqual({ subject: 'Hi there', body: 'Body text' });
    expect(splitDraft('No subject line')).toEqual({ subject: '', body: 'No subject line' });
    expect(requirementShort('ICP requirement: US-based')).toBe('US-based');
  });

  it('describes recent times relatively', () => {
    const now = Date.parse('2026-11-28T12:00:00Z');
    expect(relativeTime('2026-11-28T11:59:50Z', now)).toBe('just now');
    expect(relativeTime('2026-11-28T11:30:00Z', now)).toBe('30 min ago');
    expect(relativeTime('not a date', now)).toBe('');
  });
});

describe('SSE parsing', () => {
  it('ignores keep-alives and malformed frames, keeps the incomplete remainder', () => {
    const { events, rest } = parseFrames(': keepalive\n\ndata: {"type":"stage","stage":"search"}\r\n\r\ndata: {bad json\n\ndata: {"type":"do');
    expect(events).toEqual([{ type: 'stage', stage: 'search' }]);
    expect(rest).toBe('data: {"type":"do');
  });

  it('reassembles events split across chunks', async () => {
    const encoder = new TextEncoder();
    const chunks = ['data: {"type":"st', 'age","stage":"enrich"}\n', '\ndata: {"type":"done"}'];
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        chunks.forEach((chunk) => controller.enqueue(encoder.encode(chunk)));
        controller.close();
      },
    });
    const seen: StreamEvent[] = [];
    await readEventStream(body, (event) => seen.push(event));
    expect(seen).toEqual([{ type: 'stage', stage: 'enrich' }, { type: 'done' }]);
  });
});
