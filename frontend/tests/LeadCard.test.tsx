import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { LeadCard } from '../src/components/LeadCard';
import { lead, quote } from './fixtures';

const payload = '<img src=x onerror=alert(1)>';

describe('LeadCard', () => {
  it('renders untrusted content as text, never as HTML or unsafe links', async () => {
    const hostile = lead({
      company_name: payload,
      website: 'javascript:alert(1)',
      profile_url: 'data:text/html,<script>alert(1)</script>',
      score: 999,
      score_reason: payload,
      email_draft: `Subject: ${payload}\n\n${payload}`,
      criteria: [{ id: 'c0', requirement: payload, verdict: 'match', citations: [{ ...quote(payload), url: 'javascript:alert(1)' }] }],
      sources: [{ id: 's0', text: payload, url: 'javascript:alert(1)', kind: payload, retrieved_at: payload }],
      facts: { industry: { status: 'source_supported', value: payload, citation: null } },
    });
    const { container } = render(<LeadCard lead={hostile} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: /evidence/i }));
    await user.click(screen.getByRole('button', { name: /draft email/i }));
    await user.click(screen.getByRole('button', { name: /evidence/i }));

    expect(screen.getByRole('heading', { name: payload })).toBeInTheDocument();
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('script')).toBeNull();
    for (const anchor of container.querySelectorAll('a')) {
      expect(anchor.getAttribute('href')).toMatch(/^https?:\/\//);
    }
    expect(screen.getByRole('img', { name: 'Score unavailable' })).toHaveTextContent('?');
  });

  it('shows verdicts, facts and the draft on demand', async () => {
    render(<LeadCard lead={lead()} />);
    const user = userEvent.setup();
    expect(screen.getByText('1 of 2 requirements matched')).toBeInTheDocument();
    expect(screen.getByText('Source-supported match')).toBeInTheDocument();
    const facts = screen.getByText('Industry', { selector: 'dt' }).parentElement!;
    expect(within(facts).getByText('HR tech')).toBeInTheDocument();
    expect(screen.queryByText('A short body.')).toBeNull();

    await user.click(screen.getByRole('button', { name: /draft email/i }));
    expect(screen.getByText('Hello Acme')).toBeInTheDocument();
    expect(screen.getByText('A short body.')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /evidence/i }));
    expect(screen.getByText('“Acme is an HR tech company”')).toBeInTheDocument();
    expect(screen.getByText(/No quote in the retrieved sources/)).toBeInTheDocument();
    const link = screen.getAllByRole('link', { name: /company page/i })[0]!;
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('flags failed scoring instead of showing a verdict summary', () => {
    render(<LeadCard lead={lead({ scoring_status: 'failed', score: null, qualification_status: 'needs_review', criteria: [], email_draft: '' })} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Scoring unavailable');
    expect(screen.queryByText(/requirements matched/)).toBeNull();
  });

  it('shows when code decided a requirement and why', async () => {
    const ruled = lead({
      criteria: [{ id: 'c1', requirement: 'ICP requirement: 10-50 employees', verdict: 'match', checked_by: 'rule',
        rule_note: '31 employees is within 10-50', citations: [quote('## Headcount - Now: 31')] }],
    });
    render(<LeadCard lead={ruled} />);
    await userEvent.setup().click(screen.getByRole('button', { name: /evidence/i }));
    expect(screen.getByText('31 employees is within 10-50')).toBeInTheDocument();
    expect(screen.getByText('Checked by rule:')).toBeInTheDocument();
  });

  it('shows timing signals as badges and as quoted evidence with safe links', async () => {
    const signalled = lead({
      signals: [
        { type: 'recent_funding', quote: 'Acme raised a $12M Series A in March 2026.', url: 'https://news.example/acme' },
        { type: 'hiring_ai', quote: payload, url: 'javascript:alert(1)' },
      ],
    });
    const { container } = render(<LeadCard lead={signalled} />);
    expect(screen.getAllByText('Raised recently').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Hiring AI/ML').length).toBeGreaterThan(0);
    await userEvent.setup().click(screen.getByRole('button', { name: /evidence/i }));
    expect(screen.getByText('“Acme raised a $12M Series A in March 2026.”')).toBeInTheDocument();
    expect(screen.getByText(`“${payload}”`)).toBeInTheDocument();
    expect(container.querySelector('img')).toBeNull();
    for (const anchor of container.querySelectorAll('a')) expect(anchor.getAttribute('href')).toMatch(/^https?:\/\//);
  });

  it('explains companies that were not scored before the time limit', () => {
    render(<LeadCard lead={lead({ scoring_status: 'time_limit', score: null, qualification_status: 'needs_review', criteria: [], email_draft: '', email_status: 'skipped' })} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Not scored before the time limit');
  });
});
