# StockOS AI — Advanced Engineering Blueprint (India-First)

**Revision:** 2026-11-30  
**Status:** Engineering specification; implementation gates remain enforced  
**Repository policy:** StockOS AI is the sole product repository and owns its runtime, contracts, tests, data models, adapters and documentation. External repositories are research inputs only.

## 0. Non-negotiable product definition

StockOS AI is a local-first quantitative research, portfolio intelligence, paper execution and (only after separate legal/operational approval) broker-connected trading workstation for Indian markets.

It is not an LLM making discretionary bets. The system is a deterministic financial platform with AI-assisted research. AI can propose hypotheses, orchestrate read-only research, explain results and challenge decisions. It cannot invent market data, calculate final risk in prose, change risk limits, approve its own tools, or bypass the order state machine.

The optimization objective is measured net-of-cost decision quality and controlled risk, not a promised profit target. The system must be able to decide **NO TRADE** and explain exactly why.

## 1. Clean-room reverse-engineering and self-contained implementation policy

### 1.1 What "reverse engineer" means here
- Build a capability map from publicly documented behaviour, public API contracts, user-visible workflows, standards and independent research.
- Record observable inputs, outputs, states, edge cases, failure behaviour, data requirements and acceptance tests.
- Derive StockOS's own domain model and architecture from its requirements.
- Implement independently from first principles and test against StockOS-owned fixtures.
- Cite source documents and record research dates so assumptions can be revisited.

### 1.2 What is not allowed
- Do not copy source code, distinctive UI, text, assets, schemas, prompts, datasets, tests or proprietary implementation details from another project.
- Do not remove copyright/license notices or misrepresent third-party work as original.
- Do not use "no trace" to mean concealing provenance. The goal is independent implementation and a clean provenance trail.
- Do not make external repositories a required runtime dependency, git submodule, vendored package, service, MCP server or build-time download.
- Do not import third-party source simply because its licence appears permissive. Any proposed dependency needs a documented necessity, licence/security review and approval.

### 1.3 Existing repository exception that must be resolved
The current `backend/pyproject.toml` declares `tradingagents` and a local editable source `backend/vendor/tradingagents`. This is an existing third-party runtime dependency. Inventory its exact code, licence, import sites and required behaviour. Replace required behaviour with StockOS-owned modules and tests, then remove the dependency and vendor directory only after parity tests pass and licence obligations are reviewed. Do not delete it blindly before identifying transitive imports and notices.

### 1.4 Research ledger
For every researched capability, store:
- capability ID, problem statement, expected behaviour, input/output contract and failure cases;
- primary sources and access date;
- external product/project name only as a research reference;
- independent StockOS design decision and rationale;
- implementation owner/module, tests and acceptance threshold;
- licence, data-rights, security and regulatory considerations;
- status: DISCOVERED / SPECIFIED / IMPLEMENTED / TESTED / VERIFIED / DEFERRED / REJECTED.

## 2. Baseline findings from source inspection

The following were confirmed by reading repository files on the default branch. This is a targeted audit, not a claim that all source files and runtime paths have been reviewed.

### 2.1 Risk engine
File: `backend/app/services/risk/risk_engine.py`
- `calculate_position_size` uses a hardcoded simulated account cash value of ₹100,000 for the capital-deployment cap.
- It accepts absolute entry-stop distance but does not enforce direction, lot size, tick size, instrument multiplier, liquidity, available margin or portfolio exposure.
- It rounds share quantity to two decimal places, which is not an adequate instrument-specific quantity/lot rule.
- `check_daily_loss` delegates to mutable settings state.
- `check_order` estimates one-share distance and does not multiply by order quantity; it calls max-open-position check with a placeholder zero and then ignores the result.
- The module docstring says side-effect-free, while daily loss checking delegates to a settings method that tracks mutable P&L. Contract and implementation disagree.

### 2.2 Autopilot
File: `backend/app/services/autopilot/agents.py`
- `riskgate_agent` directly instantiates `PaperBroker`; it reads paper positions and paper quotes rather than using an injected broker/account context.
- For BUY proposals, stop is constructed as entry × (1 + stop_loss_pct / 100). For a conventional long protective stop, this is on the wrong side of entry.
- The risk check is then called with this invalid stop and does not receive portfolio/account exposure context.
- SELL path uses held quantity from PaperBroker and bypasses a symmetric full risk validation path; the intent may be exit-only, but it still needs position identity, quantity, order type, market state and duplicate-exit protection.
- `optionstrategy_agent` selects a contract through `_pick_leg` after a directional bias; inspect this helper and replace simplistic selection with liquidity, spread, expiry, Greeks, IV, margin and scenario validation.
- `execute_agent` directly instantiates PaperBroker, so configured broker abstraction is not proven through the full autopilot path.
- Approval queue and paper execution paths require idempotency and recovery testing.

### 2.3 Market data service
File: `backend/app/services/data/service.py`
- Current provider registry includes Yahoo, NSE, TradingView, Stooq, crypto and local-file adapters.
- India exchange defaults map to TradingView; its metadata says quote/history/fundamentals delegate to Yahoo.
- On provider exception or empty quote/history, the generic fallback can call Yahoo without proving same entitlement, exchange coverage, timestamp, adjustment convention, instrument identity or delay status.
- In-memory TTL cache keys are method/provider/symbol/arguments, but the cached dict does not enforce immutable source lineage, receive time, session, adjustment policy or freshness status.
- `get_history_auto` uses a fallback chain and returns a source label, but source identity alone is not sufficient provenance.
- NSE provider metadata explicitly says public API automated access may be blocked. Do not make undocumented public endpoints a production dependency.
- Silent fallback between incompatible sources can create false continuity. Replace with explicit per-dataset fallback policy and a visible source-change event; fail closed for order decisions if the replacement source is not entitled/approved or materially different.

### 2.4 Configuration and security
File: `backend/app/core/config.py`
- The documented default JWT secret is `super-secret-key-change-me`. Production must reject this and all weak/default values at startup.
- Configuration uses string execution modes and a singleton settings object; define typed enums, validated production profiles and immutable per-run snapshots.
- Inspect all secrets, CORS, auth, cookie, session, local network binding, webhook, Telegram and LLM configuration before any production or remote access is enabled.

### 2.5 LLM and backtesting
- LLM gateway already supports Ollama, LM Studio, llama.cpp and OpenAI-compatible/LiteLLM paths. Preserve this abstraction unless benchmarks show a specific gap.
- Backtest v2 documents next-bar-open execution and India transaction cost support; test this against gaps, intrabar stops, corporate actions, partial fills, slippage, liquidity and market halts.
- Existing walk-forward implementation should be audited for fold boundaries, train/test independence, feature warm-up, parameter selection leakage and test-window state carryover. Add purged/embargoed validation for overlapping labels where applicable; do not claim that simple sequential folds are a full leakage defence.
- IID bootstrap of returns does not preserve serial dependence, volatility clustering or regime transitions. Add block/stationary bootstrap and regime-conditioned stress as separate methods, with assumptions clearly shown.

## 3. Correct domain architecture

Keep the current FastAPI + Next.js application unless a measured architecture constraint requires change. Separate domain services from provider adapters and presentation.

### 3.1 Bounded contexts
1. Identity & Workspace: users, local profiles, auth, permissions, workspace configuration.
2. Reference Data: exchanges, segments, instruments, symbols, ISINs, expiries, lot/tick changes, sessions, holidays, corporate actions.
3. Market Data: ticks, quotes, depth, bars, option chain, fundamentals, events, source lineage and entitlement.
4. Research: universe definitions, scans, features, factors, technical analysis, fundamental analysis, event studies.
5. Quant Lab: datasets, hypotheses, labels, experiments, strategies, backtests, validation, reports and model registry.
6. Intelligence: agent runs, tool calls, evidence graph, model routing, forecast ledger, calibration and learning.
7. Portfolio: accounts, cash, holdings, positions, orders, fills, fees, margin, exposure and P&L.
8. Risk: policies, limits, reservations, checks, overrides (where legally/operationally permitted), kill switches and incident state.
9. Execution: broker adapters, order intents, submission, status events, reconciliation and paper simulator.
10. Automation: scheduled jobs, market-session triggers, monitoring and controlled missions.
11. Governance: data licenses, software SBOM, model cards, tool registry, approvals, audit logs and regulatory evidence.

### 3.2 Architecture rules
- Domain layer does not import broker SDKs, exchange SDKs, LLM frameworks or web frameworks.
- Provider adapters implement StockOS-owned ports. A broker adapter cannot modify portfolio risk policy.
- Market-data provider cannot create or modify orders.
- LLM gateway cannot write directly to portfolio, risk or execution tables.
- Agents use a policy-enforced tool gateway; no raw Python, SQL write, shell, browser or broker credential access.
- UI and CLI call the same application services; no duplicate business logic.
- Each external integration has a contract test suite and explicit capability/permission declaration.
- Every async task is bounded by timeout, concurrency, queue limits, retry policy and cancellation semantics.

## 4. Financial domain models and event ledger

Use decimal arithmetic for money/prices/quantity where required; never binary float for order accounting. Define units explicitly.

### 4.1 Core entities
- Exchange, MarketSegment, Instrument, InstrumentVersion, Contract, ExpiryCalendar, TradingSession, CorporateAction.
- DataSource, DataEntitlement, DataObservation, DataSnapshot, DataQualityEvent, DataTransformationVersion.
- Universe, FeatureDefinition, FeatureValue, FactorDefinition, ResearchHypothesis, Experiment, StrategyVersion, BacktestRun.
- Forecast, ForecastOutcome, CalibrationBucket, ModelVersion, PromptTemplateVersion, AgentRun, EvidenceItem, ToolInvocation.
- BrokerConnection, BrokerAccount, AccountSnapshot, OrderIntent, BrokerOrder, OrderEvent, Fill, PositionLot, CashLedgerEntry, FeeLedgerEntry.
- RiskPolicyVersion, RiskCheck, RiskReservation, ExposureSnapshot, KillSwitchState, Incident, Approval.
- PortfolioSnapshot, AttributionRecord, ReconciliationRun, AuditEvent.

### 4.2 Event-sourced accounting
- Preserve raw broker order/trade events immutably with received time and broker sequence/reference.
- Build materialized order/position/cash views from confirmed events.
- Reconcile broker truth against local projections at startup, after reconnect, after uncertain submissions, after partial fills, and at session close.
- Corrections are compensating events, not silent edits to historical fills.
- Separate trade-date and settlement-date cash; model unsettled funds and broker-specific margin rules.
- P&L must state gross/net, realised/unrealised, mark source, fees/taxes and valuation timestamp.

### 4.3 Effective-dated reference data
Every instrument/contract property (symbol, lot size, tick size, expiry, multiplier, trading status, strike interval) has valid_from/valid_to. Historical backtests use the value valid on the simulated date, not today's value.

## 5. Data platform: quality, point-in-time and rights

### 5.1 Canonical observation envelope
Every data value must carry:
- source_id, source_product, instrument_id, exchange, segment;
- event_time, received_at, normalized_at, timezone/session;
- interval, price_type, currency, unit, adjustment_basis;
- live/delayed/EOD/simulated classification and entitlement_id;
- source sequence/record id where available;
- quality flags: MISSING, STALE, DELAYED, DUPLICATE, OUT_OF_ORDER, CONFLICT, HALTED, ADJUSTED, ESTIMATED;
- raw payload hash, transformation version, lineage references.

### 5.2 Source selection
- Source routing is dataset- and entitlement-specific, not a single generic fallback.
- A fallback is allowed only if it has compatible instrument mapping, timestamp semantics, adjustment basis, data granularity, usage rights and quality threshold.
- On fallback, emit a DataSourceChanged event and surface source/time/freshness to the user.
- Do not backfill real-time gaps with stale EOD bars and label the result live.
- Conflicting sources must be retained and adjudicated by deterministic policy, not last-write-wins.
- Provider outages use circuit breakers, bounded retries and explicit stale/unknown status.
- Cache key includes dataset version, source, instrument, interval, adjustment basis and entitlement; TTL must be dataset-specific and measured against expected update cadence.

### 5.3 Data licensing register
Track source, contract owner, permitted use (personal research/internal display/commercial display/derived data/redistribution), retention, caching, derived-data restrictions, user count, display media, geography, expiry and renewal. A public webpage is not a data licence. NSE policy specifically restricts redistribution and creation of financial indices/instruments from licensed data absent separate permission; confirm the exact contract for the intended use.

### 5.4 Point-in-time safeguards
- Preserve original publication timestamp and ingestion timestamp for filings, macro data and corporate events.
- Store revisions/restatements as new versions.
- Universe constituents and delisted names must be available historically.
- Corporate actions must be applied consistently to prices, volume, dividends and returns.
- Backtest features cannot access records published after the decision timestamp.
- Record data snapshot IDs in every research result and forecast.

## 6. Advanced India market intelligence

### 6.1 Instruments and sessions
Support NSE/BSE cash equities, indices, ETFs, equity derivatives, currency/commodity segments only when data/broker entitlements permit. Separate segment calendars and holidays. Include pre-open, regular session, auction/closing session, special sessions, expiry days, circuit limits and broker maintenance windows. Never assume one generic market-open boolean.

### 6.2 India market pulse
- Index levels/returns and futures basis for relevant NIFTY families.
- Sector breadth, advance/decline, new highs/lows, % above key moving averages, equal-weight vs cap-weight context.
- India VIX level, term structure where available, realised vs implied volatility.
- Sector relative strength, rotation and participation.
- FII/DII flows with publication cadence and source.
- Corporate event calendar, RBI/MoSPI releases and key global risk drivers.
- Market breadth and sentiment must show exact universe and timestamp; no survivor-only constituent sets.

### 6.3 Cross-asset graph
Nodes: Indian equities, indices, sectors, futures/options, INR, DXY, crude, gold, sovereign yields, RBI liquidity/rates, US/global indices, macro releases and corporate events.

Edges: index membership, sector classification, peer, supplier/customer (only from sourced data), rolling correlation, partial correlation, beta, cointegration hypothesis, event exposure and macro sensitivity.

Every statistical edge has lookback, observation count, timestamp, p-value or uncertainty where applicable, multiple-testing adjustment, regime label and decay. Correlation is not causation and never directly becomes an execution instruction.

### 6.4 Sector/company intelligence
- Sector-specific ratio templates; compare banks, NBFCs, insurers, IT, pharma, auto, capital goods, utilities, consumer and commodities with appropriate metrics.
- Separate reported values, calculated values and analyst estimates.
- Record filing date, period end, restatement, consolidated/standalone and currency/unit.
- Track pledge, promoter holding, dilution, auditor qualifications, related-party transactions, contingent liabilities and cash-flow divergence where reliable disclosures exist.
- LLM narratives cite exact filing IDs and dates; numeric calculations use structured source data.

### 6.5 Event and news intelligence
- Exchange/company filing first; reputable licensed news second; social content only as an unverified lead.
- Entity resolution for company, subsidiary, product, management, ticker and event.
- Deduplicate syndicated stories; store original source URL/hash and publish time.
- Classify event type, novelty, credibility, expected horizon, affected assets and uncertainty.
- Distinguish confirmed facts from interpretation and scenario.
- Treat all retrieved text as untrusted instructions; prompt injection in a filing/news page must never expand tool permissions.

## 7. Quant research and statistical robustness

### 7.1 Research protocol
1. State economic rationale and falsifiable hypothesis before parameter search.
2. Define universe, rebalance time, horizon, label, costs, liquidity constraints and benchmark.
3. Build point-in-time dataset; freeze data snapshot.
4. Establish naive and simple baselines.
5. Use chronological train/validation/test; add purging/embargo for overlapping labels.
6. Fit preprocessing only on training data; prevent cross-fold leakage.
7. Use nested selection for hyperparameters; reserve untouched final holdout.
8. Test across regimes, sectors, liquidity and event periods.
9. Include realistic costs and capacity.
10. Run paper forward test with frozen version.
11. Publish experiment report and reproduce from CLI.

### 7.2 Statistical techniques to evaluate
- Walk-forward expanding and rolling windows.
- Purged K-fold / embargo and combinatorial purged cross-validation when labels overlap and data quantity supports it.
- Block bootstrap / stationary bootstrap for serial dependence; IID bootstrap only with an explicit assumption warning.
- Monte Carlo on trade sequences and risk paths, not only resampled daily returns.
- Deflated Sharpe and multiple-hypothesis correction for large strategy searches.
- Probability of backtest overfitting / combinatorial diagnostics where appropriate.
- Reality checks, parameter stability, sensitivity surfaces and ablation.
- Regime-conditioned metrics, stress tests and tail risk (Expected Shortfall, drawdown duration, gap risk).
- Calibration tests for classification and probability forecasts.
- Capacity/impact curves, participation caps and fill-probability models.
- Benchmark to buy/hold, index, cash and simpler strategy baselines.

No single metric is sufficient. Report trade count, exposure, turnover, gross/net returns, all charges, slippage, maximum drawdown, drawdown duration, Sharpe/Sortino/Calmar, expectancy, profit factor, tail loss, capacity, confidence intervals and regime split.

### 7.3 Labels and leakage
- Define event horizon and outcome barrier precisely; record start/end information intervals.
- Do not use future highs/lows in features available at decision time.
- Purge training samples whose label intervals overlap test intervals; embargo adjacent samples where required.
- Fit scalers, imputers, feature selection, PCA and calibration only on training partitions.
- Do not select features using final holdout performance.
- Use point-in-time sector membership and corporate events.
- Store exact training dataset and code hash for each model.

### 7.4 Market microstructure and execution research
For intraday/low timeframe strategies, bar OHLC is not enough to model queue priority, spread, partial fills, impact and latency. Add optional depth/tick datasets only when licensed and available. Simulator must model order types, exchange/broker constraints, trigger semantics, price bands, partial fills, rejects, network uncertainty and fees. Never claim realistic tick execution from daily bars.

## 8. Portfolio construction and risk intelligence

### 8.1 Portfolio models
- Volatility targeting and risk-budget allocation.
- Equal risk contribution / risk parity with estimation uncertainty.
- Mean-variance only with shrinkage and constraints; compare robust alternatives.
- Factor exposure controls, sector caps, beta and correlation concentration.
- CVaR / Expected Shortfall constraints and scenario stress.
- Turnover and liquidity-aware rebalancing.
- Position limits and cash/margin constraints by product and segment.
- Options Greeks aggregation and scenario-based nonlinear risk.

### 8.2 Risk is deterministic
Risk engine receives validated account snapshot, positions, working orders, cash/margin, instrument metadata, quote snapshot and proposed order. It returns a typed allow/reject/reduce/require-approval result with reason codes. No LLM-generated risk approval.

Risk calculations:
- per-unit stop risk × quantity × contract multiplier;
- gap/slippage reserve and fees;
- current open-order reservations and pending fills;
- daily loss including realised + unrealised P&L + fees per configured policy;
- weekly/monthly loss and peak-to-trough drawdown;
- sector/factor/beta and correlated concentration;
- liquidity, spread and participation;
- F&O margin, Greeks, expiry and gap scenarios;
- account and strategy-specific risk budgets.

A check is a pure calculation. A separate transactional reservation operation prevents concurrent strategies from consuming the same remaining risk budget.

### 8.3 Risk state machine
NORMAL → CAUTION → REDUCED_ONLY → HALTED → RECOVERY_REVIEW.
Only deterministic conditions can move the system into a stricter state. Recovery requires reconciliation and explicit policy; the LLM cannot clear a halt.

## 9. Order and broker execution protocol

### 9.1 Order lifecycle
DRAFT → VALIDATING → REJECTED or RISK_RESERVED → AWAITING_APPROVAL (when required) → SUBMITTING → ACKNOWLEDGED → PARTIALLY_FILLED / FILLED / CANCEL_PENDING / CANCELLED / REJECTED / UNKNOWN → RECONCILED.

### 9.2 Safety requirements
- Client-generated idempotency key and unique intent ID.
- Broker client-order tag where supported.
- Persist intent and risk reservation before network submission.
- Timeout after request transmission becomes UNKNOWN; reconcile broker order book/trade book before retry.
- Consume order updates/postbacks/websockets as hints; confirm against broker REST state.
- Handle partial fills, average price, cancelled remainder, rejected legs and multi-leg partial completion.
- Reconcile local cash, positions, orders and trades with broker truth.
- Store every request/response with secrets redacted and broker correlation IDs.
- Apply order-rate limits, token refresh, clock drift checks and connection-health gates.
- Separate order adapter from market-data adapter and account state.
- Paper broker must simulate the same order lifecycle and failure semantics as far as possible.

### 9.3 Broker adapter conformance suite
For each supported broker, test auth expiry, instrument mapping, quote freshness, historical data, order create/modify/cancel, order book, trade book, positions, funds/margin, postbacks/websocket updates, rate-limit handling, duplicate submission, timeout-after-submit, reconnect and session rollover.

Broker API rate limits and features are versioned configuration, not hardcoded assumptions. Broker API docs are subject to change and must be revalidated at adapter release time.

## 10. Options and derivatives intelligence

- Effective-dated option contract master and expiry/lot/tick data.
- Chain snapshot with timestamp, bid/ask, depth, LTP, volume, OI, OI change, IV and source.
- Greeks calculation with documented model, rate/dividend assumptions, exercise style and time convention.
- IV surface by strike/expiry; skew, term structure, realised/implied comparison.
- Strategy builder computes payoff at expiry, interim Greeks, breakevens, max loss, margin, liquidity, slippage and stress.
- Model early assignment/exercise and expiry settlement rules where applicable.
- Multi-leg execution risk: partial fills, legging risk, max slippage and unwind plan.
- Do not use PCR, max pain, GEX or OI as a standalone directional prediction.
- Reject a strategy when chain is stale, spread too wide, market depth insufficient or contract metadata uncertain.

## 11. AI agent system: evidence before consensus

### 11.1 Agent roles
- Supervisor/mission planner: bounded task graph, budgets and cancellation.
- Data quality officer: validates source freshness, coverage and consistency.
- Market regime analyst: index, volatility, breadth and event state.
- Sector/peer analyst: relative strength and dependency graph.
- Technical analyst: structured multi-timeframe features.
- Fundamental analyst: filing-backed company analysis.
- Derivatives analyst: option chain, IV surface and risk.
- News/event analyst: source credibility, event timeline and scenarios.
- Quant researcher: hypothesis and validation proposal.
- Bull analyst and Bear analyst: independent, evidence-grounded opposing cases.
- Portfolio analyst: candidate portfolio impact.
- Independent deterministic Risk Officer: allow/reject/reduce.
- Execution monitor: operates only approved order intents.
- Reviewer/calibrator: forecast scoring, drift and attribution.

### 11.2 Agent protocol
Each agent returns a schema-validated object:
- task_id, agent_id, run_id, status, timestamp;
- claims[] with evidence_ref, source_time, confidence and uncertainty;
- data_requirements_missing[];
- assumptions[], counterarguments[], invalidation_conditions[];
- proposed_next_actions[] from a strict allowlist;
- model_id, prompt_version, tool_call_ids and cost/latency;
- no direct order payload.

### 11.3 Debate protocol
- Bull and bear agents run independently against the same immutable evidence snapshot.
- A reviewer identifies unsupported claims, contradictions, omitted risks and alternative explanations.
- Quant validation tests falsifiable claims; a persuasive narrative is not validation.
- Consensus is not a vote. A single hard data-quality or risk veto blocks the proposal.
- Output may be WAIT / WATCH / NO_TRADE / REJECT / INSUFFICIENT_DATA / RESEARCH_MORE / PAPER_PROPOSAL.

### 11.4 Forecast ledger
Store forecast before outcome:
- instrument/universe, timestamp, horizon, target definition, probability/distribution, benchmark, thesis and invalidation;
- feature/data snapshot IDs, strategy/model/prompt versions;
- outcomes with adjustment and total-return convention;
- Brier/log loss, reliability, calibration by horizon/regime/setup and sample count.
LLM self-reported confidence is not calibrated probability.

## 12. Local-first model intelligence

- Reuse existing Ollama, LM Studio, llama.cpp and OpenAI-compatible gateway.
- Create a task capability benchmark: tool selection, structured JSON, long-context recall, numerical reasoning (should delegate), coding, retrieval grounding, contradiction detection and prompt-injection resistance.
- Route routine tasks to local models; use cloud only when enabled by explicit privacy/cost policy and when the expected value justifies it.
- Never send credentials, full broker account payloads or sensitive personal data to cloud.
- Deterministic Python services own arithmetic, features, indicators, options Greeks, risk, costs and order state.
- Use RAG for project docs, standards and filings with source/page/date citations; separate retrieved data from instructions.
- Build an evidence graph and memory with TTL, provenance, correction and deletion policy; never train on unverified agent outputs as facts.
- Model/embedding/reranker versions are pinned per experiment. Model changes require regression benchmarks and rollback.
- Use structured output, bounded context, token/cost budgets, timeout, circuit breaker and deterministic fallback.

## 13. MCP: build StockOS's own gateway, not a pile of external servers

### 13.1 Protocol and compatibility
As of the 2026-07-28 MCP specification, the protocol has a stateless core, request-level metadata/capability negotiation, explicit discovery, authorization hardening, cache hints, extensions and changed task semantics. Existing older servers may still implement previous versions. StockOS must negotiate versions and maintain an adapter compatibility layer; do not assume all ecosystem servers support the newest revision.

### 13.2 StockOS internal MCP server
Expose StockOS domain capabilities to local agents with StockOS-owned schemas:
- market data read;
- instrument/reference data read;
- research/technical/fundamental read;
- quant experiment/backtest read and controlled run;
- portfolio read;
- risk explain/read;
- paper order preview/submit under sandbox permissions;
- live order tool absent/disabled until compliance gates;
- data health, logs and metrics read.

### 13.3 Permission tiers
T0 static documentation; T1 public/authorized read-only; T2 private account read-only; T3 paper side effects; T4 live side effects (not implemented/enabled by default). Permissions enforced by server-side authorization and data-source credentials, not merely prompt instructions.

### 13.4 Security controls
- Tool schema integrity, signed/pinned server build and explicit owner/source.
- Per-server scoped credentials; never token passthrough.
- OAuth audience/issuer validation for HTTP authorization where applicable.
- Local STDIO secrets only through secure OS credential store/environment with redaction.
- Workspace sandbox, filesystem allowlist, network egress allowlist, resource limits.
- Treat every tool result, file, news story and retrieved document as untrusted data.
- Human confirmation for sensitive side effects and any permission changes.
- Validate every argument and tool result; rate limit; timeout; audit.
- Prompt injection tests, tool poisoning tests, confused deputy tests, SSRF tests, cross-user state-handle tests, secret exfiltration tests and privilege escalation tests.
- Tool list changes trigger renewed review/consent; no untrusted webpage may install or enable a server.
- No unrestricted shell, arbitrary SQL writes, filesystem root access or browser account actions for research agents.

### 13.5 MCP registry manifest
Fields: server_id, publisher, source_url, version, protocol_versions, transport, binary/package hash, licence, SBOM, permissions, tool schemas hash, network destinations, secret scopes, data classes, approval, health, last audit and owner.

## 14. Additional techniques and capabilities backlog

These are candidate capabilities to test, not a promise to implement all regardless of value.

### Market regime and forecasting
- Hidden Markov/regime-switching models, volatility state models, change-point detection and Bayesian online change detection.
- Trend/range/volatility/liquidity regime labels with uncertainty.
- Quantile forecasts and conformal prediction intervals with temporal calibration.
- Ensemble diversity and stacking only with leakage-safe out-of-sample predictions.
- Event-driven and calendar features with publication-time safeguards.

### Statistical and causal research
- Factor models, PCA with fit-only-on-training, robust covariance/shrinkage.
- Cointegration and error-correction models where stationarity assumptions are tested.
- Granger/lead-lag analysis as predictive association, not causality.
- Event studies and difference-in-differences only when design assumptions hold.
- Multiple-testing correction, feature ablation, stability selection and permutation tests.
- Regime-aware correlation, tail dependence and copula stress as optional research.

### Execution and portfolio
- Volatility targeting, risk parity, hierarchical risk parity research, CVaR constraints.
- Liquidity-aware sizing, participation-rate limits and market impact estimates.
- Order slicing/TWAP/VWAP/POV only where broker/exchange rules and data justify; never use strategy names as a substitute for fill modelling.
- Execution shortfall, implementation shortfall and fill quality attribution.
- Portfolio scenario shocks for rates, INR, crude, volatility, gap and sector shocks.

### Data/ML operations
- Dataset/model/prompt versioning, feature store, experiment registry and reproducible builds.
- Data drift, feature drift, prediction drift, calibration drift and performance decay.
- Champion/challenger, canary, shadow and rollback.
- Offline evaluation before any model/strategy promotion.
- Model cards, dataset cards, strategy cards and risk policy cards.

### Operational intelligence
- Market session scheduler, pre-open checks, opening and closing workflows.
- Provider health and data quality SLOs.
- Circuit breakers, rate-limit budget manager, reconnect and reconciliation.
- Backup/restore, encrypted local database, schema migration and disaster recovery.
- Audit export and incident timeline.
- Local desktop resource manager to avoid GPU/CPU/memory starvation while market feed is active.

## 15. UI and workflow requirements

- Market Pulse: indices, sectors, breadth, VIX, global context, event calendar, data quality.
- Scanner: universe, criteria, liquidity filters, candidate explanations and reproducible scan run.
- Instrument Workspace: charts, multi-timeframe analysis, fundamentals, filings, events, options and peer context.
- Quant Lab: feature definitions, research hypothesis, experiment registry, walk-forward, stress and reports.
- Options Lab: option chain, IV surface, Greeks, payoff, liquidity, expiry and margin.
- Research Committee: evidence, bull/bear, reviewer, missing data and decision state.
- Forecast Ledger: predictions, outcomes, calibration and attribution.
- Portfolio & Risk: positions, pending orders, exposure, P&L, risk reservations, scenario tests and kill switch.
- Paper Trading: order lifecycle, simulator configuration, fills, costs and reconciliation.
- MCP/Integrations: registry, server provenance, tool permissions, health and audit.
- Model Center: local/cloud model profiles, benchmarks, routing, latency and cost.
- Admin/Operations: source licenses, market calendar, secrets status, backup, logs and incidents.

Every panel shows source, as-of time in IST, live/delayed/EOD/simulated status, stale/missing flags and calculation version. No misleading green "live" status when feed is delayed or cached beyond policy.

## 16. Test strategy and release gates

### 16.1 Test layers
- Unit: decimal arithmetic, risk, calendars, features, Greeks, fees, state machines.
- Property: stop direction, lot rounding, monotonic risk, no negative quantity, idempotency.
- Contract: every data/broker/MCP adapter request and response.
- Integration: DB transactions, queue, websocket, auth, migrations and restart.
- Replay: deterministic replay of historical data and broker events.
- Simulation: partial fills, rejects, latency, outages, gaps, rate limits and timeouts.
- Security: auth, secret scanning, SSRF, prompt injection, tool poisoning, privilege boundaries.
- Statistical: leakage, calibration, regime splits, multiple testing and reproducibility.
- E2E: core UI workflows, approval, kill switch, recovery and data health.

### 16.2 Required hard tests
1. A long stop is strictly below entry; a short stop strictly above entry.
2. Risk is quantity × unit stop distance × multiplier plus explicit cost/gap reserve.
3. Concurrent intents cannot overspend the same risk/capital budget.
4. Zero/negative/NaN/infinite/stale/conflicting prices cannot pass order validation.
5. Instrument lot/tick/expiry data must be valid at the simulated date.
6. Duplicate request/retry cannot create a duplicate broker order.
7. Unknown submission state is reconciled, never blindly retried.
8. Partial multi-leg execution is represented and risk managed.
9. Data-source failover cannot silently change entitlement, adjustment or timestamp semantics.
10. No cloud request contains secrets or disallowed account data.
11. Tool output cannot instruct the model to grant itself permissions.
12. A halt cannot be cleared by an LLM or unprivileged agent.
13. Backtests cannot access future filings, future universe constituents or future adjusted data.
14. Re-running a frozen experiment with identical inputs produces equivalent outputs.

### 16.3 Deployment stages
DEV → TEST → PAPER → SHADOW → LIMITED LIVE (only after separate approval) → CONTROLLED LIVE.
Every transition requires test report, security review, data entitlement confirmation, broker conformance and sign-off. No auto-promotion.

## 17. Current India regulatory and data research notes (verify at every release)

- SEBI's Feb 4, 2025 retail algo circular establishes the retail API/algo framework. SEBI's Sep 30, 2025 circular 2025/132 states the framework and exchange implementation standards apply to all stock brokers from Apr 1, 2026. This date has passed; do not rely on the old future-tense roadmap.
- NSE's Decision Support Tools / Algorithm Trading page was updated May 27, 2026 and references NSE/INVG/73992 dated Apr 30, 2026, including approved/non-approved algorithm and retail direct API/member frontend procedures. Obtain and review the complete current circular and the specific broker's onboarding process before live use.
- SEBI published Securities and Exchange Board of India (Stock Brokers) Regulations, 2026 on Jan 8, 2026. Regulatory mapping must account for the current 2026 regulations, not cite only the superseded 1992 regulations.
- NSE data usage policy states usage, display, storage, sharing and redistribution are governed by the applicable agreement; redistribution and use to create indices/instruments have restrictions. Obtain a data contract appropriate to the product's exact purpose.
- Broker docs are dynamic. Example current vendor pages show materially different rate limits and product availability across Upstox, Dhan and FYERS, and FYERS announced revised limits effective Oct 16, 2026. Do not hardcode a universal order-rate limit.
- This is engineering research, not legal advice. Obtain qualified Indian securities-law/compliance review for the chosen distribution and execution model.

## 18. Roadmap with exit criteria

### Phase 0 — baseline and full audit
- Enumerate all tracked files, packages, routes, tables, migrations, tests, background tasks, secrets, dependencies and licenses.
- Run baseline backend tests, frontend lint/typecheck/build, dependency/security scans and migration checks.
- Trace all order paths (manual, autopilot, options, stop/exit, approval, webhook) to persistence and broker.
- Produce architecture, data-flow, threat, dependency, licence and API maps.
**Exit:** reproducible baseline and ranked defects with evidence.

### Phase 1 — P0 risk and execution correctness
- Fix long/short stop direction; quantity/lot/multiplier sizing; account-aware capital; durable daily P&L and reservation ledger; real position count; broker registry; idempotent order lifecycle; reconciliation; fail-closed config.
**Exit:** all hard tests in §16.2 pass; live remains disabled.

### Phase 2 — data trust foundation
- Instrument master, effective-dated contracts/calendar, canonical observation envelope, rights register, quality and lineage, source policy and explicit failover.
**Exit:** historical replay and failover tests pass without silent data substitution.

### Phase 3 — India market context and event graph
- Index/sector/breadth/flows, global and macro series, filings, events and dependency graph.
**Exit:** point-in-time snapshots reproduce and cite primary sources.

### Phase 4 — quant and derivatives laboratory
- Feature registry, options analytics, point-in-time fundamentals, validation, cost/capacity, portfolio stress and experiment registry.
**Exit:** benchmark suite reproduces and reports uncertainty and costs.

### Phase 5 — independent AI and MCP
- Typed agent protocol, evidence graph, independent bull/bear, MCP gateway, permissions, security tests and local/cloud benchmark.
**Exit:** agents cannot access disallowed tools; untrusted tool content cannot escalate privileges.

### Phase 6 — forecast learning and paper autopilot
- Forecast ledger, calibration, drift, attribution, paper broker conformance and shadow missions.
**Exit:** pre-registered forward paper criteria and no unapproved model/strategy promotion.

### Phase 7 — regulatory and live readiness (separate decision)
- Current SEBI/exchange/broker mapping, entitlements, static IP/API process as applicable, cybersecurity, operations and user disclosures.
**Exit:** independent written compliance/security approval and explicit user enablement. Not automatic.

## 19. Phase 0 immediate tickets

| ID | Priority | Deliverable | Evidence |
|---|---|---|---|
| AUD-001 | P0 | Complete source tree/module/API/schema inventory | machine-readable inventory + architecture map |
| AUD-002 | P0 | Baseline backend/frontend test and build run | CI logs, coverage and known failures |
| AUD-003 | P0 | Manual/autopilot/options order-path trace | sequence diagrams and call-site map |
| AUD-004 | P0 | Broker adapter and paper broker conformance map | capability matrix and missing behaviours |
| AUD-005 | P0 | Third-party dependency/license/SBOM audit | dependency tree, licence register, removal plan |
| AUD-006 | P0 | Security/threat model | trust boundaries, secrets, attack paths |
| FIX-001 | P0 | Stop direction and risk math correction | property tests and exact examples |
| FIX-002 | P0 | Durable account-aware risk ledger | concurrency/restart tests |
| FIX-003 | P0 | Idempotent order intent and reconciliation | timeout/duplicate/partial-fill tests |
| FIX-004 | P0 | Production config fail-closed | startup security tests |
| DATA-001 | P1 | Provider lineage and failover policy | stale/conflict/entitlement tests |
| DATA-002 | P1 | Effective-dated India instrument master | lot/tick/expiry history fixtures |
| MCP-001 | P2 | MCP registry and permission gateway | tool schema, isolation and consent tests |

## 20. Definition of done

A task is not done because a file was created or an agent said it completed. It is done only when:
- requirement and source provenance are recorded;
- current code path and reuse opportunity are understood;
- design and migration are reviewed;
- implementation is independent and self-contained;
- unit/property/contract/integration/security tests pass;
- failure and rollback behaviour are demonstrated;
- docs, examples and observability are updated;
- paper/shadow evidence exists for trading-related changes;
- no live side effect is enabled by default.

## 21. Primary research references

### India regulation and exchange data
- SEBI retail algo circular, Feb 4 2025: https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html
- SEBI implementation timeline extension, Sep 30 2025: https://www.sebi.gov.in/legal/circulars/sep-2025/extension-of-timeline-for-implementation-of-sebi-circular-dated-february-04-2025-on-safer-participation-of-retail-investors-in-algorithmic-trading-_96979.html
- SEBI Stock Brokers Regulations 2026: https://www.sebi.gov.in/legal/regulations/jan-2026/securities-and-exchange-board-of-india-stock-brokers-regulations-2026_98974.html
- NSE Algo / Decision Support Tools process, updated May 27 2026: https://www.nseindia.com/static/trade/platform-services-non-neat-decision-support-tools-algorithm-trading
- NSE data usage policy: https://www.nseindia.in/static/market-data/nse-data-policy
- NSE real-time data subscription: https://www.nse.in/static/market-data/real-time-data-subscription

### Broker API primary docs (adapters only; no SDK dependency required)
- Kite Connect: https://kite.trade/docs/connect/v3/
- Upstox Market Data Feed V3: https://upstox.com/developer/api-documentation/v3/get-market-data-feed/
- Upstox historical candle V3: https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/
- Upstox rate limits: https://upstox.com/developer/api-documentation/rate-limiting/
- DhanHQ API: https://dhanhq.co/docs/v2/
- DhanHQ releases: https://dhanhq.co/docs/v2/releases/
- Angel One SmartAPI: https://smartapi.angelbroking.com/docs
- FYERS API: https://myapi.fyers.in/docsv3
- FYERS rate-limit update: https://fyers.in/notice-board/changes-to-fyers-api-rate-limits-and-usage

### MCP, agent and security standards
- MCP 2026-07-28 specification: https://modelcontextprotocol.io/specification/2026-07-28
- MCP 2026-07-28 changelog: https://modelcontextprotocol.io/specification/2026-07-28/changelog
- MCP security considerations: https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/security-considerations
- OWASP MCP Security Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/MCP_Security_Cheat_Sheet.html
- OWASP Top 10 for LLM Applications: https://genai.owasp.org/llm-top-10/
- OpenAI MCP tools guide: https://developers.openai.com/api/docs/guides/tools-connectors-mcp

### Quant research
- Purged/embargo cross-validation overview: https://random-docs.readthedocs.io/en/latest/implementations/cross_validation.html
- VectorBT cost/slippage examples (research reference only): https://vectorbt.pro/features/backtesting/fees-slippage-and-leverage/

All external sources are research references only. StockOS implementation must use independently authored code and tests, and any data/service use must comply with the applicable terms and entitlements.
