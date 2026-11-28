import { useCallback, useEffect, useRef, useState } from 'react';
import type { Mode, RunInput, RunResult, RunSummary, Session } from './types';
import { ApiError, deleteRun, getRun, getSession, listRuns, startRun } from './lib/api';
import { STAGES, type Stage } from './lib/format';
import { DEFAULT_PITCH, SAMPLE, SearchForm, type LiveFields } from './components/SearchForm';
import { EmptyState } from './components/EmptyState';
import { RunProgress } from './components/RunProgress';
import { Results } from './components/Results';
import { History } from './components/History';
import { LogoIcon } from './components/icons';
import { Badge, Callout, Panel, buttonClass } from './components/ui';

const errorMessage = (error: unknown, fallback: string) =>
  error instanceof ApiError || error instanceof Error ? error.message || fallback : fallback;

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>('sample');
  const [fields, setFields] = useState<LiveFields>({ industry: '', icp: '', numLeads: 10, criteria: '' });
  const [pitch, setPitch] = useState('');
  const [token, setToken] = useState('');
  const [running, setRunning] = useState(false);
  const [runMode, setRunMode] = useState<Mode>('sample');
  const [stageIndex, setStageIndex] = useState(-1);
  const [startedAt, setStartedAt] = useState(0);
  const [result, setResult] = useState<RunResult | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const workspace = useRef<HTMLDivElement>(null);

  const refreshHistory = useCallback(async () => {
    try {
      setRuns(await listRuns());
      setHistoryError(null);
    } catch (error) {
      setHistoryError(errorMessage(error, 'Saved runs unavailable.'));
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const value = await getSession();
        if (cancelled) return;
        setSession(value);
        await refreshHistory();
      } catch (error) {
        if (!cancelled) setSessionError(errorMessage(error, 'Could not create a session. Try again later.'));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [refreshHistory]);

  /** Brings the progress/results panel into view when it is above or well below the viewport. */
  const revealWorkspace = () => {
    const element = workspace.current;
    if (!element) return;
    const top = element.getBoundingClientRect().top;
    if (top < 0 || top > window.innerHeight * 0.5) {
      const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      element.scrollIntoView?.({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
    }
  };

  const buildInput = (runAs: Mode): RunInput | string => {
    const sender_context = pitch.trim() || DEFAULT_PITCH;
    if (sender_context.length < 5) return 'Your pitch needs at least 5 characters.';
    if (runAs === 'sample') {
      return {
        target_industry: SAMPLE.industry,
        icp_description: SAMPLE.icp,
        num_leads: SAMPLE.numLeads,
        sender_context,
        qualification_criteria: [],
        demo: true,
      };
    }
    const criteria = fields.criteria.split('\n').map((line) => line.trim()).filter(Boolean);
    if (!token.trim()) return 'Enter the live access token.';
    if (fields.industry.trim().length < 2) return 'Industry needs at least 2 characters.';
    if (fields.icp.trim().length < 5) return 'Ideal customer profile needs at least 5 characters.';
    if (criteria.length > 8) return 'Use at most 8 extra requirements.';
    if (criteria.some((line) => line.length < 2 || line.length > 250)) return 'Each extra requirement needs 2 to 250 characters.';
    return {
      target_industry: fields.industry.trim(),
      icp_description: fields.icp.trim(),
      num_leads: fields.numLeads,
      sender_context,
      qualification_criteria: criteria,
      demo: false,
    };
  };

  const run = async (runAs: Mode = mode) => {
    if (running || !session) return;
    const input = buildInput(runAs);
    if (typeof input === 'string') {
      setFormError(input);
      return;
    }
    setFormError(null);
    setNotice(null);
    setRunError(null);
    setResult(null);
    setStageIndex(-1);
    setRunMode(runAs);
    setStartedAt(Date.now());
    setRunning(true);
    const abort = new AbortController();
    controller.current = abort;
    let received = false;
    let streamError: string | null = null;
    revealWorkspace();
    try {
      await startRun(input, token, abort.signal, (event) => {
        if (event.type === 'stage') {
          const index = STAGES.indexOf(event.stage as Stage);
          if (index >= 0) setStageIndex((current) => Math.max(current, index));
        } else if (event.type === 'result') {
          received = true;
          setResult(event.data);
        } else if (event.type === 'error') {
          streamError = event.message;
          setRunError(event.message);
        }
      });
      if (!received && !streamError) setRunError('The connection ended before results arrived.');
    } catch (error) {
      setRunError(
        error instanceof DOMException && error.name === 'AbortError'
          ? 'Run cancelled. No further work will be scheduled.'
          : errorMessage(error, 'The run could not start.'),
      );
    } finally {
      controller.current = null;
      setRunning(false);
      if (received) void refreshHistory();
    }
  };

  const openRun = async (id: string) => {
    try {
      setResult(await getRun(id));
      setRunError(null);
      setNotice(null);
      revealWorkspace();
    } catch (error) {
      setNotice(errorMessage(error, 'This run is no longer available.'));
      void refreshHistory();
    }
  };

  const removeRun = async (id: string) => {
    if (!window.confirm('Delete this saved run? This cannot be undone.')) return;
    try {
      await deleteRun(id);
      if (result?.run_id === id) setResult(null);
      await refreshHistory();
    } catch (error) {
      setNotice(errorMessage(error, 'Could not delete this run. Refresh and try again.'));
    }
  };

  const ready = Boolean(session) && !running;
  const liveAvailable = Boolean(session?.live_available);

  const formNotice = sessionError ? (
    <Callout tone="bad">{sessionError}</Callout>
  ) : formError ? (
    <Callout tone="warn">{formError}</Callout>
  ) : !session ? (
    <p className="text-sm text-ink-3" role="status">Starting session…</p>
  ) : mode === 'live' ? (
    <Callout>Live research uses your configured providers and counts toward the daily limit. Review all evidence and drafts.</Callout>
  ) : null;

  return (
    <div className="mx-auto max-w-7xl px-4 pb-16 sm:px-6 lg:px-8">
      <header className="flex items-center justify-between gap-4 py-5">
        <div className="flex items-center gap-2.5">
          <span className="text-brand-ink">
            <LogoIcon size={24} />
          </span>
          <div>
            <p className="text-base leading-tight font-semibold tracking-tight">
              LeadFlow <span className="text-brand-ink">AI</span>
            </p>
            <p className="hidden text-xs text-ink-3 sm:block">Source-backed company research and outreach drafts</p>
          </div>
        </div>
        {session && (
          <Badge tone={liveAvailable ? 'ok' : 'neutral'}>
            <span className={liveAvailable ? 'size-1.5 rounded-full bg-ok' : 'size-1.5 rounded-full bg-ink-3'} aria-hidden="true" />
            {liveAvailable ? 'Live research available' : 'Sample mode only'}
          </Badge>
        )}
      </header>

      <main className="grid items-start gap-6 lg:grid-cols-[380px_minmax(0,1fr)]">
        <div className="space-y-6">
          <SearchForm
            mode={mode}
            onModeChange={(value) => {
              setMode(value);
              setFormError(null);
            }}
            liveAvailable={liveAvailable}
            ready={ready}
            running={running}
            fields={fields}
            onFieldsChange={setFields}
            pitch={pitch}
            onPitchChange={setPitch}
            token={token}
            onTokenChange={setToken}
            onSubmit={() => void run()}
            onCancel={() => controller.current?.abort()}
            notice={formNotice}
          />
          <div className="hidden lg:block">
            <History runs={runs} activeId={result?.run_id ?? null} error={historyError} disabled={running} onOpen={openRun} onDelete={removeRun} />
          </div>
        </div>

        <div ref={workspace} className="min-w-0 scroll-mt-4 space-y-4">
          {notice && <Callout tone="warn">{notice}</Callout>}
          {running ? (
            <RunProgress stageIndex={stageIndex} startedAt={startedAt} sample={runMode === 'sample'} />
          ) : result ? (
            <>
              {runError && <Callout tone="bad">{runError}</Callout>}
              <Results key={result.run_id} result={result} onCopyError={() => setNotice('Copy is unavailable here. Select the draft text and copy it manually.')} />
            </>
          ) : runError ? (
            <Panel className="p-6 sm:p-8">
              <Callout tone="bad">{runError}</Callout>
              <button type="button" className={`${buttonClass.secondary} mt-4`} disabled={!ready} onClick={() => void run(runMode)}>
                Try again
              </button>
            </Panel>
          ) : (
            <EmptyState
              disabled={!ready}
              onRunSample={() => {
                setMode('sample');
                void run('sample');
              }}
            />
          )}
        </div>

        <div className="lg:hidden">
          <History runs={runs} activeId={result?.run_id ?? null} error={historyError} disabled={running} onOpen={openRun} onDelete={removeRun} />
        </div>
      </main>

      <footer className="mt-12 border-t border-line pt-6 text-xs text-ink-3">
        Drafts are never sent automatically. Sample companies are fictional.
      </footer>
    </div>
  );
}
