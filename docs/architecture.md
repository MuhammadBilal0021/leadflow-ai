# Architecture

```mermaid
flowchart TD
    UI[React + TypeScript UI: sample or live] --> API[FastAPI: session, validation, live access]
    API --> Limits[Transactional quotas and bounded workers]
    Limits --> Sample[Fictional offline workflow]
    Limits --> Graph[LangGraph fixed workflow]
    Graph --> Search[Tavily or Gemini Search Grounding]
    Search --> Filter[Drop non-companies, merge duplicates]
    Filter --> Profiles[Tavily page reads: profile pages]
    Profiles --> Enrich[IP-pinned website reader, websites found in profile text]
    Enrich --> Blocked[Tavily page reads: websites that blocked the reader]
    Blocked --> Facts[Tavily fact search: only companies missing a needed fact]
    Facts --> Score[Gemini assessment, two models side by side]
    Score --> Gate[Schema and exact-quote validation]
    Gate --> Rules[Code decides headcount and funding-stage requirements]
    Rules --> Signals[Timing signals: AI product free, funding and AI hiring via one search for non-rejected leads]
    Signals --> Draft[Qualified leads only: draft with actual sender offer and quoted signals]
    Sample --> Report[Run report and measured usage]
    Draft --> Report
    Report --> DB[(SQLite: session-owned history)]
    Report --> SSE[Async event queue and SSE]
    SSE --> UI
    DB --> Export[Formula-safe CSV export]
    Export --> UI
```

## Frontend

The UI in `frontend/` is a Vite + React + TypeScript + Tailwind app. `npm run build` writes a static bundle to `static/`, which FastAPI serves at `/` and `/static`. The bundle is committed so the app runs with Python alone; CI rebuilds it and fails if the committed copy is stale. The UI reads the same JSON and SSE endpoints as before; no backend changes were required.

## Boundaries and state

`AgentState.leads` is replaced by each sequential stage. There is no merging reducer to reintroduce duplicates or undo score sorting. Search identifies direct websites by normalized hostname and directory profiles by profile path. It keeps source snapshots rather than treating a directory profile as a company homepage. A profile-only company's website is taken from its collected text only when the domain matches the company name, and is then read with the same IP-pinned reader.

Company facts are gathered cheapest first (`tools/evidence.py`): Tavily page reads of profile pages, the app's own website reader, Tavily page reads of websites that blocked it, and finally a 1-credit Tavily search only for companies that still lack a headquarters, headcount or funding fact the requirements need and that no source already rules out. Fact-search results are kept only when they name the company.

A worker sets a ContextVar containing its own cancellation event, bounded-event emitter, deadline and usage counters. Provider tools check this context before scheduling more work. Stage wrappers emit explicit events and timings. No code captures global stdout.

The ASGI event stream waits on an asyncio queue, so an idle stream does not block the event loop. The worker performs synchronous provider and database work outside that loop. Disconnect and deadline checks stop subsequent operations; this is cooperative cancellation, not forced interruption of threads.

## Evidence contract

The scorer receives source snapshots and requirement IDs. A strict Pydantic schema bounds the score and requires one assessment per requested ID. Application code rejects missing/duplicate IDs, invalid source references and invented quotes. Unsupported verdicts become unknown. Qualification is decided in application code. Facts need a literal value in their validated citation. Short verified quotes are widened to their sentence or section for review.

`tools/rules.py` then decides headcount and funding-stage requirements deterministically from the verified quotes and facts, recording a `rule_note`; a size or funding match that the quote cannot confirm becomes unknown, and customer descriptions ("we serve Series B-D companies") are ignored. Other requirements (industry, location, qualitative criteria) remain model judgments over verified quotes.

Model calls are paced per model. With `GEMINI_SPREAD_LOAD` the primary and fallback models share the work; a model that reports exhausted quota is skipped for a cooldown. Near the run deadline no new model call starts: unscored companies are marked `time_limit` and the report is saved as partial.

This validates structural provenance. It cannot prove that a quote entails the verdict, that the publisher is truthful, or that the profile belongs to the intended entity. The UI exposes this distinction.

## Persistence

SQLite stores hashed session capabilities, report JSON, and start-budget events. Ownership predicates are used for listing, reading, export and deletion. Raw cookie capabilities and live access tokens are not stored. SQL uses bound parameters. Connections commit/rollback and close explicitly.

History is bounded by age and count. Cleanup runs during session creation and report writes. Expired history is hidden from reads immediately, even before physical cleanup.

## Scaling path

The present deployment uses one server process and two worker threads. Before multiple processes or hosts, move jobs, cancellation, concurrency limits, sessions and quotas to shared infrastructure; add authenticated user identities and owner-scoped queues. Keep the same evidence contract and regression tests.

## Timing signals

`tools/signals.py` adds reasons a company might buy now, each an exact quote with its URL. "Builds with AI" is read from pages already collected. For qualified and needs-review companies only, one Tavily search (company name as an exact phrase, past year) is scanned by code for a recent funding round (the company must be the subject, the page must mention the industry or the company's website, and negated, lifetime-total and dated-old statements are skipped) and for AI/ML hiring on job pages or hiring posts. Signals are never model-generated; drafts may cite them verbatim.
