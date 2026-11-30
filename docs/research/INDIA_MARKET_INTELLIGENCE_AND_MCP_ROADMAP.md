# StockOS AI — India-First Market Intelligence & MCP Enablement Plan

**Status:** Research baseline committed on a dedicated branch; implementation not yet started  
**Target:** Local-first StockOS AI, India-first (NSE/BSE), cloud-augmented, evidence-driven quantitative research  
**Safety posture:** PAPER / SHADOW by default. No claim or guarantee of profitable trading.

## 1. Executive direction

Evolve StockOS AI into a governed market-intelligence and quantitative decision platform, not an LLM that directly decides to buy or sell. Deterministic data pipelines, reproducible quantitative calculations, explicit portfolio/risk constraints and broker reconciliation remain authoritative. LLMs research, explain, compare hypotheses, orchestrate approved tools and challenge conclusions; they do not override risk controls.

The objective is to improve *measured* decision quality: net-of-cost expectancy, drawdown, calibration, stability across market regimes, execution quality and reproducibility. A profitable result is an empirical outcome to validate, never an assumed property of an agent.

## 2. Repository baseline inspected

Repository: https://github.com/PRATIK082/StockOS_AI  
Default branch at inspection: `main`; repository is public and connected GitHub permissions report push/admin access. This research is being isolated on `research/india-market-intelligence-foundation`.

Inspected current files:
- `README.md`: local-first Indian/US research and paper-trading platform; technical analysis, options, AI research, risk controls, multi-agent autopilot; PAPER default stated.
- `backend/pyproject.toml`: FastAPI, Pydantic, SQLAlchemy, asyncpg/SQLite, yfinance, pandas, SciPy, NumPy, feedparser, DuckDB, Agno, LiteLLM, MCP SDK and a vendored TradingAgents dependency. CLI entry point `stockos = app.cli:main`.
- `backend/app/core/config.py`: PAPER / REQUIRE_APPROVAL / LIVE_ENABLED modes; broker/data-source settings; default LLM provider Ollama; local Ollama/LM Studio/llama.cpp and OpenAI-compatible endpoint settings. The file also has a development JWT fallback secret and in-memory mutable daily-P&L state; production configuration must reject unsafe defaults.
- `backend/app/services/risk/risk_engine.py`: deterministic risk checks and sizing exist, but the inspected implementation assumes a simulated ₹100,000 account for capital sizing and delegates daily P&L mutation to settings. This is not yet a durable, account-aware risk ledger.
- `backend/app/services/autopilot/agents.py`: signal, option strategy, risk gate, execute and self-review agent roles exist. The inspected riskgate and execute functions instantiate PaperBroker directly; broker selection/routing is therefore not demonstrated end-to-end by the presence of broker adapter classes alone. The BUY stop calculation in the inspected riskgate uses entry × (1 + stop_loss_pct), which places a conventional long stop above entry when stop_loss_pct is positive; confirm intended sign convention and correct before enabling any execution path. The option leg selector uses nearest strike to spot, which is not a complete strategy selection or liquidity/risk model.
- Existing repo documentation says paper mode is the default. Treat this as a declared intent, not proof of all execution paths being safe.

This is a targeted source inspection, not a complete audit of every file, dependency, migration, UI route or runtime behavior. Phase 0 must build a complete inventory and run the test suite before broad refactoring.

## 3. Immediate priority: correctness before more agents

### P0 — safety and accounting
1. Create an immutable order-intent lifecycle: proposed → validated → approved (if required) → submitted → acknowledged → partially_filled/filled/rejected/cancelled/unknown → reconciled.
2. Add client-generated idempotency keys; retry must never duplicate an order.
3. Treat timeout-after-submit as UNKNOWN, reconcile with broker order book/trades before retrying.
4. Replace mutable process-local daily P&L with durable account/strategy/day risk ledger, timezone-aware Indian trading sessions, realised + unrealised P&L, charges, taxes and open-order exposure.
5. Correct quantity sizing: risk budget / (absolute stop distance × lot multiplier), then cap by available funds, broker margin, liquidity, lot size, tick size, max notional, portfolio concentration and instrument-specific constraints. Round down to valid lot sizes; no hardcoded account balance.
6. Validate stop direction (long stop < entry; short stop > entry), positive prices, quantity, instrument lot/tick size, stale quote age, spread, market session and corporate-action adjustments.
7. Make risk checks pure/read-only. Reserve exposure transactionally only after a valid intent; release on rejection/cancel/expiry. No hidden mutation during a check.
8. Enforce independent kill switch, daily loss, max drawdown, max exposure, per-symbol and sector concentration, max order rate, stale-data halt and broker-disconnect halt.
9. Secure production configuration: fail startup if JWT secret is default/weak; secrets via OS keyring or encrypted secret store; redact tokens; validate CORS, auth, rate limits and audit trail.
10. Add property-based, boundary, concurrency, replay and fault-injection tests. Live trading remains disabled until compliance and broker-specific certification are reviewed.

### P1 — data trust and lineage
- Every observation carries provider, instrument identifier, exchange, event timestamp, receive timestamp, timezone, interval, adjustment status, currency, units, quality flags, licence/usage scope and raw-payload hash.
- Normalize all timestamps to UTC internally while preserving exchange-local Asia/Kolkata session metadata.
- Never silently mix adjusted and unadjusted prices, delayed and real-time data, different contract expiries, or incompatible units.
- Build source precedence and conflict policy per dataset. Store raw immutable payloads plus normalized records and transformation version.
- Add freshness SLAs, gap/duplicate detection, outlier checks, sequence checks, cross-source divergence alerts and explicit UNKNOWN/STALE status.
- Cache by provider/instrument/interval/adjustment and respect provider rate limits and licence restrictions.
- Do not use undocumented NSE website endpoints as a production data entitlement. Obtain and comply with exchange/provider agreements for display, storage, derived works and redistribution.

## 4. India-first data coverage matrix

| Domain | Required coverage | Candidate authoritative/usable sources | Notes |
|---|---|---|---|
| Exchange instruments | NSE/BSE cash, indices, ETFs, futures/options, expiries, lot/tick changes, symbol mappings | Exchange-published files/circulars; broker instrument masters | Version masters by effective date; handle symbol changes and delistings |
| Real-time prices | LTP, OHLC, depth where licensed, trades, quote timestamps | Broker APIs; licensed NSE/BSE feeds | Broker entitlement and API limits vary |
| Historical bars | Intraday and daily OHLCV, corporate-action adjusted history | Broker historical APIs; licensed vendors; permitted public sources for research only | Track interval, adjustment and coverage gaps |
| Derivatives | Option chain, OI, OI change, IV, Greeks, futures basis, expiry calendar | Broker APIs and licensed exchange/vendor data | Validate OI units, lot multipliers, expiry and stale contracts |
| Company fundamentals | Income statement, balance sheet, cash flow, ratios, results | Company filings, BSE/NSE corporate announcements, licensed financial data | Preserve filing date vs period end; restatements |
| Corporate events | Results, dividends, splits, buybacks, pledges, board meetings, insider disclosures | Exchange filings and company investor relations | Event-time aware; avoid look-ahead bias |
| Ownership/flows | Shareholding patterns, bulk/block deals, FII/DII activity where officially published | Exchange disclosures and official reports | Daily/monthly cadence; not intraday signals |
| Macro | RBI rates/liquidity/FX, inflation, GDP, industrial output, government releases | RBI, MoSPI, Ministry/official statistical portals | Release calendar and revisions are essential |
| Global dependencies | US indices, Asia, DXY, USD/INR, crude, gold, rates, volatility | Licensed market data; official central bank/statistical sources | Use only legally available feeds and consistent timestamps |
| News/sentiment | Exchange news, company releases, trusted news, earnings transcripts where licensed | Official filings first; licensed news APIs | Deduplicate, classify source credibility and event impact |
| Alternative/derived | Breadth, sector rotation, correlation, relative strength, market regime | Computed from licensed/authorized source data | Document formula, universe and point-in-time constituents |

### India market context model
Represent NIFTY 50, NIFTY Bank, NIFTY Financial Services, NIFTY IT, NIFTY Auto, NIFTY Pharma, NIFTY FMCG, NIFTY Metal, NIFTY Energy, NIFTY Realty, Midcap/Smallcap indices, India VIX, breadth, advances/declines, sector relative strength, delivery/volume context where licensed, FII/DII flows, futures basis, options positioning, RBI/INR/crude and global risk proxies. Do not infer an official metric from a scraped approximation without labelling it.

## 5. Cross-asset and dependency intelligence

Build a point-in-time dependency graph, not a static list of correlations:
- Nodes: equities, indices, sectors, ETFs, futures, options, currencies, commodities, rates, macro series, events and companies.
- Edges: constituent-of, supplier/customer (only with evidence), sector-peer, price-correlation, lead/lag hypothesis, FX sensitivity, commodity sensitivity, rate sensitivity and event exposure.
- Every edge has evidence source, valid-time window, observation count, confidence, last recalculation and decay policy.
- Use rolling and regime-conditioned correlations, partial correlations, beta, cointegration tests where justified, lead/lag cross-correlation with multiple-testing controls, and event studies.
- Correlation is not causation. Do not turn a discovered relationship into a trade rule without out-of-sample validation.
- Include graph snapshots and feature versions in each prediction record to reproduce the exact context used.

## 6. Quantitative analysis capability catalogue

### Price/volume and market structure
- Multi-timeframe OHLCV; trend and range classification; swing structure; support/resistance zones; gaps; opening range; VWAP/anchored VWAP; volume profile where data permits.
- Volume/price confirmation, relative volume, delivery participation where licensed, breadth thrust, advance/decline, new highs/lows.
- Candlestick patterns only as features with measured conditional outcomes, never deterministic standalone signals.

### Indicator families
- Trend: SMA/EMA, MACD, ADX/DMI, Supertrend, Ichimoku.
- Momentum: RSI, Stochastic, ROC, CCI, Williams %R.
- Volatility: ATR, Bollinger/Keltner, realised volatility, Parkinson/Garman–Klass estimators where assumptions hold.
- Volume/flow: OBV, MFI, CMF, VWAP, relative volume.
- Statistical: z-score, rolling beta/correlation, drawdown, skew/kurtosis, Hurst/variance-ratio research with robust caveats.
- All indicator outputs need parameter/version metadata, warm-up handling, NaN handling and unit tests against known fixtures.

### Derivatives and options
- OI and OI change by strike/expiry, put-call ratios with definition, max-pain as descriptive only, IV rank/percentile with lookback definition, skew/smile/term structure, Greeks, gamma exposure only when inputs and assumptions are defensible.
- Futures basis, roll, participant positioning only from legitimate data.
- Strategy payoff, breakeven, max loss, margin, liquidity, spread, fill probability, expiry risk and scenario stress.
- Never select an option merely because it is nearest to spot. Include bid/ask, volume, OI, spread, IV, delta, theta, gamma, expiry and strategy objective.
- Model Indian contract lot sizes and exchange circular changes as effective-dated reference data.

### Fundamental and event analysis
- Quality, growth, profitability, leverage, cash conversion, valuation and sector-relative metrics.
- Use point-in-time filings and restatement-aware records to avoid look-ahead and survivorship bias.
- Earnings surprise, guidance, results calendar, corporate actions and event-risk windows.
- LLM summaries must cite filing/document IDs and exact dates; numerical facts come from structured data, not generated prose.

### Quant research and validation
- Baselines before complexity: buy/hold, benchmark, simple trend/momentum/mean-reversion and no-trade.
- Walk-forward and purged/embargoed time-series validation; point-in-time universe; survivorship and look-ahead controls.
- Transaction costs: brokerage, exchange charges, STT, GST, stamp duty, SEBI fees, slippage, spread, impact and applicable taxes/charges; version by date and instrument.
- Report CAGR only with drawdown, volatility, Sharpe/Sortino, Calmar, expectancy, profit factor, turnover, exposure, tail loss, win/loss distribution and capacity.
- Bootstrap confidence intervals, deflated Sharpe / multiple-testing awareness, regime splits and sensitivity analysis.
- Paper forward test and shadow mode before any live consideration.

## 7. Decision intelligence: agents with bounded responsibilities

| Role | Responsibilities | Must not do |
|---|---|---|
| Market Regime Analyst | Market state, volatility, breadth, macro context | Submit orders |
| Universe Scanner | Screen by liquidity, volatility, trend, fundamentals | Invent missing data |
| Technical Analyst | Multi-timeframe structure and indicator evidence | Claim indicator certainty |
| Fundamental Analyst | Filings, results, quality, valuation | Use future filings |
| Derivatives Analyst | Chain, Greeks, IV, OI and payoff scenarios | Treat max-pain/PCR as predictive truth |
| Cross-Asset Analyst | Sector/peer/global dependency graph | Treat correlation as causation |
| News/Event Analyst | Source credibility, event timeline and impact hypotheses | Treat unverified social posts as facts |
| Quant Researcher | Feature engineering, hypothesis, backtest and validation | Tune on final holdout |
| Bull / Bear Reviewers | Independently challenge thesis and alternatives | Coordinate to manufacture consensus |
| Portfolio Manager | Rank approved ideas under portfolio constraints | Override risk officer |
| Independent Risk Officer | Deterministic veto and limits | Be an LLM-only control |
| Execution Monitor | Submit only approved idempotent intents; reconcile | Retry unknown outcomes blindly |
| Model/Strategy Auditor | Drift, calibration, leakage, performance attribution | Self-approve deployment |

Agents exchange typed JSON contracts with provenance and confidence; no free-form agent message is an executable order. Require at least one independent counter-thesis and a deterministic decision record.

## 8. Local-first model and cloud routing

Current dependency stack already includes LiteLLM, Agno, MCP SDK, local runtime settings and OpenAI-compatible configuration. Reuse these; avoid adding duplicate orchestration frameworks without a benchmark.

Proposed routing:
- Local model: routine summaries, classification, tool planning, private journals and first-pass research.
- Stronger local model: multi-document synthesis, strategy critique and code/research tasks when VRAM allows.
- Cloud model: difficult long-context synthesis, independent critique or complex reasoning only when policy permits and cost is justified.
- Deterministic Python/SQL: indicators, portfolio math, risk, costs, backtests, Greeks and metrics.
- Every model response records provider/model/version, prompt-template version, tool calls, latency, token/cost estimate and validation outcome.
- Use structured output schemas, citations, constrained tool allowlists, timeouts, retries with idempotency, circuit breakers and model fallback.
- Do not send broker tokens, personal account data or sensitive holdings to cloud models. Redact and minimize context.

The user's stated workstation target is 16 GB RAM and NVIDIA 8–12 GB VRAM. Benchmark quantized models using actual latency, context length, memory, structured-output compliance and task accuracy; do not hardcode one model as universally best.

## 9. MCP strategy: add capabilities safely

MCP is a tool interface, not an automatic source of truth. Each server must pass provenance, licensing, security, stability, latency, rate-limit and test review. Run untrusted servers isolated with least privilege; pin versions and hashes; inspect tool schemas; disable shell/network/file access unless required. Treat tool output as untrusted data and defend against prompt injection.

### Candidate MCP / tool families to evaluate

| Candidate | Potential value | StockOS decision |
|---|---|---|
| Official broker APIs (Kite Connect, DhanHQ, Upstox, Angel One SmartAPI, FYERS) | India market data, account state, orders, positions | Prefer first-party SDK/API adapters behind StockOS interfaces. Keep order tools disabled until compliance and safety gates pass. |
| NSE/BSE licensed feeds/data | Authoritative exchange market data and corporate events | Commercial/licensing review; no undocumented endpoint dependency |
| AKTools / AKShare ecosystem MCP wrappers | Broad Asian market, macro and financial datasets | Evaluate for India dataset coverage, source provenance, legal terms and uptime; not automatically authoritative |
| FinanceToolkit (JerBouma) | Reproducible financial statement ratios and analytics | Evaluate as library/service for fundamental calculations; verify source coverage and license |
| AKQuant | Quant research/backtesting workflows | Evaluate as isolated research adapter; benchmark fills, costs and Indian instruments |
| TradingView MCP implementations | Screeners, chart/indicator research and alerts | Treat as optional convenience; verify official API/terms, data entitlement and endpoint stability |
| Financial Datasets / SEC EDGAR MCP | Structured US fundamentals and filings | Useful for global dependency coverage, not primary India filings |
| CCXT / exchange MCP | Crypto exchange data/trading | Optional separate asset-class adapter; not an NSE equity broker connector |
| Browser/search/research MCP | Official circulars, filings and documentation discovery | Read-only, domain allowlist, citation capture, no arbitrary web actions |
| PostgreSQL/DuckDB MCP | Query normalized local research store | Read-only by default, row/statement limits, no arbitrary DDL/DML |
| Filesystem/Git MCP | Local docs, strategy source and experiment artifacts | Workspace-scoped, read-only initially; writes require user approval |
| Observability MCP | Logs, metrics, traces and health checks | Read-only operational diagnostics |

Candidate discovery references (verify current maintenance, licence and security before adoption):
- https://github.com/LLMQuant/awesome-trading-agents
- https://github.com/georgezouq/awesome-ai-in-finance
- https://github.com/AIAnytime/Awesome-MCP-Servers
- https://github.com/akfamily/aktools
- https://github.com/AKQuant/AKQuant
- https://github.com/JerBouma/FinanceToolkit
- https://github.com/ccxt/ccxt
- https://github.com/modelcontextprotocol/servers

### StockOS MCP architecture
Create a local MCP gateway with:
1. Server registry: name, version, transport, owner, source URL, licence, hash, capabilities, risk tier and approval state.
2. Tool registry: JSON schema, read/write classification, data sensitivity, allowed agent roles, timeout, rate limit and audit policy.
3. Capability tiers: T0 static docs; T1 read-only public data; T2 authenticated read-only account/data; T3 paper side effects; T4 live broker side effects (disabled by default).
4. Per-agent allowlists; market researcher cannot access order placement, and execution monitor cannot alter strategy code.
5. User approval for credential linking and every privileged side effect; live broker calls must additionally pass deterministic risk policy.
6. Tool result envelopes with source, timestamp, licence scope, freshness, confidence and raw evidence references.
7. Sandbox each server, pin dependencies, monitor CVEs, redact secrets and maintain complete call audit logs.
8. Kill switch that disables all write-capable tools independently of LLM state.

## 10. Desktop product experience

Keep the existing Next.js/FastAPI architecture and improve the existing UI rather than introducing a second app. Proposed workspaces:
- Market Pulse: indices, breadth, sectors, India VIX, global context and source freshness.
- Stock Research: company profile, filings, peer map, fundamentals, multi-timeframe chart and evidence timeline.
- Quant Lab: feature explorer, strategy definitions, backtest/walk-forward, costs, robustness and experiment registry.
- Derivatives Lab: option chain, IV surface, Greeks, payoff, liquidity and expiry calendar.
- Agent Command Center: mission graph, agent evidence, tool calls, bull/bear challenge, approval queue and run replay.
- Portfolio & Risk: exposures, correlations, concentration, drawdown, scenario stress and risk limits.
- Prediction Ledger: timestamped forecasts, horizons, probability, calibration and realized outcomes.
- Paper Trading: order state machine, simulated fills, slippage model, reconciliation and kill switch.
- MCP & Data Control: provider health, source lineage, licences, tool permissions and audit logs.
- Model Control: local/cloud models, routing policies, benchmark results, latency and cost.

Each dashboard must show data timestamp, source, delayed/live status, missing fields and calculation version. Never label stale or delayed data as live.

## 11. Learning loop and prediction accountability

Persist every forecast before outcome is known:
- instrument/universe, direction or distribution, horizon, target/stop or expected-return distribution, probability, thesis, invalidation conditions, feature snapshot ID, data timestamps, model and strategy versions.
- Score directional predictions with proper scoring rules (Brier/log loss), calibration curves and horizon-specific metrics.
- Evaluate return forecasts with MAE/RMSE only as supplements; evaluate trading decisions net of costs and risk.
- Attribute performance by strategy, agent, feature family, market regime, sector, liquidity bucket and model version.
- Distinguish forecast correctness from trade profitability and execution quality.
- No online self-modification of live strategies. Candidate strategy changes go through experiment registry, reproducible backtest, walk-forward, paper forward test and explicit approval.
- Use a champion/challenger process and rollback. Retire strategies after predefined degradation criteria.

## 12. Implementation roadmap and exit gates

### Phase 0 — full repository audit (first)
- Inventory all files, APIs, routers, services, agents, schemas, migrations, tests, frontend pages, broker adapters, data providers, config and licences.
- Run baseline unit/integration tests, type checks, lint, dependency audit and frontend build.
- Trace every order path from UI/API/autopilot to broker adapter and persistence.
- Produce architecture diagrams, call graph, data-flow map, threat model and prioritized defects.
**Exit:** complete inventory and reproducible baseline; no speculative rewrite.

### Phase 1 — risk/execution safety
- Correct stop direction and sizing; durable risk ledger; idempotent order lifecycle; broker registry; reconciliation; kill switch; config hardening.
**Exit:** tests prove no duplicate order on retry, no trade with stale/missing quote, no bypass of risk veto, correct Indian lot/tick rounding and loss-limit enforcement.

### Phase 2 — India data foundation
- Instrument master and effective-dated contract metadata; provider adapters; canonical schema; quality/freshness/lineage; market calendar and corporate actions.
**Exit:** reproducible data replay and provider failover with explicit stale/unknown state.

### Phase 3 — Market/sector/dependency graph
- Index/sector breadth, peer groups, cross-asset features, event timelines and regime-conditioned relationships.
**Exit:** point-in-time feature snapshots with provenance and no look-ahead.

### Phase 4 — Quant research platform
- Indicator registry, options analytics, fundamentals, feature store, experiment registry, cost model and walk-forward backtester.
**Exit:** benchmark strategies and reports reproduce exactly from versioned inputs.

### Phase 5 — Agent intelligence and MCP gateway
- Typed agent contracts, independent bull/bear review, MCP registry, permission tiers, audit and local/cloud routing.
**Exit:** no agent can invoke a tool outside its allowlist; prompt injection tests cannot authorize writes.

### Phase 6 — Learning and paper autopilot
- Prediction ledger, calibration, attribution, drift monitoring, paper execution and strategy champion/challenger.
**Exit:** predefined paper-forward evidence threshold; no automatic promotion to live.

### Phase 7 — live-readiness review (separate approval)
- Broker and exchange requirements, SEBI/exchange circulars, API/static IP/registration requirements, security review, operational runbook, incident response and user consent.
**Exit:** independent compliance and safety approval. Until then live order tools remain disabled.

## 13. Compliance, data rights and operating constraints

- Review SEBI circular SEBI/HO/MIRSD/MIRSD-PoD/P/CIR/2025/0000013 (4 Feb 2025), subsequent SEBI circulars, exchange implementation standards and broker-specific requirements. The retail algo framework implementation date stated in the Sep 2025 SEBI extension is 1 Apr 2026; verify current exchange circulars and broker procedures before release.
- NSE's data usage policy governs access, usage, display, storage, redistribution and commercial use. Obtain the correct data entitlement; public website visibility is not a redistribution licence.
- Keep research, signal generation, decision support, paper trading and live order routing as separate permissioned modes.
- Do not market expected or simulated performance as guaranteed returns.
- Maintain audit trail, consent, disclosures, retention and security controls appropriate to deployment.

## 14. Engineering standards

- Architecture: ports/adapters, typed domain models, dependency inversion, explicit service boundaries.
- Data: immutable raw layer, normalized time-series store, DuckDB for local research, PostgreSQL for durable app state; evaluate TimescaleDB only if workload justifies.
- APIs: versioned FastAPI contracts, OpenAPI, Pydantic validation, idempotency and pagination.
- Async: bounded concurrency, circuit breakers, timeouts, backpressure and rate limits.
- Tests: pytest, property-based tests, contract tests, replay fixtures, deterministic simulation and frontend component/e2e tests.
- Quality: Ruff, mypy/pyright where practical, bandit, pip-audit, secret scanning, dependency pinning, SBOM and CI.
- Observability: structured logs, OpenTelemetry traces, metrics for freshness, provider errors, agent runs, tool calls, order state and risk rejections.
- Security: least privilege, local secret store, encrypted backups, threat modelling, prompt-injection boundaries and no secrets in prompts/logs.

## 15. Definition of done for each change

Every ticket must include:
1. Problem and user value.
2. Existing implementation and reuse assessment.
3. Source references and licence/security review for third-party dependencies.
4. Architecture/API/data contract changes.
5. Failure modes and risk impact.
6. Unit, integration, regression and security tests.
7. Metrics and observable acceptance criteria.
8. Documentation and migration/rollback plan.
9. Paper/shadow validation where relevant.
10. Separate approval before any live side effect.

## 16. Immediate next engineering tickets

| Priority | Ticket | Acceptance evidence |
|---|---|---|
| P0 | Full repository inventory and test baseline | Architecture map, complete file/module inventory, baseline CI output |
| P0 | Correct BUY/SELL stop direction and validate sizing math | Boundary/property tests; long stop below entry and short stop above entry |
| P0 | Replace in-memory daily P&L with durable ledger | Restart/concurrency/session-boundary tests |
| P0 | Trace and fix broker selection through all order paths | Contract test proving selected adapter is used in manual and autopilot flows |
| P0 | Idempotent order intent and unknown-state reconciliation | Simulated timeout/retry test proves no duplicate order |
| P0 | Fail-closed production settings | Startup rejects default JWT secret and unsafe live configuration |
| P1 | India instrument master and calendar | Effective-dated symbol/lot/tick/expiry fixtures |
| P1 | Provider lineage/freshness envelope | Stale, delayed, missing and conflicting data tests |
| P1 | India market pulse and sector breadth | Reproducible calculations with known fixtures |
| P1 | Prediction ledger | Forecasts persisted before outcomes; proper scoring tests |
| P2 | MCP gateway T0/T1 read-only | Tool registry, sandbox and permission tests |
| P2 | Quant experiment registry and walk-forward | Reproducible backtest and no-leakage tests |

## 17. Research references and discovery starting points

### Official / primary
- NSE data usage policy: https://www.nseindia.com/static/market-data/nse-data-policy
- NSE algorithmic trading / decision-support information: https://www.nseindia.com/static/trade/platform-services-non-neat-decision-support-tools-algorithm-trading
- SEBI Feb 2025 retail algo circular: https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html
- SEBI Sep 2025 implementation timeline circular: https://www.sebi.gov.in/sebi_data/attachdocs/sep-2025/1759232056254.pdf
- OpenAI MCP tools documentation: https://developers.openai.com/api/docs/guides/tools-connectors-mcp
- OpenAI Agents API MCP connections: https://developers.openai.com/api/docs/guides/agents-api/tools/mcp
- Model Context Protocol specification: https://modelcontextprotocol.io/specification

### Ecosystem discovery (not endorsements)
- Awesome Trading Agents: https://github.com/LLMQuant/awesome-trading-agents
- Awesome AI in Finance: https://github.com/georgezouq/awesome-ai-in-finance
- Awesome MCP Servers: https://github.com/AIAnytime/Awesome-MCP-Servers
- AKTools: https://github.com/akfamily/aktools
- AKQuant: https://github.com/AKQuant/AKQuant
- FinanceToolkit: https://github.com/JerBouma/FinanceToolkit
- CCXT: https://github.com/ccxt/ccxt
- MCP reference servers: https://github.com/modelcontextprotocol/servers

For every candidate, re-check current maintenance, exact licence, transitive dependencies, security advisories, tool permissions, source provenance, commercial terms and Indian-market coverage before adoption.

---

**Current result:** research baseline and prioritized implementation plan only. No broker has been connected, no external MCP server has been installed, no live trading has been enabled, and no performance/profit claim has been made.
