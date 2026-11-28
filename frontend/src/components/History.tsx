import type { RunSummary } from '../types';
import { relativeTime, runStatusLabel } from '../lib/format';
import { TrashIcon } from './icons';
import { Badge, Panel, cx } from './ui';

const STATUS_TONE = { complete: 'ok', partial: 'warn', failed: 'bad' } as const;

interface Props {
  runs: RunSummary[];
  activeId: string | null;
  error: string | null;
  disabled: boolean;
  onOpen: (id: string) => void;
  onDelete: (id: string) => void;
}

export function History({ runs, activeId, error, disabled, onOpen, onDelete }: Props) {
  return (
    <Panel className="p-5 sm:p-6" aria-labelledby="history-title">
      <h2 id="history-title" className="text-base font-semibold">Saved runs</h2>
      <p className="mt-0.5 text-xs text-ink-3">Private to this browser for 7 days. Clearing cookies removes access.</p>
      {error && <p className="mt-3 text-sm text-bad">{error}</p>}
      {!error && runs.length === 0 && <p className="mt-4 text-sm text-ink-3">Finished runs will appear here.</p>}
      {runs.length > 0 && (
        <ul className="mt-3 space-y-1.5">
          {runs.map((run) => {
            const active = run.run_id === activeId;
            return (
              <li key={run.run_id} className="group flex items-stretch gap-1">
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onOpen(run.run_id)}
                  aria-current={active ? 'true' : undefined}
                  className={cx(
                    'min-w-0 flex-1 rounded-lg border px-3 py-2 text-left transition disabled:cursor-not-allowed disabled:opacity-60',
                    active ? 'border-brand/50 bg-brand/10' : 'border-transparent hover:border-line hover:bg-raised/50',
                  )}
                >
                  <span className="flex flex-wrap items-center gap-1.5">
                    <Badge tone={run.mode === 'sample' ? 'brand' : 'info'}>{run.mode === 'sample' ? 'Sample' : 'Live'}</Badge>
                    <Badge tone={STATUS_TONE[run.status as keyof typeof STATUS_TONE] ?? 'neutral'}>{runStatusLabel(run.status)}</Badge>
                    <span className="text-xs text-ink-3">{relativeTime(run.created_at)}</span>
                  </span>
                  <span className="mt-1 line-clamp-2 text-sm text-ink-2">{run.summary || 'No summary'}</span>
                </button>
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onDelete(run.run_id)}
                  aria-label="Delete saved run"
                  title="Delete"
                  className="shrink-0 rounded-lg px-2 text-ink-3 transition hover:bg-bad/10 hover:text-bad disabled:opacity-50"
                >
                  <TrashIcon size={15} />
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}
