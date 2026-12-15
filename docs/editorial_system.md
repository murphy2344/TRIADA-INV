# TRIADA Editorial System — Phase 1

Public group only. Mini App and personal portfolio interfaces remain unchanged.

## Editorial contract
- Breaking: attributed reported event; market transmission; affected instruments; conditional scenario, horizon and risk; dissent when the critic disagrees; original source link and timestamp when available.
- Hourly/morning/evening/weekly/monthly: numbered stories, source link per story, distinct interpretation, no decorative hashtag blocks or mandatory long/short call. Keep separate Track Record and crypto sentiment context. Existing edition schedule, archive, topic routing and internal recommendation tracking remain in place.
- An AI summary is not independent verification. An impact label is qualitative relevance, not an expected return. Do not equate confidence with observed probability.
- Media: same-symbol daily-close history from the existing Yahoo route, rendered using Pillow (no new paid API); show actual latest observation date, sample count, relative change from the first close. Never invent missing prices. If history is unavailable, use an existing source RSS image, labeled as illustrative, or publish text. Source image publication rights have not been independently reviewed; the RSS image path is inherited, not a rights clearance. No search-engine photo is presented as evidence.
- Static digest cover assets remain in phase 1; dynamic digest covers, rights-cleared thematic photos, quantitative event studies and full market-pulse/rubric redesign are separate work.
- Acceptance: tests for escape and unsafe links, missing data, rumor and dissent, per-story provenance, symbol mismatch and invalid series; existing offline suite. After CI, confirm on a controlled Telegram publication, including photo-to-text fallback and real chart provenance. No live verification is implied by this document.

## Phase 2 — dynamic digest covers
- All five news editions generate a 1200×675 JPEG from the edition kind, Moscow publication time, number of included stories (four or five, matching the body), and up to four explicitly supplied instrument symbols. No fabricated returns, implied market direction, extra network calls or external photographs.
- Rendering runs off the asyncio event loop. On rendering failure the existing sender publishes the heading and text instead; no schedule, topic routing, archive, or Mini App change.
- Offline tests validate all five variants, empty editions, duplicate/invalid tickers and timestamp conversion. A real Telegram publication still requires acceptance verification.
- The collection window for weekly/monthly editions and quantitative market-impact validation remain separate tasks; a cover date is the publication time, not evidence that the news covers the entire period.

## Phase 3 — publication rules

- A separate alert requires high or critical relevance. Rumors are held back. Other relevant analysis remains available to the hourly selection without a repeat model call. Partial reports are labeled. This changes which stories trigger Track Record, which still records only sent alerts.
- Hourly covers the preceding complete Moscow hour. Morning and evening summarize the preceding 12 hours. Weekly starts Monday at midnight and monthly starts on the first day of the month. Both end at compilation time. Coverage depends on available reporting.
- Select Russian stories with a dated source and link from analyzed and published material. Exclude prior editions. Rank by qualitative impact, presence of an explanation and recency. Weekly and monthly spread top-ranked stories across five portions of the period and prefer distinct dates before filling remaining slots. Recaps reuse the original assessment without reissuing trading signals.
- Rejoin RSS images by story ID for the active poll and compare chart identities after explicit alias resolution. Images remain illustrative. A delayed retry without an image can still publish text.
- The pinned pulse, snapshots and leaders show observation dates. Yield moves use basis points. Growth and decline lists require matching signs. Quotes may be delayed or include an unfinished session.

## Phase 4 — news visuals and interpretation

- For an eligible named instrument, request one month of daily observations. Use Yahoo Finance or a single independently retrieved series from Twelve Data (supported equities and indices) or Coinbase Exchange (supported crypto pairs). Reject mismatched instruments and stale or future end dates. The plotted change covers the displayed sample and carries no claim of event causality. A session in progress may still move.
- Use an image supplied for the same story when a chart is inappropriate or unavailable. Prefer a full-size still. Keep the original article link. Attribution does not establish image licensing. Hourly, morning and evening media concern story 01 only. Retain dated covers for long recaps and missing short-edition visuals, and text for a breaking story with no suitable media.
- An optional observation to monitor appears alongside the transmission mechanism. Model scenarios and risks fold into an expandable Telegram quote. Story timestamps are shown in Moscow time. Delivery logs distinguish graphic, photo, cover and text without article URLs.

## Phase 5 — provider outages and measured market context

- A provider pause is distinct from an attempted analysis failure. Continue ingestion while paused. Respect Retry-After, Gemini retryDelay or the Groq wait duration. Shared process-local cooldowns cover critic calls. Concurrent scheduler paths share an in-flight story ID guard.
- Keep the 30-minute breaking window. At most one spare slot per two-minute poll can recover an older eligible story from the pending queue for editorial selection within 12 hours. No delayed alerts or backdated trading signals. The hourly edition retains its own source-time boundaries.
- The pulse and snapshot compare Nasdaq Composite, S&P 500 and VIX only when both session dates match. The spread is Nasdaq percentage change minus S&P 500 percentage change, in percentage points. No AI or extra quote requests are required.
- The recommendations checkpoint estimates row values in array form. Exact UTF-8 bytes, compressed transfer and row limits remain enforced without pruning historical signals.
