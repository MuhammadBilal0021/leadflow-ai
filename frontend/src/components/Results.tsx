import { useMemo, useState } from 'react';
import type { QualificationStatus, RunResult } from '../types';
import {
  QUALIFICATION,
  QUALIFICATION_ORDER,
  STAGES,
  STAGE_LABEL,
  formatCount,
  formatDateTime,
  formatSeconds,
  formatUsd,
  runStatusLabel,
  validScore,
} from '../lib/format';
import { exportUrl } from '../lib/api';
import { LeadCard } from './LeadCard';
import { ChevronIcon, ClockIcon, DownloadIcon } from './icons';
import { Badge, Callout, Panel, buttonClass, cx } from './ui';

type Filter = 'all' | QualificationStatus;
const STATUS_TONE = { complete: 'ok', partial: 'warn', failed: 'bad' } as const;
const FILTER_DOT: Record<QualificationStatus, string> = { qualified: 'bg-ok', needs_review: 'bg-warn', not_qualified: 'bg-bad' };

function RunDetails({ result }: { result: RunResult }) {
  const m = result.metrics ?? {};
  const rows: Array<[string, string]> = [
    ['Duration', formatSeconds(m.elapsed_seconds)],
    ['Estimated cost', m.estimated_cost_usd == null ? 'Unavailable (set provider rates)' : formatUsd(m.estimated_cost_usd)],
    ['Cost per match', m.estimated_cost_per_qualified_lead_usd == null ? '–' : formatUsd(m.estimated_cost_per_qualified_lead_usd)],
    ['Model calls', formatCount(m.llm_requests)],
    ['Search calls', formatCount(m.search_requests)],
    ['Tavily credits', formatCount(m.search_credits)],
    ['Pages read via Tavily', formatCount(m.page_reads)],
    ['Tokens in / out', `${formatCount(m.input_tokens)} / ${formatCount(m.output_tokens)}`],
  ];
  const stages = STAGES.filter((stage) => m.stage_seconds?.[stage] !== undefined);
  return (
    <details className="group rounded-xl border border-line bg-panel">
      <summary className="flex items-center justify-between px-4 py-3 text-sm font-medium text-ink-2 hover:text-ink sm:px-5">
        Run details and usage
        <ChevronIcon className="transition group-open:rotate-180" />
      </summary>
      <div className="border-t border-line px-4 py-4 sm:px-5">
        <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
          {rows.map(([label, value]) => (
            <div key={label}>
              <dt className="text-xs text-ink-3">{label}</dt>
              <dd className="font-mono text-sm">{value}</dd>
            </div>
          ))}
        </dl>
        {stages.length > 0 && (
          <p className="mt-4 text-xs text-ink-3">
            Stage time:{' '}
            {stages.map((stage) => `${STAGE_LABEL[stage].title} ${formatSeconds(m.stage_seconds?.[stage])}`).join(' · ')}
          </p>
        )}
        {m.cost_note && <p className="mt-2 text-xs text-ink-3">{m.cost_note}</p>}
      </div>
    </details>
  );
}

export function Results({ result, onCopyError }: { result: RunResult; onCopyError: () => void }) {
  const [filter, setFilter] = useState<Filter>('all');
  const leads = useMemo(() => {
    const list = Array.isArray(result.leads) ? result.leads : [];
    const rank = (status: string) => {
      const index = QUALIFICATION_ORDER.indexOf(status as QualificationStatus);
      return index < 0 ? 1 : index;
    };
    return [...list].sort(
      (a, b) => rank(a.qualification_status) - rank(b.qualification_status) || (validScore(b) ?? -1) - (validScore(a) ?? -1),
    );
  }, [result.leads]);
  const counts = useMemo(() => {
    const base: Record<QualificationStatus, number> = { qualified: 0, needs_review: 0, not_qualified: 0 };
    for (const lead of leads) if (lead.qualification_status in base) base[lead.qualification_status] += 1;
    return base;
  }, [leads]);
  const visible = filter === 'all' ? leads : leads.filter((lead) => lead.qualification_status === filter);
  const sample = result.mode === 'sample';
  const statusTone = STATUS_TONE[result.status as keyof typeof STATUS_TONE] ?? 'neutral';

  return (
    <div className="space-y-4">
      <Panel className="p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-lg font-semibold">Results</h2>
              <Badge tone={sample ? 'brand' : 'info'}>{sample ? 'Fictional sample' : 'Live research'}</Badge>
              <Badge tone={statusTone}>{runStatusLabel(result.status)}</Badge>
            </div>
            <p className="mt-1 flex items-center gap-1.5 text-xs text-ink-3">
              <ClockIcon size={12} /> {formatDateTime(result.created_at)}
              {result.metrics?.elapsed_seconds !== undefined && <> · took {formatSeconds(result.metrics.elapsed_seconds)}</>}
            </p>
          </div>
          {result.run_id && (
            <a href={exportUrl(result.run_id)} download="leadflow.csv" className={buttonClass.secondary}>
              <DownloadIcon size={14} /> Export CSV
            </a>
          )}
        </div>
        {result.summary && <p className="mt-3 text-sm leading-relaxed break-words text-ink-2">{result.summary}</p>}

        <div className="mt-5 flex flex-wrap gap-2" role="group" aria-label="Filter companies">
          {(['all', ...QUALIFICATION_ORDER] as Filter[]).map((value) => {
            const active = filter === value;
            const count = value === 'all' ? leads.length : counts[value];
            return (
              <button
                key={value}
                type="button"
                aria-pressed={active}
                onClick={() => setFilter(value)}
                className={cx(
                  'inline-flex shrink-0 items-center gap-2 rounded-lg border px-3 py-1.5 text-sm transition',
                  active ? 'border-brand/60 bg-brand/15 text-white' : 'border-line bg-raised/40 text-ink-2 hover:text-ink',
                )}
              >
                {value !== 'all' && <span className={cx('size-2 rounded-full', FILTER_DOT[value])} aria-hidden="true" />}
                {value === 'all' ? 'All' : QUALIFICATION[value].short}
                <span className="font-mono text-xs text-ink-3">{count}</span>
              </button>
            );
          })}
        </div>
      </Panel>

      {(result.warnings ?? []).map((warning, index) => (
        <Callout key={index} tone={sample ? 'info' : 'warn'}>
          {warning}
        </Callout>
      ))}

      {filter !== 'all' && <p className="px-1 text-sm text-ink-3">{QUALIFICATION[filter].description}</p>}

      {visible.length ? (
        <ul className="space-y-3">
          {visible.map((lead, index) => (
            <li key={lead.id ?? `${lead.company_name}-${index}`}>
              <LeadCard lead={lead} onCopyError={onCopyError} />
            </li>
          ))}
        </ul>
      ) : (
        <Panel className="p-6 text-center text-sm text-ink-3">
          {leads.length ? 'No companies in this group.' : 'No candidates were returned. Check the status and warnings above.'}
        </Panel>
      )}

      <Callout>
        “Source-supported” means an exact quote was found in the retrieved text. It does not independently verify the claim,
        the company’s identity or how current it is. Review evidence before reaching out.
      </Callout>

      <RunDetails result={result} />
    </div>
  );
}
