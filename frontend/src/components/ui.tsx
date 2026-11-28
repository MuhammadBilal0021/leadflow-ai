import type { ReactNode } from 'react';
import { safeUrl, hostname } from '../lib/safeUrl';
import { ExternalIcon, AlertIcon, InfoIcon } from './icons';

export const cx = (...parts: Array<string | false | null | undefined>) => parts.filter(Boolean).join(' ');

type Tone = 'neutral' | 'brand' | 'ok' | 'warn' | 'bad' | 'info';
const TONE: Record<Tone, string> = {
  neutral: 'border-line-strong bg-raised text-ink-2',
  brand: 'border-brand/40 bg-brand/15 text-brand-ink',
  ok: 'border-ok/30 bg-ok/10 text-ok',
  warn: 'border-warn/30 bg-warn/10 text-warn',
  bad: 'border-bad/30 bg-bad/10 text-bad',
  info: 'border-info/30 bg-info/10 text-info',
};

export function Badge({ tone = 'neutral', children, className }: { tone?: Tone; children: ReactNode; className?: string }) {
  return (
    <span
      className={cx(
        'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap',
        TONE[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

export const buttonClass = {
  primary:
    'inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm shadow-brand/30 transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50',
  secondary:
    'inline-flex items-center justify-center gap-2 rounded-lg border border-line-strong bg-raised px-3.5 py-2 text-sm font-medium text-ink transition hover:border-brand/60 hover:text-white disabled:cursor-not-allowed disabled:opacity-50',
  ghost:
    'inline-flex items-center justify-center gap-1.5 rounded-md px-2 py-1.5 text-sm font-medium text-ink-2 transition hover:bg-raised hover:text-ink disabled:cursor-not-allowed disabled:opacity-50',
};

export function Spinner({ className }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cx('inline-block size-4 rounded-full border-2 border-current border-r-transparent motion-safe:animate-spin', className)}
    />
  );
}

/** External link that only renders an <a> for safe http(s) URLs; anything else becomes plain text. */
export function SafeLink({ href, children, className }: { href: unknown; children?: ReactNode; className?: string }) {
  const safe = safeUrl(href);
  const label = children ?? (hostname(href) || 'Source');
  if (!safe) return <span className={cx('text-ink-3', className)}>{label}</span>;
  return (
    <a
      href={safe}
      target="_blank"
      rel="noopener noreferrer"
      className={cx('inline-flex items-center gap-1 text-info underline-offset-2 hover:underline', className)}
    >
      {label}
      <ExternalIcon size={12} />
    </a>
  );
}

export function Callout({ tone = 'info', children }: { tone?: 'info' | 'warn' | 'bad'; children: ReactNode }) {
  const styles = {
    info: 'border-line bg-raised/60 text-ink-2',
    warn: 'border-warn/30 bg-warn/10 text-amber-100',
    bad: 'border-bad/30 bg-bad/10 text-red-100',
  }[tone];
  return (
    <div className={cx('flex gap-2.5 rounded-lg border px-3.5 py-3 text-sm', styles)} role={tone === 'info' ? undefined : 'alert'}>
      <span className={cx('mt-0.5 shrink-0', tone === 'info' ? 'text-ink-3' : tone === 'warn' ? 'text-warn' : 'text-bad')}>
        {tone === 'info' ? <InfoIcon /> : <AlertIcon />}
      </span>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

export function Panel({ children, className, as: As = 'section', ...rest }: {
  children: ReactNode;
  className?: string;
  as?: 'section' | 'div' | 'aside';
} & React.HTMLAttributes<HTMLElement>) {
  return (
    <As className={cx('rounded-xl border border-line bg-panel', className)} {...rest}>
      {children}
    </As>
  );
}
