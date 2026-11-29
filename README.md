# LeadFlow AI

A source-backed company research and outreach drafting app built with FastAPI, LangGraph, Gemini (`google-genai`), and Tavily / Google Search grounding. Discover candidates, inspect the evidence behind their qualification, and review personalized drafts.

This is a fixed four-stage AI workflow. It does not find verified recipient addresses or send emails.

![Fictional sample results](docs/screenshots/sample-results.png)

## Run the sample without API keys

Use Python 3.12 or 3.13. The built web interface is committed in `static/`, so Node is only needed to change the frontend.

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe app.py
```

macOS / Linux:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python app.py
```

Open [localhost](http://127.0.0.1:8000) and click **Run sample**. The six sample companies, sources, labels and draft examples are fictional. Sample targeting is fixed to HR tech SaaS in the US, 50-200 employees, Series A or B. Changing your pitch changes the sample drafts. Sample mode makes zero provider calls and costs $0.

## Enable live research

Copy `.env.example` to `.env` only if you do not already have a populated `.env`. Preserve existing secrets.

Set `GEMINI_API_KEY`, `TAVILY_API_KEY` and a long random `APP_ACCESS_TOKEN`. Generate a token locally:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Restart the server, choose **Live research**, and enter that access token. It stays in page memory and is not included in saved runs. `APP_ACCESS_TOKEN` and `GEMINI_API_KEY` are required for live runs; `TAVILY_API_KEY` is required with the recommended `SEARCH_PROVIDER=auto` or `tavily`.

### Recommended free-tier settings

Check your limits in Google AI Studio (Usage → Rate limits). On the free tier, Flash Lite models allow about 15 requests per minute and 500 per day each, while larger models such as `gemini-4-hydrogen` allow about 20 per day, which a single 20-company search uses up. A working setup:

| Setting | Value | Why |
|---|---|---|
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Enough daily quota for repeated searches |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.1-flash-lite` | Separate quota; also used side by side (below) |
| `GEMINI_SPREAD_LOAD` | `true` (default) | Sends requests to both models, each within its own pace and quota; roughly halves scoring time |
| `GEMINI_RPM` | `12` | Requests per minute per model, a little below the plan limit |
| `TAVILY_PAGE_READS` | `true` (default) | Reads profile pages and blocked websites through Tavily (~0.2 credits per page) |
| `EVIDENCE_SEARCH` | `true` (default) | One extra search (1 credit) per company still missing a needed fact |
| `SIGNALS_SEARCH` | `true` (default) | One search (1 credit) per qualified or needs-review company for recent funding or AI hiring |

If a model reports that its quota is exhausted, the app stops sending it requests for 15 minutes (an hour for daily quotas) and uses the other. Google Search grounding (`SEARCH_PROVIDER=gemini`) needs billing for Gemini 3 and newer models, so keep Tavily on the free tier. Tavily's free plan has 1,000 credits per month.

The browser submits industry, the ideal customer profile (ICP), up to eight extra must-match requirements, a sender offer, and 1-20 desired candidates. Discovery can return fewer candidates.

## How a live search works

1. **Discover.** Four Tavily searches (LinkedIn, Crunchbase, company sites, Y Combinator) for your industry and ICP. Size and funding phrases are left out of the queries because they attract listicles; they are still checked later. Results are filtered: news, listicles, job and careers pages, press pages, social media, marketplaces, trade bodies, public agencies and (unless your industry is investing) investors are dropped. The same company found on several sites is merged.
2. **Gather facts, cheapest first.**
   - Tavily reads each company's profile page in one batched request (~0.2 credits per page).
   - The app's own reader (free) reads company websites. For companies found only as profiles, it looks for the website in the collected text and accepts it only if the domain matches the company name.
   - Websites that block the app's reader are read through Tavily.
   - One Tavily search (1 credit) runs only for companies still missing a headquarters, headcount or funding fact your requirements ask about, and is skipped for companies a source already rules out. Search results are kept only if they name the company.
3. **Assess.** Gemini assesses every requirement with quotes (see below).
4. **Timing signals.** Reasons a company might buy now, each shown as a badge with its quote and link:
   - **Builds with AI:** its own website or profile page mentions AI, LLMs or machine learning (free).
   - **Raised recently:** a page from the past year says the company raised a round. One search (1 credit) runs only for qualified and needs-review companies. The company must be the one raising, the page must mention your industry or the company's website (so namesakes are ignored), and lifetime totals ("has raised $17M"), "has not raised" statements and dated rounds over a year old are skipped.
   - **Hiring AI/ML:** a job page or hiring post from the same search names the company and an AI, ML or LLM role.

   Signals are found by code, not the model, so they are never invented, but they can be missed or out of date: check the quote and date before mentioning one.
5. **Draft.** Qualified companies get a draft that uses your actual offer and may open with a signal, stated as quoted.

A typical 20-company search takes 75-105 seconds and uses about 20 Gemini requests and 20-30 Tavily credits.

## How qualification works

- Every source is saved with its URL and retrieval timestamp.
- The ICP is split into separate requirements at commas, semicolons and new lines (not inside numbers such as "1,000+"). The model assesses the industry, each ICP requirement and every additional requirement.
- Every match or contradiction must cite an exact quote present in the retrieved text. Short quotes are shown with their sentence or section, for example "## Headcount - Now: 31".
- **Headcount and funding-stage requirements are decided by code.** For requirements such as "10-50 employees", "1,000+ employees" or "Series A or B", the app reads the headcount or latest funding stage from the verified quotes and shows a note such as "31 employees is within 10-50". A size or funding match the quote cannot confirm becomes unknown. Descriptions of a company's customers ("we serve Series B-D companies") are not read as its own facts. A requirement that mixes size and funding is left to the model.
- **Source-supported match:** all requirements have cited matches and the validated score is at least 60.
- **Needs review:** missing evidence, invalid scoring, or a score below 60 without a cited contradiction. Unknown evidence caps the score at 59.
- **Not qualified:** at least one cited contradiction. The score is capped at 39.
- Industry, location, employee count and funding show a source-supported value or **unknown**.
- Only qualified leads receive drafts. Your actual offer is used. All drafts require human review.
- If the run's time limit approaches, companies not yet assessed are kept and marked "Not scored before the time limit", and the report is saved as partial. Run again with fewer companies to finish them.

Narrow profiles often produce mostly "not qualified" results with quoted reasons (for example, a company has 300 employees when you asked for 10-50). Looser or fewer requirements produce more matches.

An exact quote establishes what a source says. It does not independently establish truth, company identity, freshness, or semantic correctness. Prompt injection and incorrect model interpretation remain possible; review the evidence before outreach.

## Saved runs and exports

Completed, partial, and failed-search reports are saved in SQLite. A random HttpOnly, SameSite=Strict cookie limits history, reading, export, and deletion to that browser session. Clearing cookies loses access. An access token alone cannot retrieve someone else's saved runs.

Retention is up to seven days, with at most 50 reports per session and 500 globally. The default database is `data/runs.sqlite3`; override it with `LEADFLOW_DB`. The database contains your pitch, targeting and retrieved company information, so keep it private. No provider keys or live access tokens are saved in reports.

CSV export includes evidence, facts and criteria, and escapes spreadsheet formula prefixes. You can delete a saved report from history.

## Limits and deployment

Default protections:

- No paid runs without the configured live access token.
- Two simultaneous workers per process; 240-second run deadline. New model calls stop when time runs short, so large runs are saved as partial instead of discarded.
- Ten starts per session per rolling hour, 30 per client IP per rolling hour, and `MAX_LIVE_RUNS_PER_DAY` live starts per rolling 24 hours (default 50).
- Shared live budget is transactional in SQLite. Failed/cancelled starts still consume quota.
- Input size limits, safe text rendering, same-origin mutation checks and security headers.
- Scraping permits only public HTTP(S) addresses on standard ports, validates all DNS answers and redirects, and connects to the validated IP with TLS hostname verification.
- Scraping limits redirects and time, reads at most 512 KB of a page (larger pages are cut off, not downloaded further), rejects compressed responses, and does not use environment HTTP proxies. Tavily's page reader fetches pages on Tavily's servers, not from this machine.
- Disconnecting cancels future work. An in-flight network request may finish before cancellation is observed. DNS resolver delays can outlive the cooperative deadline.

Run **one Uvicorn worker** for this version. The concurrency semaphore is process-local. Use the default loopback binding for local work. For an internet-facing deployment, put it behind HTTPS and an authenticated reverse proxy with request/time/rate limits, set `COOKIE_SECURE=true`, set `ALLOWED_ORIGIN` to your public HTTPS origin (e.g. `https://leadflow.example.com`), and restrict outbound networking at the infrastructure layer. Do not distribute the live access token to anonymous demo visitors. Proxy clients share the proxy IP quota unless you add a trusted-proxy design; arbitrary forwarded headers are deliberately ignored.

This remains a small single-instance app, not a multi-tenant SaaS deployment.

## Usage and cost

Each report records wall time, stage durations, model/search calls, Tavily credits and page reads, and input/output tokens. Add your own plan rates to `.env` to calculate estimated total cost and cost per qualified lead:

- `GEMINI_INPUT_USD_PER_MILLION`
- `GEMINI_OUTPUT_USD_PER_MILLION`
- `TAVILY_USD_PER_CREDIT` (only needed when Tavily search credits are used)

Blank rates mean **unavailable**, not zero. Estimates are not invoices: failed requests and unreported usage may be excluded. Sample mode always records zero API usage.

## Tests, evaluation and dependency checks

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m evals.evaluate
.\.venv\Scripts\python.exe -m scripts.benchmark
.\.venv\Scripts\python.exe -m pip_audit -r requirements.lock --disable-pip --no-deps --strict
```

Use `.venv/bin/python` instead on macOS/Linux.

The unit tests never call paid providers: workflow tests switch off `EVIDENCE_SEARCH`, `TAVILY_PAGE_READS` and `SIGNALS_SEARCH`, and provider clients are mocked, even when `.env` contains real keys.

The default evaluation uses six manually labelled fictional cases and supplied model assessments to check the qualification rules. Its accuracy, precision and recall describe **policy regression**, not live model performance. To evaluate your configured model against the same fixed evidence, explicitly opt into a paid model evaluation:

```bash
python -m evals.evaluate --live --output evals/live-results.json
```

This uses Gemini API quota/credits, does not search/scrape, and does not measure real-world discovery quality. Expand the labelled dataset with genuine, permissioned source snapshots before making portfolio accuracy claims. `test_gemini.py` is also an explicitly invoked live smoke check; importing it never calls the API.

CI runs the backend tests, the offline evaluation, and the lockfile advisory scan on Python 3.12 and 3.13, plus a frontend job (typecheck, tests, runtime `npm audit`, and a check that the committed `static/` bundle matches a fresh build). It requires no API secrets. Refresh dependency pins and the complete lock together, then rerun tests and the scan. An audit only covers advisories known at scan time.

## Frontend development

The interface is React 19 + TypeScript + Tailwind CSS, built with Vite from `frontend/` into `static/`. Use Node 22+:

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173, proxies /api to the backend on :8000
npm run typecheck
npm test
npm run build      # rewrites ../static; commit the result
```

Run the backend (`python app.py`) alongside `npm run dev`. The built bundle loads only same-origin scripts and styles, so the server's Content-Security-Policy is unchanged. Untrusted text is rendered through React's escaping; external links go through `safeUrl`, and a test rejects raw HTML sinks in `frontend/src`. `frontend/.npmrc` enables `legacy-peer-deps` because npm 10 crashes resolving Vitest's optional peers; every required peer is pinned explicitly.

On Windows, run the frontend tests from a path with an uppercase drive letter (`D:\...`). If the shell is in a lowercase path such as `d:\...` (VS Code can open folders that way), Vitest loads its runner twice and every test file fails with "failed to find the current suite".

## Architecture and portfolio notes

See [architecture](docs/architecture.md), [security boundaries](docs/security.md), and [verification results](docs/verification.md).

A useful portfolio description:

> Built an evidence-backed lead research workflow using FastAPI and LangGraph, with streamed progress, exact-quote validation, conservative qualification, isolated execution, session-owned reports, CSV export, and automated security regressions.

Describe measured live results separately from fictional walkthroughs. Strong next steps are a labelled real-world evaluation set with replayed provider responses (so changes can be measured without API costs), a second check of matches on qualitative requirements, must-have versus nice-to-have requirements, decision-maker contacts, caching of company facts across runs, and durable job workers before horizontal scaling.

MIT licensed; see [LICENSE](LICENSE).
