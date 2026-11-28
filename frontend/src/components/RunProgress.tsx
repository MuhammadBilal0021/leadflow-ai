import { useEffect, useState } from 'react';
import { STAGES, STAGE_LABEL } from '../lib/format';
import { CheckIcon } from './icons';
import { Panel, Spinner, cx } from './ui';

export function RunProgress({ stageIndex, startedAt, sample }: { stageIndex: number; startedAt: number; sample: boolean }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(timer);
  }, []);
  const current = STAGES[Math.max(stageIndex, 0)] ?? 'search';
  const elapsed = Math.max(0, Math.floor((now - startedAt) / 1000));

  return (
    <Panel className="p-6 sm:p-8" aria-busy="true">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Spinner className="text-brand-ink" />
          <p role="status" aria-live="polite" className="font-medium">
            {stageIndex < 0 ? 'Starting run…' : `${STAGE_LABEL[current].active}…`}
          </p>
        </div>
        <span className="font-mono text-sm text-ink-3">{elapsed}s</span>
      </div>
      <ol className="mt-6 grid grid-cols-4 gap-2" aria-label="Run progress">
        {STAGES.map((stage, index) => {
          const done = index < stageIndex;
          const active = index === stageIndex;
          return (
            <li key={stage} className="min-w-0">
              <div
                className={cx(
                  'h-1.5 rounded-full transition-colors',
                  done ? 'bg-ok' : active ? 'bg-brand motion-safe:animate-pulse' : 'bg-line',
                )}
              />
              <p className={cx('mt-2 flex items-center gap-1 truncate text-xs font-medium', done ? 'text-ok' : active ? 'text-ink' : 'text-ink-3')}>
                {done && <CheckIcon size={12} />}
                {STAGE_LABEL[stage].title}
              </p>
            </li>
          );
        })}
      </ol>
      <p className="mt-6 text-sm text-ink-3">
        {sample
          ? 'Running the fictional walkthrough. No providers are called.'
          : 'Live runs usually take one to four minutes. Cancelling stops new work; requests already in flight may finish.'}
      </p>
    </Panel>
  );
}
