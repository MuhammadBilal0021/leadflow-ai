import type { RunInput, RunResult, RunSummary, Session, StreamEvent } from '../types';
import { formatApiError } from './format';
import { readEventStream } from './sse';

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}, fallback = 'Request failed. Try again.'): Promise<T> {
  const response = await fetch(path, { credentials: 'same-origin', ...init });
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => ({}));
    const detail = (body as { detail?: unknown }).detail;
    throw new ApiError(detail === undefined ? fallback : formatApiError(body), response.status);
  }
  return (await response.json()) as T;
}

export const getSession = () => request<Session>('/api/session', {}, 'Could not create a session. Try again later.');
export const listRuns = () => request<RunSummary[]>('/api/runs', {}, 'Saved runs unavailable. Refresh if your session expired.');
export const getRun = (id: string) =>
  request<RunResult>('/api/runs/' + encodeURIComponent(id), {}, 'This run is no longer available.');
export const deleteRun = (id: string) =>
  request<{ deleted: boolean }>('/api/runs/' + encodeURIComponent(id), { method: 'DELETE' }, 'Could not delete this run.');
export const exportUrl = (id: string) => '/api/runs/' + encodeURIComponent(id) + '/export';

/** Starts a run and streams its events. Resolves once the stream ends. */
export async function startRun(
  input: RunInput,
  token: string,
  signal: AbortSignal,
  onEvent: (event: StreamEvent) => void,
): Promise<void> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (!input.demo) headers.Authorization = 'Bearer ' + token;
  const response = await fetch('/api/run', {
    method: 'POST',
    headers,
    body: JSON.stringify(input),
    signal,
    credentials: 'same-origin',
  });
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => ({}));
    throw new ApiError(formatApiError(body), response.status);
  }
  if (!response.body) throw new ApiError('Streaming is unavailable in this browser.', 0);
  await readEventStream(response.body, onEvent);
}
