# StockOS AI — Phase 0 Repository Audit Register

**Audit date:** 2026-11-30  
**Repository:** PRATIK082/StockOS_AI  
**Branch reviewed:** main after merge of PR #5  
**Scope:** Targeted source review of README, backend dependency manifest, central settings, risk engine, autopilot agents/engine, market-data facade/provider interface, LLM gateway and backtest v2/validation.  
**Limitations:** This is not a complete repository tree audit. The GitHub integration did not expose a repository tree listing or a runnable local checkout in this pass. No local test suite, frontend build, static analysis, dependency scanner or runtime execution was performed. No test result is implied.

## 1. Confirmed source-level findings

| ID | Area | Evidence | Finding | Severity | Next action |
|---|---|---|---|---|---|
| F-001 | Risk sizing | `backend/app/services/risk/risk_engine.py` | Capital cap assumes fixed ₹100,000 cash | Critical | Inject account snapshot; remove hardcoded capital |
| F-002 | Risk sizing | same | Quantity rounded to two decimals without instrument lot/tick metadata | High | Effective-dated lot and quantity rules |
| F-003 | Daily loss | same + `backend/app/core/config.py` | Risk check delegates to mutable settings daily P&L | Critical | Durable account/strategy/day ledger |
| F-004 | Daily loss | same | `check_order` estimates stop distance per share but does not multiply by quantity | Critical | Compute full order exposure and fees/gap reserve |
| F-005 | Open positions | same | Full check passes placeholder zero and does not enforce result | Critical | Supply positions + working orders from portfolio snapshot |
| F-006 | Stop direction | `backend/app/services/autopilot/agents.py` | BUY stop uses entry × (1 + pct), placing conventional long stop above entry | Critical | Correct long/short side and add property tests |
| F-007 | Broker abstraction | autopilot agents | Riskgate and execute directly instantiate PaperBroker | High | Inject broker/account ports; test selected adapter end-to-end |
| F-008 | Exit safety | autopilot agents | SELL/exit branch uses held paper position and has a separate gate path | High | Validate position identity, close quantity, duplicates and working orders |
| F-009 | Options | autopilot agents | Option play selection begins with directional bias and helper leg pick; full liquidity/Greeks/payoff evidence not established | High | Audit helper and require complete option contract validation |
| F-010 | Data failover | `backend/app/services/data/service.py` | Generic fallback to Yahoo on exception/empty data can change source semantics | Critical for live decisions | Dataset-specific entitlement-aware failover, visible source change and fail-closed quality |
| F-011 | Data lineage | data facade/cache | In-memory cache enriches provider name but does not enforce a full observation envelope | High | Canonical provenance, event/receive time, adjustment, freshness and licence metadata |
| F-012 | Data entitlement | provider metadata | TradingView and Yahoo are used for India defaults/delegation; exact production entitlements and contractual rights are not represented in code | High | Add rights register and approved provider policy |
| F-013 | Security | `backend/app/core/config.py` | Documented default JWT secret is weak and must not be usable in production | Critical | Fail startup in production for default/weak/missing secrets |
| F-014 | Dependency independence | `backend/pyproject.toml` | `tradingagents` declared with editable source `backend/vendor/tradingagents` | High | Inventory imports/licence; implement needed behaviour independently; remove only after parity tests |
| F-015 | Backtest validation | `backend/app/services/backtesting/validation.py` | Walk-forward computes test positions from the test slice independently; audit whether strategy state/warm-up and parameter fit semantics match intended strategy | High | Add stateful strategy protocol, warm-up and leakage tests |
| F-016 | Backtest validation | same | Bootstrap resamples individual returns IID and may destroy serial dependence/volatility clustering | Medium | Add block/stationary bootstrap and label assumptions |
| F-017 | Execution state | autopilot | Approval/paper paths need idempotency and recovery tests; full order lifecycle not proven by source excerpts | Critical | Trace manual/autopilot/options/exit/approval flows and add state machine |
| F-018 | Build/test evidence | repository | No workflow run was returned for merged docs commit; tests were not executed in this audit | Unknown | Run complete backend/frontend CI from a reproducible checkout |

## 2. Repository architecture baseline observed

- Backend: Python 3.12+, FastAPI, Pydantic v2/settings, SQLAlchemy async, Alembic, PostgreSQL/SQLite adapters, NumPy/Pandas/SciPy, DuckDB.
- Agent/LLM: Agno, LiteLLM, MCP Python SDK, local Ollama/LM Studio/llama.cpp, OpenAI-compatible provider.
- Frontend: README documents Next.js development workflow; full frontend package and route inventory remains to be collected.
- Market data: provider interface, registry/facade, TTL cache, fallback chain, Yahoo/NSE/TradingView/Stooq/crypto/local adapters.
- Research: technical indicators/scanners, options signals, factors, fundamentals, backtesting engine v2, transaction cost and validation modules.
- Execution: broker adapters, paper broker, order routes, autopilot mission engine, risk engine and approval queue (complete call graph pending).
- Persistence: SQLAlchemy/Alembic and stores for autopilot/memory; complete model/migration inventory pending.

## 3. Audit steps still required (must not be silently marked complete)

### 3.1 Complete inventory
- Enumerate every tracked path and classify: app, test, docs, migrations, generated, vendored, assets, configuration.
- Build module/import graph and identify circular imports, dead code and duplicated logic.
- Enumerate FastAPI routes, websocket endpoints, CLI commands, scheduled/background jobs and external webhooks.
- Enumerate SQLAlchemy models, relationships, constraints, indexes, migrations and raw SQL.
- Enumerate frontend pages, components, state stores, API clients, forms and action controls.
- Enumerate all broker/data/LLM/MCP adapters and their exact capability claims.
- Record all environment variables and secret-bearing locations.

### 3.2 Baseline verification
- Backend: install from lockfile; run pytest with coverage; type/lint checks; migration upgrade/downgrade; API smoke tests.
- Frontend: clean install; lint; typecheck; production build; E2E smoke tests.
- Supply-chain: lockfile consistency, dependency tree, licence inventory, CVE audit, SBOM and secret scan.
- Runtime: paper-mode startup, health, database persistence, market data health, order preview, kill switch and restart recovery.
- Record exact command, commit SHA, environment, result and failure logs.

### 3.3 Order-path trace
For each entry point (manual API/UI, autopilot, options, stop/target, scheduled task, webhook, CLI):
1. Identify caller and authenticated user/account.
2. Identify broker adapter selected and how selected.
3. Identify source of quote/instrument metadata and timestamp.
4. Identify risk policy, portfolio snapshot and reservation.
5. Identify approval gate.
6. Identify persisted intent/idempotency key.
7. Identify broker request and response handling.
8. Identify order updates, fills, partial fills and reconciliation.
9. Identify P&L/fees/position ledger updates.
10. Identify recovery after timeout, process crash and reconnect.

## 4. Priority order

P0: stop direction, quantity × risk, account-aware sizing, daily loss ledger, open order/position reservations, broker routing, idempotent order state, reconciliation, production secret validation.

P1: provider lineage/entitlement/failover, instrument master and effective-dated contract data, backtest leakage, options contract selection, source rights register.

P2: complete AI/MCP gateway, agent evidence protocol, forecast calibration, regime models and advanced portfolio optimisation.

## 5. Audit confidence

- Confirmed: only statements directly visible in the reviewed source files.
- Suspected / not established: full runtime effect, all call sites, tests, concurrency, database transaction guarantees and broker-specific behaviour.
- Not assessed: actual market feed quality, actual broker account state, legal status of any specific deployment, production secrets, end-to-end execution, current local workstation resources.

This register is deliberately explicit about unknowns. The next phase must close them with source inspection and reproducible tests before adding autonomous execution capabilities.
