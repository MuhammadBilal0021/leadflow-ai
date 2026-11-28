import type { Lead, RunResult } from '../src/types';

export const quote = (q: string, source = 's0') => ({
  source_id: source,
  quote: q,
  url: 'https://acme.example/about',
  kind: 'company_page',
  retrieved_at: '2026-11-01T00:00:00+00:00',
});

export function lead(overrides: Partial<Lead> = {}): Lead {
  return {
    id: 'acme.example',
    company_name: 'Acme HR',
    website: 'https://acme.example/',
    profile_url: '',
    score: 88,
    score_reason: 'Strong fit.',
    qualification_status: 'qualified',
    scoring_status: 'complete',
    email_status: 'draft_needs_review',
    email_draft: 'Subject: Hello Acme\n\nA short body.',
    criteria: [
      { id: 'c0', requirement: 'Industry: HR tech', verdict: 'match', citations: [quote('Acme is an HR tech company')] },
      { id: 'c1', requirement: 'ICP requirement: US-based', verdict: 'unknown', citations: [] },
    ],
    facts: { industry: { status: 'source_supported', value: 'HR tech', citation: quote('Acme is an HR tech company') } },
    sources: [{ id: 's0', url: 'https://acme.example/about', text: 'Acme is an HR tech company.', kind: 'company_page', retrieved_at: '2026-11-01T00:00:00+00:00' }],
    ...overrides,
  };
}

export function runResult(overrides: Partial<RunResult> = {}): RunResult {
  return {
    run_id: 'a'.repeat(32),
    created_at: '2026-11-28T10:00:00+00:00',
    mode: 'sample',
    status: 'complete',
    summary: 'Found 3 candidates.',
    warnings: [],
    metrics: { elapsed_seconds: 0.5, llm_requests: 0, search_requests: 0, estimated_cost_usd: 0 },
    leads: [
      lead(),
      lead({ id: 'b', company_name: 'Beta Talent', qualification_status: 'needs_review', score: 59, email_draft: '', email_status: 'skipped' }),
      lead({ id: 'c', company_name: 'Cobalt Consult', qualification_status: 'not_qualified', score: 39, email_draft: '', email_status: 'skipped' }),
    ],
    ...overrides,
  };
}
