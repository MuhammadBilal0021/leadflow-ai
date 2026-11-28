import { STAGES, STAGE_LABEL } from '../lib/format';
import { MailIcon, PageIcon, PlayIcon, SearchIcon, ShieldCheckIcon } from './icons';
import { Panel, buttonClass } from './ui';

const STEP_ICON = { search: SearchIcon, enrich: PageIcon, score: ShieldCheckIcon, email: MailIcon } as const;

export function EmptyState({ onRunSample, disabled }: { onRunSample: () => void; disabled: boolean }) {
  return (
    <Panel className="p-6 sm:p-8">
      <p className="text-sm font-medium text-brand-ink">How it works</p>
      <h2 className="mt-1 text-xl font-semibold tracking-tight sm:text-2xl">Company research you can check</h2>
      <p className="mt-2 max-w-2xl text-sm leading-relaxed text-ink-2">
        LeadFlow finds companies that fit your profile and backs every match with an exact quote from a source you can
        open. Drafts are written only for source-supported matches, and nothing is ever sent for you.
      </p>
      <ol className="mt-6 grid gap-3 sm:grid-cols-2">
        {STAGES.map((stage, index) => {
          const StepIcon = STEP_ICON[stage];
          return (
            <li key={stage} className="flex gap-3 rounded-lg border border-line bg-raised/40 p-3.5">
              <span className="flex size-8 shrink-0 items-center justify-center rounded-md bg-brand/15 text-brand-ink">
                <StepIcon />
              </span>
              <div>
                <p className="text-sm font-medium">
                  <span className="text-ink-3">{index + 1}.</span> {STAGE_LABEL[stage].title}
                </p>
                <p className="mt-0.5 text-sm leading-snug text-ink-3">{STAGE_LABEL[stage].detail}</p>
              </div>
            </li>
          );
        })}
      </ol>
      <div className="mt-6 flex flex-wrap items-center gap-3">
        <button type="button" onClick={onRunSample} disabled={disabled} className={buttonClass.primary}>
          <PlayIcon size={15} /> Run the fictional sample
        </button>
        <span className="text-sm text-ink-3">Takes a second. No API keys or costs.</span>
      </div>
    </Panel>
  );
}
