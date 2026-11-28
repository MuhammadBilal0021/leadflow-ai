import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { App } from '../src/App';
import { runResult } from './fixtures';

function sse(events: unknown[]) {
  const encoder = new TextEncoder();
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const event of events) controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`));
      controller.close();
    },
  });
}

function json(body: unknown, status = 200) {
  return { ok: status < 400, status, json: async () => body, body: null } as unknown as Response;
}

function mockServer({ live = false, runEvents = [] as unknown[], runStatus = 200, runBody = {} as unknown } = {}) {
  const runs: unknown[] = [];
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    if (url === '/api/session') return json({ live_available: live, demo_notice: 'Fictional.' });
    if (url === '/api/runs') return json(runs);
    if (url === '/api/run') {
      if (runStatus !== 200) return json(runBody, runStatus);
      const result = runEvents.find((e) => (e as { type: string }).type === 'result') as { data: { run_id: string } } | undefined;
      if (result) runs.push(result.data);
      return { ok: true, status: 200, body: sse(runEvents) } as unknown as Response;
    }
    throw new Error('unexpected ' + url);
  });
  vi.stubGlobal('fetch', fetchMock);
  return { calls };
}

describe('App', () => {
  it('runs the sample, streams progress and shows filterable results', async () => {
    const result = runResult();
    const { calls } = mockServer({
      runEvents: [{ type: 'stage', stage: 'search' }, { type: 'stage', stage: 'score' }, { type: 'result', data: result }, { type: 'done' }],
    });
    const user = userEvent.setup();
    render(<App />);

    expect(await screen.findByText('Sample mode only')).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'Live research' })).toBeDisabled();
    await user.type(screen.getByLabelText(/your pitch/i), 'MY ACTUAL OFFER');
    await user.click(screen.getByRole('button', { name: 'Run sample' }));

    expect(await screen.findByRole('heading', { name: 'Acme HR' })).toBeInTheDocument();
    const body = JSON.parse(String(calls.find((c) => c.url === '/api/run')!.init!.body));
    expect(body).toMatchObject({ demo: true, num_leads: 6, sender_context: 'MY ACTUAL OFFER', target_industry: 'HR tech SaaS' });
    expect(calls.find((c) => c.url === '/api/run')!.init!.headers).not.toHaveProperty('Authorization');

    expect(screen.getByRole('link', { name: /export csv/i })).toHaveAttribute('href', `/api/runs/${result.run_id}/export`);
    await user.click(screen.getByRole('button', { name: /not qualified/i }));
    expect(screen.getByRole('heading', { name: 'Cobalt Consult' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Acme HR' })).toBeNull();

    await waitFor(() => expect(screen.getAllByText('Found 3 candidates.').length).toBeGreaterThan(1));
  });

  it('sends live runs with the access token and the user targeting', async () => {
    const { calls } = mockServer({ live: true, runEvents: [{ type: 'result', data: runResult({ mode: 'live' }) }, { type: 'done' }] });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole('radio', { name: 'Live research' }));
    await user.type(screen.getByLabelText(/access token/i), 'secret-token');
    await user.type(screen.getByLabelText(/^industry/i), 'Fintech');
    await user.type(screen.getByLabelText(/ideal customer profile/i), 'EU-based, 20-100 employees');
    await user.click(screen.getByRole('button', { name: 'Start research' }));

    await screen.findByRole('heading', { name: 'Acme HR' });
    const call = calls.find((c) => c.url === '/api/run')!;
    expect(call.init!.headers).toMatchObject({ Authorization: 'Bearer secret-token' });
    expect(JSON.parse(String(call.init!.body))).toMatchObject({ demo: false, target_industry: 'Fintech', num_leads: 10 });
  });

  it('shows server errors from the stream and from rejected starts', async () => {
    mockServer({ runStatus: 429, runBody: { detail: 'Run quota reached. Try again later.' } });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: 'Run sample' }));
    expect(await screen.findByText('Run quota reached. Try again later.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Try again' })).toBeEnabled();
  });

  it('reports a stream that ends without a result', async () => {
    mockServer({ runEvents: [{ type: 'stage', stage: 'search' }] });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: 'Run sample' }));
    expect(await screen.findByText(/connection ended before results arrived/i)).toBeInTheDocument();
  });
});
