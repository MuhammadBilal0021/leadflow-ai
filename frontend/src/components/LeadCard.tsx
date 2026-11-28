import { useId, useState } from 'react';
import type { Criterion, FactField, Lead, SignalType, Verdict } from '../types';
import {
  QUALIFICATION,
  VERDICT_LABEL,
  emailStatusLabel,
  formatDate,
  requirementShort,
  scoreTone,
  scoringStatusLabel,
  sourceKindLabel,
  splitDraft,
  validScore,
  type ScoreTone,
} from '../lib/format';
import { hostname } from '../lib/safeUrl';
import { CheckIcon, ChevronIcon, CopyIcon, MailIcon, QuestionIcon, XIcon } from './icons';
import { Badge, Callout, SafeLink, buttonClass, cx } from './ui';

const SIGNAL_LABEL: Record<SignalType, string> = {
  recent_funding: 'Raised recently',
  hiring_ai: 'Hiring AI/ML',
  ai_product: 'Builds with AI',
};

const SCORE_STYLE: Record<ScoreTone, string> = {
  excellent: 'border-ok/40 bg-ok/10 text-ok',
  good: 'border-info/40 bg-info/10 text-info',
  partial: 'border-warn/40 bg-warn/10 text-warn',
  poor: 'border-bad/40 bg-bad/10 text-bad',
};
const STATUS_TONE = { qualified: 'ok', needs_review: 'warn', not_qualified: 'bad' } as const;
const STATUS_RAIL = { qualified: 'before:bg-ok', needs_review: 'before:bg-warn', not_qualified: 'before:bg-bad' } as const;

const VERDICT_STYLE: Record<Verdict, { chip: string; Icon: typeof CheckIcon }> = {
  match: { chip: 'border-ok/30 bg-ok/10 text-ok', Icon: CheckIcon },
  mismatch: { chip: 'border-bad/30 bg-bad/10 text-bad', Icon: XIcon },
  unknown: { chip: 'border-line-strong bg-raised text-ink-2', Icon: QuestionIcon },
};

const FACT_FIELDS: Array<[FactField, string]> = [
  ['industry', 'Industry'],
  ['location', 'Location'],
  ['employees', 'Employees'],
  ['funding', 'Funding'],
];

function verdictOf(criterion: Criterion): Verdict {
  return criterion.verdict === 'match' || criterion.verdict === 'mismatch' ? criterion.verdict : 'unknown';
}

function VerdictChip({ criterion }: { criterion: Criterion }) {
  const verdict = verdictOf(criterion);
  const { chip, Icon } = VERDICT_STYLE[verdict];
  return (
    <li
      className={cx('inline-flex max-w-full items-center gap-1 rounded-md border px-2 py-0.5 text-xs', chip)}
      title={`${VERDICT_LABEL[verdict]}: ${criterion.requirement}`}
    >
      <Icon size={12} className="shrink-0" />
      <span className="sr-only">{VERDICT_LABEL[verdict]}: </span>
      <span className="truncate">{requirementShort(criterion.requirement)}</span>
    </li>
  );
}

function Evidence({ lead }: { lead: Lead }) {
  const criteria = lead.criteria ?? [];
  const sources = lead.sources ?? [];
  return (
    <div className="space-y-5 border-t border-line bg-canvas/40 px-4 py-5 sm:px-5">
      {criteria.length > 0 && (
        <section>
          <h4 className="text-xs font-semibold tracking-wide text-ink-3 uppercase">Requirements</h4>
          <ul className="mt-2 space-y-3">
            {criteria.map((criterion, index) => {
              const verdict = verdictOf(criterion);
              const { chip, Icon } = VERDICT_STYLE[verdict];
              return (
                <li key={criterion.id ?? index} className="rounded-lg border border-line bg-panel p-3">
                  <div className="flex flex-wrap items-start gap-2">
                    <span className={cx('inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-xs font-medium', chip)}>
                      <Icon size={12} /> {VERDICT_LABEL[verdict]}
                    </span>
                    <p className="min-w-0 flex-1 text-sm break-words text-ink">{criterion.requirement}</p>
                  </div>
                  {(criterion.citations ?? []).map((citation, i) => (
                    <figure key={i} className="mt-2.5">
                      <blockquote className="border-l-2 border-brand/60 pl-3 text-sm leading-relaxed break-words text-ink-2">
                        “{citation.quote}”
                      </blockquote>
                      <figcaption className="mt-1 pl-3 text-xs text-ink-3">
                        <SafeLink href={citation.url}>{sourceKindLabel(citation.kind)}</SafeLink>
                        {formatDate(citation.retrieved_at) && <> · retrieved {formatDate(citation.retrieved_at)}</>}
                      </figcaption>
                    </figure>
                  ))}
                  {criterion.checked_by === 'rule' && criterion.rule_note && (
                    <p className="mt-2 text-xs text-ink-2">
                      <span className="font-medium text-ink">Checked by rule:</span> {criterion.rule_note}
                    </p>
                  )}
                  {verdict === 'unknown' && !(criterion.citations ?? []).length && !criterion.rule_note && (
                    <p className="mt-2 text-xs text-ink-3">No quote in the retrieved sources supports or contradicts this.</p>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {(lead.signals ?? []).length > 0 && (
        <section>
          <h4 className="text-xs font-semibold tracking-wide text-ink-3 uppercase">Timing signals</h4>
          <ul className="mt-2 space-y-3">
            {(lead.signals ?? []).map((signal, index) => (
              <li key={index} className="rounded-lg border border-line bg-panel p-3">
                <p className="text-sm font-medium text-info">{SIGNAL_LABEL[signal.type] ?? signal.type}</p>
                <blockquote className="mt-1.5 border-l-2 border-info/60 pl-3 text-sm leading-relaxed break-words text-ink-2">
                  “{signal.quote}”
                </blockquote>
                <p className="mt-1 pl-3 text-xs text-ink-3">
                  <SafeLink href={signal.url}>{hostname(signal.url) || 'Source'}</SafeLink>
                  {formatDate(signal.published ?? undefined) && <> · published {formatDate(signal.published ?? undefined)}</>}
                </p>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-ink-3">Found by matching the quote text. Check the source and date before mentioning it.</p>
        </section>
      )}

      {sources.length > 0 && (
        <section>
          <h4 className="text-xs font-semibold tracking-wide text-ink-3 uppercase">Retrieved sources ({sources.length})</h4>
          <ul className="mt-2 space-y-2">
            {sources.map((source, index) => (
              <li key={source.id ?? index}>
                <details className="group rounded-lg border border-line bg-panel">
                  <summary className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                    <span className="min-w-0 truncate">
                      <span className="text-ink">{sourceKindLabel(source.kind)}</span>
                      <span className="text-ink-3"> · {hostname(source.url) || 'unknown site'}</span>
                    </span>
                    <ChevronIcon className="shrink-0 text-ink-3 transition group-open:rotate-180" />
                  </summary>
                  <div className="border-t border-line px-3 py-3">
                    <p className="mb-2 text-xs text-ink-3">
                      <SafeLink href={source.url}>Open source</SafeLink>
                      {formatDate(source.retrieved_at) && <> · retrieved {formatDate(source.retrieved_at)}</>}
                    </p>
                    <p className="max-h-60 overflow-y-auto text-sm leading-relaxed break-words whitespace-pre-wrap text-ink-2">
                      {source.text}
                    </p>
                  </div>
                </details>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function Draft({ draft, onCopyError }: { draft: string; onCopyError?: () => void }) {
  const [copied, setCopied] = useState(false);
  const { subject, body } = splitDraft(draft);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(draft);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      onCopyError?.();
    }
  };
  return (
    <div className="border-t border-line bg-canvas/40 px-4 py-4 sm:px-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-ink-3">Review before sending. Drafts are never sent automatically.</p>
        <button type="button" onClick={copy} className={buttonClass.secondary}>
          {copied ? <CheckIcon size={14} /> : <CopyIcon size={14} />}
          {copied ? 'Copied' : 'Copy draft'}
        </button>
      </div>
      <div className="mt-3 rounded-lg border border-line bg-panel p-4">
        {subject && (
          <p className="text-sm break-words">
            <span className="text-ink-3">Subject: </span>
            <span className="font-medium">{subject}</span>
          </p>
        )}
        <p className={cx('text-sm leading-relaxed break-words whitespace-pre-wrap text-ink-2', subject && 'mt-3')}>{body}</p>
      </div>
    </div>
  );
}

export function LeadCard({ lead, onCopyError }: { lead: Lead; onCopyError?: () => void }) {
  const id = useId();
  const [open, setOpen] = useState<'evidence' | 'draft' | null>(null);
  const status = QUALIFICATION[lead.qualification_status] ? lead.qualification_status : 'needs_review';
  const score = validScore(lead);
  const tone = scoreTone({ score: lead.score, qualification_status: status });
  const criteria = lead.criteria ?? [];
  const matched = criteria.filter((c) => verdictOf(c) === 'match').length;
  const facts = lead.facts ?? {};
  const scoringFailed = lead.scoring_status === 'failed' || lead.scoring_status === 'time_limit';
  const toggle = (panel: 'evidence' | 'draft') => setOpen((current) => (current === panel ? null : panel));

  return (
    <article
      className={cx(
        'relative overflow-hidden rounded-xl border border-line bg-panel transition-colors hover:border-line-strong',
        "before:absolute before:inset-y-0 before:left-0 before:w-1 before:content-['']",
        STATUS_RAIL[status],
      )}
      aria-labelledby={`${id}-name`}
    >
      <div className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 p-4 pl-5 sm:p-5 sm:pl-6">
        <div
          className={cx('flex size-12 shrink-0 items-center justify-center self-start rounded-full border-2 font-mono text-base font-semibold sm:row-span-2', SCORE_STYLE[tone])}
          aria-label={score === null ? 'Score unavailable' : `Score ${score} out of 100`}
          role="img"
        >
          {score ?? '?'}
        </div>
        <div className="min-w-0 self-center sm:self-start sm:pt-1">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <h3 id={`${id}-name`} className="text-base font-semibold break-words">
              {lead.company_name || 'Unknown company'}
            </h3>
            <Badge tone={STATUS_TONE[status]}>{QUALIFICATION[status].label}</Badge>
            {(lead.signals ?? []).map((signal, index) => (
              <Badge key={index} tone="info">{SIGNAL_LABEL[signal.type] ?? signal.type}</Badge>
            ))}
          </div>
          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-sm">
            {lead.website && <SafeLink href={lead.website}>{hostname(lead.website) || 'Website'}</SafeLink>}
            {lead.profile_url && (
              <span className="inline-flex flex-wrap items-center gap-1">
                <SafeLink href={lead.profile_url}>{hostname(lead.profile_url) ? `${hostname(lead.profile_url)} profile` : 'Profile'}</SafeLink>
                <span className="text-xs text-ink-3">(website not resolved)</span>
              </span>
            )}
          </div>
        </div>
        <div className="col-span-2 min-w-0 sm:col-span-1 sm:col-start-2">
          {scoringFailed ? (
            <div className="mt-3">
              <Callout tone="warn">{scoringStatusLabel(lead.scoring_status)}. Review this company manually.</Callout>
            </div>
          ) : (
            <>
              {criteria.length > 0 && (
                <div className="mt-3">
                  <p className="text-xs text-ink-3">
                    {matched} of {criteria.length} requirements matched
                  </p>
                  <ul className="mt-1.5 flex flex-wrap gap-1.5" aria-label="Requirement results">
                    {criteria.map((criterion, index) => (
                      <VerdictChip key={criterion.id ?? index} criterion={criterion} />
                    ))}
                  </ul>
                </div>
              )}
              {lead.score_reason && <p className="mt-3 text-sm leading-relaxed break-words text-ink-2">{lead.score_reason}</p>}
            </>
          )}

          <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-4">
            {FACT_FIELDS.map(([field, label]) => {
              const fact = facts[field];
              const known = fact?.status === 'source_supported' && fact.value;
              return (
                <div key={field} className="min-w-0">
                  <dt className="text-xs text-ink-3">{label}</dt>
                  <dd className={cx('truncate text-sm', known ? 'text-ink' : 'text-ink-3 italic')} title={known ? String(fact.value) : undefined}>
                    {known ? fact.value : 'Unknown'}
                  </dd>
                </div>
              );
            })}
          </dl>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => toggle('evidence')}
              aria-expanded={open === 'evidence'}
              aria-controls={`${id}-evidence`}
              className={buttonClass.secondary}
            >
              Evidence
              <ChevronIcon size={14} className={cx('transition', open === 'evidence' && 'rotate-180')} />
            </button>
            {lead.email_draft ? (
              <button
                type="button"
                onClick={() => toggle('draft')}
                aria-expanded={open === 'draft'}
                aria-controls={`${id}-draft`}
                className={buttonClass.secondary}
              >
                <MailIcon size={14} /> Draft email
                <ChevronIcon size={14} className={cx('transition', open === 'draft' && 'rotate-180')} />
              </button>
            ) : (
              <span className="text-xs text-ink-3">{emailStatusLabel(lead.email_status)}</span>
            )}
          </div>
        </div>
      </div>
      {open === 'evidence' && (
        <div id={`${id}-evidence`}>
          <Evidence lead={lead} />
        </div>
      )}
      {open === 'draft' && lead.email_draft && (
        <div id={`${id}-draft`}>
          <Draft draft={lead.email_draft} onCopyError={onCopyError} />
        </div>
      )}
    </article>
  );
}
