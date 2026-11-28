import type { Lead, QualificationStatus, Verdict } from '../types';

export const STAGES = ['search', 'enrich', 'score', 'email'] as const;
export type Stage = (typeof STAGES)[number];

export const STAGE_LABEL: Record<Stage, { title: string; active: string; detail: string }> = {
  search: { title: 'Search', active: 'Finding candidate companies', detail: 'Search the web for companies that fit your industry and ICP.' },
  enrich: { title: 'Enrich', active: 'Reading company pages', detail: 'Fetch public company pages and keep every snippet with its source.' },
  score: { title: 'Check evidence', active: 'Checking requirements against sources', detail: 'Each requirement needs an exact quote from a retrieved source.' },
  email: { title: 'Draft', active: 'Drafting outreach for matches', detail: 'Source-supported matches get a draft for you to review. Nothing is sent.' },
};

export const QUALIFICATION: Record<QualificationStatus, { label: string; short: string; description: string }> = {
  qualified: {
    label: 'Source-supported match',
    short: 'Matches',
    description: 'Every requirement has a cited quote. Review the evidence and draft before outreach.',
  },
  needs_review: {
    label: 'Needs review',
    short: 'Needs review',
    description: 'Some evidence is missing or ambiguous, or scoring was unavailable.',
  },
  not_qualified: {
    label: 'Not qualified',
    short: 'Not qualified',
    description: 'At least one requirement is contradicted by a cited source.',
  },
};

export const QUALIFICATION_ORDER: QualificationStatus[] = ['qualified', 'needs_review', 'not_qualified'];

export const VERDICT_LABEL: Record<Verdict, string> = { match: 'Match', mismatch: 'Contradicted', unknown: 'No evidence' };

const EMAIL_STATUS: Record<string, string> = {
  draft_needs_review: 'Draft ready for review',
  skipped: 'No draft (not a match)',
  failed: 'Draft unavailable',
  not_requested: 'No draft',
  time_limit: 'No draft (time limit reached)',
};
const SCORING_STATUS: Record<string, string> = {
  complete: 'Scored',
  failed: 'Scoring unavailable',
  pending: 'Not scored',
  time_limit: 'Not scored before the time limit',
};
const SOURCE_KIND: Record<string, string> = {
  search_snippet: 'Search snippet',
  company_page: 'Company page',
  profile_page: 'Company profile page',
  fictional_fixture: 'Fictional sample source',
  evidence_search: 'Company fact search',
  gemini_search_grounding: 'Google search result',
};
const RUN_STATUS: Record<string, string> = { complete: 'Complete', partial: 'Partial', failed: 'Failed' };

const humanise = (value: string) => value.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase());
export const emailStatusLabel = (value?: string) => (value ? EMAIL_STATUS[value] ?? humanise(value) : '');
export const scoringStatusLabel = (value?: string) => (value ? SCORING_STATUS[value] ?? humanise(value) : '');
export const sourceKindLabel = (value?: string) => (value ? SOURCE_KIND[value] ?? humanise(value) : 'Source');
export const runStatusLabel = (value?: string) => (value ? RUN_STATUS[value] ?? humanise(value) : 'Unknown');

/** Strips the backend's "ICP requirement: " / "Industry: " prefixes for compact chips. */
export function requirementShort(requirement: string): string {
  return requirement.replace(/^ICP requirement:\s*/i, '').replace(/^Industry:\s*/i, 'Industry: ');
}

export function validScore(lead: Pick<Lead, 'score'>): number | null {
  return Number.isInteger(lead.score) && (lead.score as number) >= 0 && (lead.score as number) <= 100
    ? (lead.score as number)
    : null;
}

export type ScoreTone = 'excellent' | 'good' | 'partial' | 'poor';
export function scoreTone(lead: Pick<Lead, 'score' | 'qualification_status'>): ScoreTone {
  if (lead.qualification_status === 'not_qualified') return 'poor';
  const score = validScore(lead);
  if (score === null || lead.qualification_status === 'needs_review') return 'partial';
  return score >= 80 ? 'excellent' : 'good';
}

export function formatApiError(error: unknown): string {
  const detail = (error as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail) && detail.length) {
    const first = detail[0] as { loc?: unknown; msg?: unknown };
    const field = Array.isArray(first.loc) ? first.loc.filter((part) => part !== 'body').join('.') : '';
    return (field ? field + ': ' : '') + (typeof first.msg === 'string' ? first.msg : 'Invalid input.');
  }
  return 'Invalid input. Check the field limits.';
}

export function formatDate(iso?: string): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}

export function formatDateTime(iso?: string): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

export function relativeTime(iso: string | undefined, now = Date.now()): string {
  if (!iso) return '';
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return '';
  const seconds = Math.round((now - then) / 1000);
  if (seconds < 45) return 'just now';
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days < 7) return days === 1 ? 'yesterday' : `${days} days ago`;
  return formatDate(iso);
}

export function formatUsd(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return 'Unavailable';
  if (value === 0) return '$0.00';
  return value < 0.01 ? `$${value.toFixed(4)}` : `$${value.toFixed(2)}`;
}

export function formatSeconds(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '–';
  if (value < 1) return `${Math.round(value * 1000)} ms`;
  if (value < 60) return `${value.toFixed(1)} s`;
  return `${Math.floor(value / 60)} min ${Math.round(value % 60)} s`;
}

export function formatCount(value: number | null | undefined): string {
  return (value ?? 0).toLocaleString();
}

/** Splits a stored draft ("Subject: …\n\nBody") into its parts. */
export function splitDraft(draft: string): { subject: string; body: string } {
  const match = /^Subject:\s*(.*)\n+([\s\S]*)$/.exec(draft);
  return match ? { subject: match[1] ?? '', body: (match[2] ?? '').trim() } : { subject: '', body: draft };
}
