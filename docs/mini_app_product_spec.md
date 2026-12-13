# TRIADA-INV Telegram Mini App — product contract

Status: foundation specification. This document consolidates the product decisions already recorded in the project documentation and prior TRIADA discussions. It does not claim that every surface below is deployed.

## Production data contract (Phase 2)

| Surface | Authoritative source | Failure behaviour |
|---|---|---|
| Portfolio, watchlist, alerts | Shared Neon PostgreSQL used by the Telegram bot; bounded Upstash Redis failover | Show unavailable/partial state, never substitute demo values |
| News Intelligence | `news_items` archive from the Telegram-group pipeline, including persisted AI analysis | Empty state when no recent archived story is available |
| Track Record | `recommendations` table, fixed-horizon results only in Mini App accuracy | Pending and legacy records remain visible and are excluded from Mini App accuracy |
| Quotes and charts | Existing Yahoo → Finnhub → Twelve Data provider adapters, cached and request-bounded | Explicit `quote_unavailable`; no previous-close or average-price substitution |
| Sector analytics | Existing sector ETF adapters, cached for 15 minutes | Explicit unavailable state |
| AI Lab research | Existing personalized technical research over the authenticated user's portfolio/watchlist | Ten-minute cache and provider failure state |

All personalized routes derive the user ID exclusively from verified Telegram `initData`.
The production interface does not display demo figures; `?preview=1` remains a deliberate UI-only preview.

### Terminal gap review

The previous Markets screen offered a small fixed catalogue, a price line without an
observation time, and an empty peer tab. An investor needs the instrument's identity
and data provenance first, then the research relevant to its asset class.

| Workflow | Mini App implementation | Remaining gap |
|---|---|---|
| Locate an instrument | Local catalogue plus bounded Yahoo symbol search with venue and type where supplied | Provider coverage varies by market; no exhaustive exchange listing |
| Review S&P 500 | Separate index card, levels in points, related funds, VIX, US 10Y, macro calendar and tagged TRIADA news | Intraday index history and constituent breadth depend on provider coverage and separate datasets |
| Research a company | Bot fundamentals, EPS actual vs consensus, analyst target range, sector comparisons and SEC 10-K/10-Q links | Full statement time series and fiscal-period comparisons |
| Evaluate a trading setup | Interactive line and candle chart, real OHLC and volume, bar selection, two-point change, and SMA 20 on displayed bars; existing bot RSI and daily averages remain in Technicals | Cross-asset comparison, more overlays and backtesting |
| Review positioning and events | FRED calendar and translated news already published by the bot | Dedicated COT and 13F screens, and the remaining bot report and portfolio workflows |

The chart displays the last bar's date for daily and weekly data, or its timestamp for intraday data.
Fallback quotes with an unknown observation time are labelled accordingly.
The asset chart uses Yahoo OHLC without automatic dividend adjustment. The session summary and prior close come from the same provider. A quote-only fallback does not create historical bars or session values. No additional paid service is required.
During Yahoo outages the chart can use Coinbase Exchange spot history for supported USD crypto pairs, or Twelve Data and Alpha Vantage history on available instruments. The UI identifies the fallback venue and resolution and labels a daily substitute for an unavailable intraday chart. SPY remains a distinct fund when linked from S&P 500. The trading session summary uses a compact horizontal layout.

## Product role

TRIADA-INV is a financial-intelligence terminal opened inside Telegram. The bot remains the command, notification and quick-answer surface. The Mini App is the visual workspace for charts, research, comparisons, portfolios and history. It is not a separate consumer website or downloadable application.

North star: Bloomberg-inspired analytical depth with Apple-inspired interaction clarity. This does not imply Bloomberg-equivalent data rights, latency, coverage or institutional accuracy.

## Navigation and surfaces

The mobile primary navigation contains five destinations:

1. Home
2. Markets
3. News
4. Portfolio
5. AI Lab

Secondary destinations remain directly reachable from contextual cards, the header and Telegram launch parameters:

- Market Analytics
- Alerts
- History / Track Record
- Settings / Profile

Telegram posts and bot commands may deep-link to an asset, chart, news event or track-record item through a validated start/launch parameter.

## Screen contract

### Home / Market Overview

- global indices and major assets;
- commodities and crypto where verified data is available;
- market-performance chart with 1D, 1W, 1M, 3M, 1Y and ALL periods;
- market pulse and key events;
- market sentiment with its own methodology and source;
- personal watchlist;
- one news catalyst with a route to the full feed;
- entry points to Market Analytics and Alerts.

### Markets / Asset Terminal

- search by canonical ticker or asset identity;
- price, currency, venue, source, timestamp and freshness state;
- interactive price history and useful technical indicators;
- fundamentals, peers and analyst estimates when licensed/public data allows;
- catalysts, risks and invalidation conditions;
- add/remove watchlist and alert actions;
- no invented chart points, prices or percentages.

### News Intelligence

- event-centric feed rather than a list of duplicated articles;
- source attribution and publication timestamps;
- affected assets, impact level and mechanism;
- catalysts, confirmed facts, inference and uncertainty separated;
- event timeline and impact map;
- filters for source, asset, category and personal relevance;
- user-selected sources and priority delivery remain part of personalization.

### Portfolio

- positions, allocation, P&L, exposure and risk;
- relevant events and news for owned assets;
- performance and risk views with clearly defined methodology;
- private per-user data with strict ownership checks;
- no broker execution unless separately approved after legal and security review.

### AI Research / AI Lab

- Apollo: structured primary research and evidence-based scenarios;
- Athena: independent criticism, missing-evidence checks, alternatives and risk review;
- Hermes: orchestration/final synthesis and personalization only after its contract is formally implemented;
- every role has bounded inputs/outputs, evidence and traceable uncertainty;
- research history and scenario comparison.

### Market Analytics

- sector performance and heatmap;
- macro context, breadth, sentiment and market regime;
- useful data only: no decorative charts;
- source and freshness are visible for material metrics.

### Alerts

- price levels, event rules and schedules;
- explanation of why an alert fired;
- delivery and active/paused state management;
- Telegram remains the notification channel.

### History / Track Record

- immutable original recommendation context;
- direction, horizon, confidence, entry/exit source and timestamps;
- open, resolved, expired and unavailable-data states;
- benchmark, outcome and statistics with published methodology;
- missing price data is never counted as success or failure;
- no cherry-picking or retroactive editing of the original thesis.

## Visual system

- base background `#08090B`;
- graphite surfaces `#14161A`;
- primary text `#F4F5F7`;
- secondary text `#9299A5`;
- positive `#30D158` and negative `#FF453A` only for semantic market movement;
- geometric monochrome triangle identity;
- large rounded blocks, thin dividers, generous spacing and restrained motion;
- mobile-first cards inspired by the clarity of Telegram Wallet, without copying its screens;
- numeric data uses aligned/monospaced presentation;
- green/red are never the only status indicator.

## Security and data contract

- Telegram WebApp `initData` is validated server-side before a user is trusted;
- user ID is derived only from validated init data, never from a client-supplied request field;
- portfolio, watchlist, alert and research access is scoped to the validated user;
- provider secrets never reach the frontend;
- API requests and responses use typed schemas;
- missing, stale, delayed, zero and provider-error states remain distinct;
- all quotes expose source and freshness; delayed data is labelled honestly;
- queues, payloads, concurrency and retries remain bounded;
- frontend and API contract tests are required before merge.

## Delivery order

1. Mobile-first design system and navigation shell.
2. Server-side Telegram authentication and typed API boundary.
3. Read-only Home and personal overview using verified backend data.
4. Asset Terminal and News Intelligence.
5. Portfolio, watchlist and alerts with strict ownership checks.
6. AI Lab and Track Record using existing recommendation evidence.
7. Market Analytics, deeper comparison and desktop adaptation.

The production bot must remain operational throughout this work. New UI surfaces degrade to explicit unavailable states when providers fail; they never fabricate financial data.

### Implemented foundation status

- Telegram HMAC/freshness validation and `/api/miniapp/session` are implemented.
- `/api/miniapp/overview` exposes bounded read-only portfolio, watchlist and active-alert data for the authenticated Telegram user only.
- Market quotes, news, AI research and performance views remain demo-only until their verified API contracts are implemented.

### Обзор и финансовые результаты

График «Динамика рынка» использует защищённый маршрут карточки актива с периодом
`1d`. Приоритет у SPY, затем отображается доступная история с указанием
фактического тикера, источника и периода. Раздел «Отчётность» выводит выручку,
чистую прибыль и разводнённый EPS из SEC EDGAR Company Facts. Показатели
сопоставляются по номеру документа, дате окончания и длительности периода.
Годовые показатели доступны отдельно. Если компания не раскрыла отдельные
данные за четвёртый квартал, приложение не выводит их на основе годового EPS.

### Маршрут из публикации и контроль данных

- «Открыть тикер» в срочной публикации ведёт в личный чат бота с параметром
  `start`. Бот передаёт валидированный тикер в карточку Mini App или в форму
  ценового алерта. Закрытые API по-прежнему требуют подписанный Telegram initData.
- Настроение США учитывает направление SPY, обратное направление VIX и
  большинство среди отраслевых ETF. Требуются минимум два сигнала за ту же
  торговую дату. Для сигнала по секторам нужно не менее шести ETF.
- Портфель оценивается в USD с последним доступным датированным FX-курсом.
  Если котировка или конверсия позиции не подтверждена, общий итог скрывается.
  Доходность позиции показана в её валюте, без эффекта конвертации.
- `/health` проверяет HTTP-процесс. `/health/ready` отвечает HTTP 200 после
  инициализации хранилища и HTTP 503 во время старта. Новостная лента показывает
  дату материала. Доставки алертов отмечаются в журнале `ALERT_DELIVERED`, сбои
  — `ALERT_DELIVERY_FAILED`.

### Управляемая плотность

Основной фон Mini App — `#000000`. Используем мягкие графитовые поверхности,
редкие разделители и приоритет ключевого числа над декоративными акцентами.
Таймфрейм, время наблюдения и единицы измерения остаются доступны. На спокойном
первом экране раскрываются более подробные данные по активу и событию.

Лента читает опубликованный архив `news_items` в Neon порциями по 50.
Курсор учитывает дату публикации и идентификатор. Первая страница обновляется
при возвращении в Mini App. Лента использует опубликованный русскоязычный
анализ и сохраняет переходы к связанным активам.

Торговые сессии отображаются на главной и в новостях. Сервер отдаёт UTC-окна
основной сессии XTKS, XLON и XNYS из exchange-calendars. Клиент переводит часы
в часовой пояс устройства, учитывает перерыв и показывает ближайшее открытие.
Это календарный статус основной сессии. Внеплановые остановки и расширенные
часы торгов не входят в этот вид.

### Audit acceptance checks

- **Signals:** The horizon begins at the recorded entry. The evaluator selects the last complete unadjusted hourly bar whose start and end are inside that window. It records that bar's close time, direction-adjusted gross price movement and maximum adverse movement. Old results without a recorded evaluation timestamp are legacy. A window with no usable bar remains pending. Holiday-only windows and provider retention can limit coverage. Gross price movement excludes fees, spreads, FX conversion, dividends and execution effects. Directional hit rate is not evidence of excess return. A matched benchmark, execution costs and calibration on an independent sample remain research requirements.
- **Quotes and alerts:** Show the actual provider and observation time where available. A date-only bar, absent time, future time or observation older than 45 minutes cannot trigger a price alert. A recorded level condition does not imply a verified crossing between two ticks.
- **News:** A successfully sent hourly, morning, evening, weekly or monthly edition is written to the same archive with its Russian text and source links. Individual stories retain their own attribution. Bot and Mini App match structured ticker tags to the authenticated user's portfolio and watchlist. Prior Telegram posts require a separately authorized import if absent in the archive. Telegram delivery and database persistence have separate failure modes.
- **Sessions:** Tokyo, London and New York use the same exchange-calendar schedules for Mini App and group notifications. Mini App renders local time. The scheduler retries within ten minutes of opening and records successful delivery per exchange session. A live Telegram delivery test requires a writable test chat or an existing recipient's explicit test request.
- **Reports:** Revenue, gross profit, operating profit, net income and diluted EPS come from SEC facts for the same filing and fiscal period when present. Year-on-year comparison requires two matching period types, fiscal dates and currencies.
- **Infrastructure:** The Render blueprint declares the readiness path. Check the existing Render service's runtime setting independently and use the read-only readiness endpoint for verification.

### Telegram group publications

The public group publishing jobs and Mini App share the archived edition.
After Telegram confirms a delivery, the bot stores its Russian text, source links
and any available asset tags. The authenticated group archive filters by the
edition's server-side type, with cursor pagination. The pinned Market Pulse
stores one current snapshot under a stable key. The Mini App Overview includes
shortcuts and readings from the latest published Pulse and Fear & Greed
editions. The publication timestamp is separate from the provider's observation
date. Crypto Fear & Greed and US equity VIX are displayed as distinct measures.

The catalog covers breaking news and five digests, the global pulse and
market snapshot, sentiment, global leaders, both screeners, sector rotation
and heatmap, openings, group technical signals, Track Record results,
macro and earnings calendars, earnings releases, COT and 13F. Personal alert
deliveries, administrative notices and operational monitoring stay outside the
public archive. The current bot's market coverage is global. Existing news and digest rows remain readable. The latest editions already
stored by the previous release remain visible until newer archive rows arrive. Editions absent from the archive appear after
the bot next delivers them. Existing Telegram history is not imported.

### Live news delivery

The authenticated Mini App feed is sorted by the time TRIADA archived a
published item. The original source publication date is kept separately. A
publication advances an in-process revision after its archive write, waking
active Mini App long polls. The client reloads the feed on a revision change
and reconciles periodically across process restarts. Waits are bounded to 20
seconds and 16 concurrent connections; if live waits are unavailable, the
client refreshes on its retry interval. Hidden tabs stop waiting.

RSS collection and the editorial pipeline still precede publication, and
breaking-news processing now considers the newest queued sources first.

### Data trust and delivery measurements

Breaking-news selection prioritizes source-dated stories from the last 90 minutes
over historical or undated candidates while keeping the per-run processing cap.
The publisher logs source, queue entry, Telegram acknowledgement and successful
archive update as distinct times. Archive timing alone cannot measure arrival
on an open phone. Compare latency only within the same delivery path.

Sector analytics refreshes on entry, when visible again and every five minutes
while open. Five-session returns compare six daily closes. The map shows
observed breadth and identifies its data sources and observation times.

Track Record separates fixed-horizon evaluation, legacy and pending records.
The displayed directional movement is before costs and has no benchmark
adjustment. The readiness endpoint expires after three minutes without a
successful storage probe. Render's actual HTTP health check configuration must
point to that endpoint separately.

### Audit acceptance checks

- Breaking publishes source-dated candidates that are at most 30 minutes old
  and that were first seen no earlier than 30 minutes ago, when that timestamp
  is known. The two-item per-cycle publishing cap stays in place. Older or
  undated material remains available to collection, archive and digest jobs.
  Measure fresh detection-to-archive separately from pre-existing backlog and
  reconcile with an authenticated Mini App observation for detection-to-screen.
- Sector map staleness compares provider dates to the last completed regular
  New York session. Older values are hidden from the main map and breadth
  figures and remain readable in the source disclosure. Daily bars do not
  imply live exchange quotes. Compare a sample against the displayed provider.
- Track Record applies a hypothetical 20 basis point round-trip cost when
  recording a new evaluation. This is a scenario, not recorded fills.
  Supported instruments are compared with SPY or BTC-USD over identical
  first complete bar open and last complete bar close. Short comparisons
  reverse both directions. Missing benchmarks do not block the base result.
  Do not restate old evaluated results as if these fields had been measured.
  The confidence table compares recorded confidence with the directional hit
  rate. It does not show calibrated forecasts or evidence of portfolio returns.
- The opt-in pilot sits in Portfolio. PRODUCT_PILOT lines contain a namespaced
  pseudonym and a fixed event/response only. Deduplicate visits per participant
  per UTC day. Count visits and the last answer of participants between enrol
  and leave. Device opt-out takes effect immediately on that device. Treat
  willingness-to-pay responses as stated preference, not revenue. Do not mix
  pilot metrics with actual positions or portfolio valuation.

### Coverage of equity sessions

The Overview and News show the regular cash-equity sessions of NZX, JPX,
SGX, LSE and NYSE. Times are local to the device. The coverage list merges
session windows and excludes exchange breaks to show gaps over the next 24
hours. It excludes extended sessions, auctions and derivatives. Existing
Telegram opening notifications continue for JPX, LSE and NYSE.

SGX full days use continuous trading at 09:00–12:00 and 13:00–17:00
Singapore time. The 2026 and 2027 holiday and half-day overrides use the
[exchange's trading schedule](https://www.sgx.com/securities/trading) and
the Ministry of Manpower holiday calendars. Unverified years have no
SGX sessions. Other calendars use the pinned exchange-calendars package.
NZX sessions can open on the previous UTC date and must remain visible
through the regular close.
