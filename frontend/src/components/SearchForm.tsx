import { useId, type FormEvent, type ReactNode } from 'react';
import type { Mode } from '../types';
import { Badge, Callout, Panel, Spinner, buttonClass, cx } from './ui';
import { PlayIcon, SearchIcon, ChevronIcon } from './icons';

export const SAMPLE = {
  industry: 'HR tech SaaS',
  icp: 'US-based, 50-200 employees, Series A or B funded',
  numLeads: 6,
} as const;
export const DEFAULT_PITCH = 'I build AI-powered automation tools that reduce manual operations.';

export interface LiveFields {
  industry: string;
  icp: string;
  numLeads: number;
  criteria: string;
}

interface Props {
  mode: Mode;
  onModeChange: (mode: Mode) => void;
  liveAvailable: boolean;
  ready: boolean;
  running: boolean;
  fields: LiveFields;
  onFieldsChange: (fields: LiveFields) => void;
  pitch: string;
  onPitchChange: (value: string) => void;
  token: string;
  onTokenChange: (value: string) => void;
  onSubmit: () => void;
  onCancel: () => void;
  notice: ReactNode;
}

const inputClass =
  'w-full rounded-lg border border-line-strong bg-canvas/70 px-3 py-2 text-sm text-ink placeholder:text-ink-3 transition ' +
  'hover:border-ink-3/60 focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/30 ' +
  'read-only:cursor-default read-only:border-line read-only:bg-raised/50 read-only:text-ink-2';

function Field({ label, hint, htmlFor, optional, children }: {
  label: string;
  hint?: ReactNode;
  htmlFor: string;
  optional?: boolean;
  children: ReactNode;
}) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={htmlFor} className="flex items-baseline gap-1.5 text-sm font-medium text-ink">
        {label}
        {optional && <span className="text-xs font-normal text-ink-3">Optional</span>}
      </label>
      {children}
      {hint && <p className="text-xs leading-relaxed text-ink-3">{hint}</p>}
    </div>
  );
}

export function SearchForm(props: Props) {
  const { mode, fields, running, ready } = props;
  const id = useId();
  const sample = mode === 'sample';
  const set = (patch: Partial<LiveFields>) => props.onFieldsChange({ ...fields, ...patch });
  const criteriaCount = fields.criteria.split('\n').filter((line) => line.trim()).length;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!running) props.onSubmit();
  };

  return (
    <Panel className="p-5 sm:p-6" aria-labelledby={`${id}-title`}>
      <div className="mb-5 flex items-start justify-between gap-3">
        <div>
          <h2 id={`${id}-title`} className="text-base font-semibold">New search</h2>
          <p className="mt-0.5 text-sm text-ink-3">Describe who you want to reach.</p>
        </div>
        {sample && <Badge tone="brand">No API calls</Badge>}
      </div>

      <div role="radiogroup" aria-label="Research mode" className="mb-5 grid grid-cols-2 gap-1 rounded-lg border border-line bg-canvas/70 p-1">
        {(['sample', 'live'] as const).map((value) => {
          const active = mode === value;
          const disabled = running || (value === 'live' && !props.liveAvailable);
          return (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={active}
              disabled={disabled}
              onClick={() => props.onModeChange(value)}
              className={cx(
                'rounded-md px-3 py-1.5 text-sm font-medium transition',
                active ? 'bg-raised text-white shadow-sm ring-1 ring-line-strong' : 'text-ink-2 hover:text-ink',
                disabled && !active && 'cursor-not-allowed opacity-50 hover:text-ink-2',
              )}
            >
              {value === 'sample' ? 'Fictional sample' : 'Live research'}
            </button>
          );
        })}
      </div>

      {props.notice && <div className="mb-5">{props.notice}</div>}

      <form onSubmit={submit} className="space-y-4" autoComplete="off">
        {sample && (
          <Callout>
            The sample uses six fictional companies with fixed targeting. Your pitch is still used in the drafts.
          </Callout>
        )}

        {!sample && (
          <Field label="Access token" htmlFor={`${id}-token`} hint="Kept in this tab only. Never saved with a run.">
            <input
              id={`${id}-token`}
              type="password"
              required
              maxLength={256}
              autoComplete="off"
              value={props.token}
              onChange={(e) => props.onTokenChange(e.target.value)}
              className={inputClass}
            />
          </Field>
        )}

        <Field label="Industry" htmlFor={`${id}-industry`}>
          <input
            id={`${id}-industry`}
            type="text"
            required
            minLength={2}
            maxLength={200}
            readOnly={sample}
            placeholder="e.g. HR tech SaaS"
            value={sample ? SAMPLE.industry : fields.industry}
            onChange={(e) => set({ industry: e.target.value })}
            className={inputClass}
          />
        </Field>

        <Field
          label="Ideal customer profile"
          htmlFor={`${id}-icp`}
          hint="Separate requirements with commas or new lines. Each one needs its own quoted evidence."
        >
          <textarea
            id={`${id}-icp`}
            required
            minLength={5}
            maxLength={1500}
            rows={3}
            readOnly={sample}
            placeholder="e.g. US-based, 50-200 employees, Series A or B funded"
            value={sample ? SAMPLE.icp : fields.icp}
            onChange={(e) => set({ icp: e.target.value })}
            className={cx(inputClass, 'resize-y')}
          />
        </Field>

        <Field label="Your pitch" htmlFor={`${id}-pitch`} optional hint="Used to personalise drafts for matching companies.">
          <textarea
            id={`${id}-pitch`}
            maxLength={1500}
            rows={2}
            placeholder={DEFAULT_PITCH}
            value={props.pitch}
            onChange={(e) => props.onPitchChange(e.target.value)}
            className={cx(inputClass, 'resize-y')}
          />
        </Field>

        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <label htmlFor={`${id}-count`} className="text-sm font-medium">Companies to find</label>
            <output htmlFor={`${id}-count`} className="rounded-md bg-raised px-2 py-0.5 font-mono text-sm text-brand-ink">
              {sample ? SAMPLE.numLeads : fields.numLeads}
            </output>
          </div>
          <input
            id={`${id}-count`}
            type="range"
            min={1}
            max={20}
            disabled={sample}
            value={sample ? SAMPLE.numLeads : fields.numLeads}
            onChange={(e) => set({ numLeads: Number(e.target.value) })}
            className="w-full accent-brand disabled:opacity-60"
          />
          <p className="text-xs text-ink-3">Up to 20. Discovery can return fewer; more companies take longer.</p>
        </div>

        {!sample && (
          <details className="group rounded-lg border border-line" open={criteriaCount > 0}>
            <summary className="flex items-center justify-between px-3 py-2.5 text-sm font-medium text-ink-2 hover:text-ink">
              <span>
                Extra requirements {criteriaCount > 0 && <span className="text-ink-3">({criteriaCount})</span>}
              </span>
              <ChevronIcon className="transition group-open:rotate-180" />
            </summary>
            <div className="border-t border-line p-3">
              <Field label="Must-match requirements" htmlFor={`${id}-criteria`} hint="One per line, up to 8. Missing evidence sends a company to review.">
                <textarea
                  id={`${id}-criteria`}
                  rows={3}
                  maxLength={2000}
                  placeholder={'e.g. Uses Greenhouse or Lever\nHiring in the last 90 days'}
                  value={fields.criteria}
                  onChange={(e) => set({ criteria: e.target.value })}
                  className={cx(inputClass, 'resize-y')}
                />
              </Field>
            </div>
          </details>
        )}

        <div className="flex gap-2 pt-1">
          {running ? (
            <>
              <button type="button" disabled className={cx(buttonClass.primary, 'flex-1')}>
                <Spinner /> Running…
              </button>
              <button type="button" onClick={props.onCancel} className={buttonClass.secondary}>
                Cancel
              </button>
            </>
          ) : (
            <button type="submit" disabled={!ready} className={cx(buttonClass.primary, 'flex-1')}>
              {sample ? <PlayIcon size={15} /> : <SearchIcon size={15} />}
              {sample ? 'Run sample' : 'Start research'}
            </button>
          )}
        </div>
      </form>
    </Panel>
  );
}
