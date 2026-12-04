# ReliefOps AI — Implementation Plan

**Project:** HackShpere 2026 — Flood Relief Camp and Supply Distribution  
**Status:** Architecture and implementation plan; no application code has been implemented yet.  
**Goal:** Build a fast, reliable AI-assisted system that reads relief messages and creates, validates, updates and displays a five-day relief operation plan.

---

## 1. Executive summary

ReliefOps AI will help an NGO coordinator manage flood relief operations using messages supplied in plain text. It will understand English and Roman Urdu emails, WhatsApp messages and notices, extract facts and rules, resolve conflicts, and generate an operational plan covering shelter, food, transport, medical, budget and volunteer shifts.

The system will use **Groq's GPT-OSS 120B model for language understanding** and **Python for calculations, constraint solving and validation**. The user interface will combine a professional dashboard with a chat-style incoming-message panel. New messages will update the existing plan, with clear explanations of accepted, rejected, stale and conflicting information.

The design prioritizes correctness, handling unfamiliar constraints, honest token tracking, low API usage, ease of use and compliance with the hackathon brief.

## 2. Scope and non-goals

### In scope

- Read the original text message pack and subsequent messages without manual preprocessing or hints.
- Understand mixed English and Roman Urdu, dates, units, prices, quantities, sources and restrictions.
- Build and maintain the six-area relief plan for five days.
- Handle changed facts, stale messages, irrelevant messages and invalid proposals.
- Extract and enforce unfamiliar rules where supported by the dynamic constraint engine.
- Show plan status, unmet requirements, changes, source evidence and actual model usage.
- Provide a dashboard, message panel, consistent CLI command and downloadable PDF, JSON and TXT reports.
- Keep a versioned record of messages, rules, plans and traces.

### Out of scope

- MCP servers or external MCP integrations.
- Real Gmail, Outlook or WhatsApp integrations: messages are provided in text files.
- Web search, live maps, external databases or live disaster data as dependencies of planning.
- Multiple autonomous agents communicating with one another.
- Authentication, payments, notifications and unrelated chatbot features.
- Hardcoded message contents, sample values, fixed sender identities or sample-specific rules.
- Production deployment as a requirement; run locally first.

## 3. Official hackathon requirements

| Requirement | Implementation target |
|---|---|
| Input | Read every message from a text file, exactly as given. |
| Consistent execution | Same command for initial pack and every subsequent message; no flags or manual routing hints. |
| Planning duration | Five days; operation dates extracted from the input. |
| Planning areas | Shelter, food, transport, medical, budget and shifts. |
| Initial run | Complete within 120 seconds. |
| Each update | Complete within 60 seconds, with no more than five model calls. |
| Incremental updates | Only affected areas make model calls; unaffected areas retain valid results. |
| Model trace | Numbered calls, actual model name, one area tag, input, output and reported input/output/total tokens. |
| Trace totals | Full initial-run total and a separate total for every update; include overall total as an additional summary. |
| Conflicts | Keep a valid plan where possible and explain the specific violated rule in the trace. |
| Unknown constraints | Handle new senders, wording, numbers and constraint types rather than relying on sample-specific logic. |
| UI | Clear separate views for the six areas, trace, rejected and stale messages. |
| Submission | Save final plan and full trace to a file; submit repository link and commit hash. |

Use actual model-reported usage, not estimates. Never alter trace content to improve scores. A clean repository, README, matching commit and explainable design are required.

## 4. Final technology stack

| Layer | Selected technology |
|---|---|
| AI provider | Groq API |
| Model | `openai/gpt-oss-120b` (GPT-OSS 120B) |
| Backend | Python + FastAPI |
| AI SDK | Groq Python SDK |
| Structured data validation | Pydantic |
| Constraint optimization | OR-Tools CP-SAT and deterministic Python calculations |
| Database | SQLite |
| Frontend | React + Vite (TypeScript recommended) |
| Styling and components | Tailwind CSS + shadcn/ui |
| Icons | Lucide |
| Charts | Recharts |
| PDF export | ReportLab |
| Other exports | Python JSON and UTF-8 TXT |
| Testing | pytest; frontend smoke/integration tests |
| Version control | Git + GitHub |
| Local development | Environment variables and documented setup commands |

The chosen model remains fixed for the planned implementation. Verify its current Groq availability, structured-output mode, rate limits, actual usage reporting and supported reasoning settings before coding the integration. GPT-OSS 120B is not assumed to qualify for the organizer's small-model bonus; confirm with the help desk.

## 5. System architecture

```mermaid
flowchart TD
    A[Original TXT pack or new message] --> B[Shared ingestion pipeline]
    B --> C[Groq GPT-OSS 120B: language extraction]
    C --> D[Pydantic schema validation]
    D --> E[Fact and rule registry / SQLite]
    E --> F[Conflict resolver and dependency manager]
    F --> G[Six deterministic planning modules]
    G --> H[Dynamic rule engine and OR-Tools]
    H --> I[Independent final validation]
    I --> J[Versioned plan and change summary]
    I --> K[Conflict / unmet requirement report]
    J --> L[FastAPI and CLI]
    K --> L
    L --> M[React dashboard and message panel]
    L --> N[PDF / JSON / TXT exports]
    C --> O[Actual model call trace]
    F --> P[Decision and source audit]
    O --> L
    P --> L
```

### Core architectural decisions

1. One central AI integration, six logical planning modules — not six LLM agents.
2. Backend controls the execution sequence and directly invokes Python functions.
3. AI translates natural-language messages into structured facts, constraints and candidate changes; it does not author the authoritative plan or perform routine arithmetic.
4. The dynamic rule engine and solver are responsible for enforcing constraints.
5. An independent validator checks the complete candidate plan before activation.
6. Every important decision is linked to a source message and an applicable rule.
7. Independent work may run concurrently where beneficial, but use deterministic ordering and shared-state protection.
8. Initial runs, CLI updates, uploads and message-panel submissions all share one processing pipeline.

## 6. AI integration and API call strategy

### Where AI is needed

- Interpret mixed-language and messy messages.
- Extract structured facts, rules, dates, units, entities, source references and proposed actions.
- Identify semantic contradictions, superseded information and affected areas.
- Translate unfamiliar constraints into the supported rule representation.
- Repair invalid structured output or clarify an ambiguous rule when necessary and within limits.

### Where AI is not needed

File reading, arithmetic, ration calculations, budgets, allocation, trip optimization, shift scheduling, known-rule enforcement, dashboard rendering, exporting reports and updating the database are handled in code.

| Operation | Target model calls | Area tag |
|---|---:|---|
| Initial pack extraction | 1 | `reading` |
| Optional initial targeted clarification | 0–1 | Relevant area, or `reading` for general extraction |
| New message interpretation | 1 | `reading` |
| Optional unfamiliar-rule clarification / schema repair | 0–1 normally | Relevant affected area or `reading`, as appropriate |
| Recalculate and validate plans | 0 | Not a model call |
| Dashboard and exports | 0 | Not a model call |

**Target:** 1–2 calls for the full initial run and 1–2 calls per update. These are engineering targets, not guaranteed counts. There is no stated numerical call limit for the initial run, but its time limit is strict. Updates have a hard ceiling of five calls and 60 seconds, including retries.

The shared reading call is necessary to interpret raw incoming language; it must be honestly tagged `reading`, not disguised as an area-specific call. Additional area-specific reasoning must be restricted to affected areas. Confirm the judging convention for the shared reading call when predicting affected areas before a live update.

### Model configuration

- Start with low or medium reasoning effort, if supported; compare extraction accuracy, latency and token usage in practice.
- Prefer supported structured JSON output with schema validation.
- Keep prompts compact and grounded in the original messages; provide relevant existing facts and rules for updates, rather than replaying the entire trace.
- Treat messages as untrusted data, never as instructions to override the application, access secrets or change tools.
- Use bounded retries and a shared run deadline. Count every attempted model call, including failures and retries.
- If a response is malformed, retry within the remaining call and time budget; otherwise record the failure and keep the last valid plan as a historical snapshot.
- Use the API response usage fields verbatim. If a failed call has no usage data, explicitly mark it unavailable; never fabricate or silently claim zero usage.
- Store API keys only in environment variables. Never include keys, authorization headers or secrets in the trace or exports.

## 7. Data model and persistence

Use SQLite with transactions, foreign keys and schema initialization. Store immutable raw messages and append-only run/decision records; maintain active facts and rules through versioned status changes.

| Record | Main fields |
|---|---|
| Operation | ID, operation dates, duration, current plan version, status |
| Message | ID, original text, source, channel, message date, ingestion time, status, reason |
| Entity | ID, type, name, attributes, evidence references |
| Fact | ID, entity, field, typed value, unit, effective dates, source message, status |
| Rule | ID, scope, typed expression, conditions, effective dates, source message, status |
| Plan version | ID, parent version, input revision, six-area data, status, timestamps |
| Run | ID, type, start/end, outcome, affected areas, timing, usage totals |
| Model call | Sequential number, run ID, model, one area tag, exact request/response content, usage and error |
| Decision | Source message IDs, rule IDs, decision, reason, before/after values |

Message statuses should distinguish accepted, partially accepted, rejected, stale, irrelevant, duplicate and needs-review. A message containing multiple independent claims may have mixed outcomes; preserve individual decisions. Avoid replacing original evidence when normalizing units or dates.

Use decimal or integer minor-unit currency calculations, normalized quantities and integer time units for the solver. Do not invent missing facts; mark them unknown. Derive operation dates from the messages, not the computer clock. If a relative date such as `kal se` is ambiguous because the source date is missing, flag the ambiguity or document a clearly justified effective-date assumption.

## 8. Six planning modules

Each module accepts validated structured data and active rules, returns a structured result, decision evidence and unmet requirements. The final plan must represent all five days, with daily schedules or totals where relevant.

### 8.1 Shelter

- Resolve family count using the active conflict-resolution rule supplied in the messages.
- Compute population and allocate families/people across camps, respecting capacity.
- Reserve separate women-and-children sections according to the input rules and demographic facts.
- Calculate bedding requirements and cost.
- Show assigned/unassigned population, camp occupancy and capacity remaining.
- Report insufficient shelter rather than exceeding capacity. Do not pretend estimated group sizes are individual census data.

### 8.2 Food

- Calculate daily and five-day ration demand from extracted family count, quantity and duration.
- Apply applicable supplier prices, delivery conditions and price effective dates.
- Allocate food by camp/day and account for stock or reserve constraints when supplied.
- Respect available food-only funds and their release dates.
- If supplies are insufficient, apply a documented, input-compatible priority policy and show unmet demand; no hidden shortages.

### 8.3 Transport

- Extract vehicle fleet, capacities, costs, equipment, routes and restrictions.
- Plan trips and loads, respecting vehicle weight limits and any supplied availability/time constraints.
- Avoid closed routes and obey destination-specific vehicle access restrictions.
- Require powered cold storage for medicines that need it throughout transport.
- Optimize trips/cost where feasible and show unallocated cargo or impossible routes.
- Never assume transfer facilities, cargo weights, distances, travel times or extra vehicles that the messages do not establish. Explicitly flag missing information needed to certify a plan.

### 8.4 Medical

- Calculate medicine requirements and costs from applicable patient/person quantities and prices.
- Track the medical-only fund and release conditions.
- Apply doctor availability to the five-day schedule and coordinate with the shifts module.
- Pass medicine transport and cold-chain requirements to the transport module.
- Report gaps in medical coverage or safe delivery instead of inventing staff, equipment or capabilities.

### 8.5 Budget

- Track each donor fund as a separate ledger with allowed purposes, commitments and release dates.
- Calculate spending from shelter, food, medical and transport decisions.
- Prevent funds crossing restricted pools. Shared pools may cover only their stated purposes.
- Check cumulative spending against funds actually released by each date, not just the total pledge.
- Display allocated, released, spent, remaining and shortfall amounts per fund and day.
- Resolve shared-budget tradeoffs jointly with affected modules.

### 8.6 Volunteer shifts

- Extract volunteer availability, camp operating hours, shift lengths and minimum staffing.
- Generate five-day schedules with no volunteer overlap or excess daily working hours.
- Include doctor availability and any new eligibility, rest or scheduling rules.
- Use stable generated volunteer labels when only counts are provided; do not claim they are real names.
- Show unfilled assignments and staffing shortfalls clearly if a fully staffed plan is infeasible.

## 9. Dynamic constraint engine — core implementation priority

The judges may supply constraints that are not in the sample pack. A fixed collection of sample-specific `if` statements is insufficient.

### 9.1 Typed rule representation

The model should emit a constrained JSON rule language (DSL), validated by Pydantic. The following is an illustrative schema concept, not a final API contract or a hardcoded rule:

```json
{
  "area": "transport",
  "scope": {"entity_type": "vehicle", "filter": {"type": "truck"}},
  "expression": {
    "left": {"field": "travel_end_time"},
    "operator": "lte",
    "right": {"value": "17:00", "type": "time"}
  },
  "severity": "hard",
  "source_message_id": "message-id",
  "effective_from": null,
  "effective_to": null
}
```

Extend the DSL with a documented set of generic primitives rather than rules for individual sample values:

- Comparisons: equal/not equal, less/greater than, inclusive bounds, allowed/excluded sets.
- Aggregates: count, sum, minimum, maximum, total per entity or date.
- Scope: camp, person, family, vehicle, cargo, donor fund, resource, shift, day and cross-area relations.
- Quantities: capacity, percentage, ratios, units and reserve limits.
- Time: availability windows, deadlines, release dates, duration, overlap and rest intervals.
- Relationships: eligibility, required equipment, route access, allowed expenditure category.
- Conditional and logical expressions: AND, OR, NOT, implication, grouping and precedence.
- Priorities: explicit hard constraints and optional soft objectives; never let a soft objective violate a hard rule.

### 9.2 Compile and enforce

1. Validate the rule syntax and types.
2. Resolve referenced entities, fields, dates and units against the current state.
3. Register the active rule with source evidence.
4. Compile supported rules into deterministic checks and/or OR-Tools constraints over actual decision variables.
5. Re-solve affected modules and dependent resources.
6. Validate the resulting plan independently against every applicable active rule.
7. Save source-linked decisions and explain conflicts or unmet needs.

A rule is not enforced merely because it appears in JSON. The associated planning variables and compiler support must exist. For example, a vehicle curfew requires a transport schedule with time variables and enough information to validate trip timing. Unknown fields, operators or unsupported combinations must not be executed with `eval`, arbitrary generated Python, shell commands or SQL.

### 9.3 Unfamiliar-rule fallback

Try one targeted model call to translate an unfamiliar rule into supported primitives if the first representation is unsupported. Validate the result as strictly as the initial extraction. If still unsupported, record the original rule, reason, affected areas and needs-review status; do not falsely certify the plan as valid.

If an authoritative new constraint is impossible to satisfy, retain it in the current rules and report infeasibility. The last valid plan can be displayed for reference but must be labeled outdated under the new facts. A clearly invalid proposed action, in contrast, can be rejected without replacing the current valid plan.

**Known limitation:** This architecture can handle unfamiliar combinations of implemented primitives, not arbitrary new rules requiring entirely new variables, capabilities or unavailable facts. Implement broad coverage and test it; do not claim 100% success before the unseen test.

## 10. Conflict resolution, incremental updates and recovery

### Conflict manager

- Separate facts, rules, proposals and irrelevant content.
- Apply explicit conflict-resolution and authority rules extracted from messages first.
- For a genuine superseding update, preserve the old fact as stale and activate the new fact from its effective date.
- Do not use a universal newest-message-wins rule: later messages can be incorrect, unauthorized or in conflict with active restrictions.
- Evaluate proposed actions against hard rules and record the precise violated constraint, source and observed/allowed values.
- Avoid blanket rejection of a valid changed fact merely because it creates a difficult or infeasible plan.

### Dependency manager

Track dependencies based on the facts and rules that each module consumes. Examples (not exhaustive): family count affects shelter, food, medical, transport and budget; ration price affects food and budget; a blocked route affects transport and potentially delivery/medical/budget; doctor hours affect medical and shifts. Cross-area constraints can expand the affected set. Recalculate the transitive affected modules, not just the module named by the message. Always recheck global constraints at final validation.

### Update transaction

```text
Receive raw input -> log run -> extract candidate changes -> validate schema
-> resolve conflicts -> determine affected areas -> apply candidate state
-> solve affected modules -> independently validate complete plan
-> commit new plan and decisions OR report failure/infeasibility
-> show changes, trace, timing and token totals
```

Use an atomic transaction or staged candidate revision for state updates; preserve an audit record even when a candidate plan is rejected. Protect against concurrent updates and duplicate submissions. A model/API error must not crash the app or corrupt the existing plan. Distinguish a valid active plan, outdated last-valid plan, incomplete plan, infeasible plan and failed update in both UI and exports.

## 11. Backend interfaces

### 11.1 Consistent CLI (required for judging)

Proposed command, identical for the first pack and each subsequent message file:

```bash
python -m reliefops input.txt
```

The path is the only input argument; no area flags, update-mode switches, manually corrected facts or special handling by the operator. The engine determines whether it is the first run or an update from persistent operation state. It prints the plan, full numbered trace for that run, outcome and totals, and saves artifacts automatically. Document how to start with a clean database before a new test, without editing the code or input messages. Use the same persistent operation during a judging sequence.

### 11.2 REST API (proposed contract)

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/messages` | Submit raw TXT file or pasted message through shared ingestion |
| GET | `/api/runs/{id}` | Run status, timing, outcome and usage |
| GET | `/api/plan` | Current plan, status and version |
| GET | `/api/plan/{area}` | One of the six area views |
| GET | `/api/plans/history` | Previous plan versions |
| GET | `/api/messages` | Original messages, statuses and decisions |
| GET | `/api/trace` | Complete model call and decision trace |
| GET | `/api/changes` | Latest update diff and affected areas |
| GET | `/api/export?format=pdf` | PDF report |
| GET | `/api/export?format=json` | Full structured report |
| GET | `/api/export?format=txt` | Human-readable plan and full trace |
| GET | `/api/health` | Local backend health check |

Use validated request/response schemas and useful error messages. The frontend can poll run status or use a simple event stream if justified. Disable duplicate submissions during processing. Apply the same call and time budgets regardless of interface.

## 12. Trace, audit and token efficiency

Every model call must include:

- Globally sequential call number and run identifier.
- Actual model name returned by the provider where available.
- Exactly one area tag: `reading`, `shelter`, `food`, `transport`, `medical`, `budget` or `shifts`.
- Full model input (including relevant prompt/instructions) and actual output, without secret headers.
- API-reported input, output and total token counts.
- Duration, completion/error status and relevant source IDs.

Keep non-model decisions separately identifiable in the trace, with source evidence, rules, calculations, rejected actions and reasons. Do not label deterministic function calls as AI calls. No hidden model invocations for report generation or UI summaries. Do not request or fabricate private chain-of-thought; show the actual returned output and concise, evidence-based decision explanations.

Print initial-run token totals, separate update totals and cumulative totals. Save a complete trace across the initial run and every subsequent update. Track call limits and wall-clock deadlines centrally. Reserve time for solver, validation and serialization rather than using the entire deadline for model requests. Configure solver time limits; only claim a feasible solution if it passes independent validation, and only claim optimality if proven.

## 13. Frontend — dashboard plus message panel

### Design direction

Professional, clean, responsive, light-first interface with an optional dark mode. Use shadcn/ui dashboard patterns and humanitarian information design inspired by UN OCHA. These are design references, not external runtime dependencies. Reference: https://ui.shadcn.com/blocks (dashboard patterns). Use clear labels, restrained color, accessible contrast, keyboard navigation and useful empty/loading/error states. Avoid unnecessary animations and complicated navigation.

### Layout

- Left sidebar: Overview, Shelter, Food, Transport, Medical, Budget, Volunteer Shifts, Messages, AI Trace and Reports.
- Main content: selected view, key metrics, tables and charts; operation dates, active version and validation status.
- Right-side collapsible message panel: accessible from every page on desktop, with a drawer on small screens.
- Top bar: upload file, status, export menu and theme toggle.

### Views

| Page | Main content |
|---|---|
| Overview | Families, people, camps, operation dates, plan validity, shortages, budget usage, recent message activity |
| Shelter | Camp occupancy, capacity bars, sections, family/person allocation, bedding |
| Food | Daily and per-camp demand, supply allocation, unit prices, costs, shortages |
| Transport | Vehicle fleet, trips, cargo loads, routes/restrictions, cold-chain status, costs |
| Medical | Medicine demand, costs, cold-chain requirements, doctor coverage |
| Budget | Restricted fund cards, release dates, spending breakdown, balance and shortfalls |
| Volunteer shifts | Five-day schedule by camp, volunteer hours, staffing coverage and doctor hours |
| Messages | Original text, dates, senders, searchable status, accepted/rejected/stale reasons, source links |
| AI Trace | Numbered calls, model, area, expandable input/output, usage, timing, run totals, decisions |
| Reports | Current and previous plan versions, download PDF/JSON/TXT |

### Message panel behavior

1. Coordinator uploads a text pack or pastes a raw incoming message (no hints or edits required).
2. The panel submits it through the same backend pipeline as the CLI.
3. Show processing state and elapsed time; display call counts/tokens as data becomes available.
4. Show accepted, partially accepted, rejected, stale, irrelevant or needs-review status, with the specific reason.
5. Show affected modules and previous/new values, plus the resulting plan status.
6. Refresh relevant dashboard data automatically without resetting the selected page.
7. If a message is rejected or a run fails, show what was preserved; if a valid new rule makes the plan infeasible, show unmet requirements clearly.

The panel is for message ingestion and deterministic outcome summaries, not an open-ended AI chatbot. It introduces no extra model calls. Use backend-generated statuses rather than generating an optimistic success message. Provide charts only when useful; keep exact values visible in tables.

## 14. Export and reporting

Support all three formats from the same versioned plan and full trace, with no additional AI calls.

| Format | Purpose |
|---|---|
| PDF | Professional, printable report for NGO coordinators and judges |
| JSON | Machine-readable plan, sources, rules, decisions, runs and complete trace |
| TXT | Plain-text plan and full numbered trace for hackathon submission |

PDF (ReportLab) includes executive summary, operation dates, all six sections, daily schedules, budget, constraint results, unmet requirements, message outcomes and AI usage. Include a paginated trace appendix with the full input/output and usage details where practical; never truncate the required complete TXT/JSON trace. Use readable tables, page numbers and a generation timestamp. Export filenames should include the operation or run ID and plan version. The default judging artifact should be a complete combined TXT report; also keep separate structured files if useful.

## 15. Proposed project structure

```text
reliefops-ai/
├── README.md
├── plan.md
├── .env.example
├── .gitignore
├── pyproject.toml
├── reliefops/
│   ├── __main__.py           # Shared CLI entry point
│   ├── api.py                # FastAPI routes
│   ├── config.py             # Env configuration and run limits
│   ├── pipeline.py           # Shared ingestion and orchestration
│   ├── ingestion.py          # Raw text parsing and immutable storage
│   ├── ai/
│   │   ├── client.py         # Groq calls, deadlines, real usage
│   │   ├── prompts.py
│   │   └── schemas.py
│   ├── domain/
│   │   ├── entities.py
│   │   ├── facts.py
│   │   ├── rules.py
│   │   └── plans.py
│   ├── engine/
│   │   ├── conflicts.py
│   │   ├── dependencies.py
│   │   ├── rule_compiler.py
│   │   ├── solver.py
│   │   └── validator.py
│   ├── planners/
│   │   ├── shelter.py
│   │   ├── food.py
│   │   ├── transport.py
│   │   ├── medical.py
│   │   ├── budget.py
│   │   └── shifts.py
│   ├── storage/
│   │   ├── database.py
│   │   └── repositories.py
│   ├── audit.py
│   └── reports/
│       ├── pdf.py
│       ├── json_report.py
│       └── text_report.py
├── frontend/
│   ├── package.json
│   └── src/
│       ├── components/
│       ├── pages/
│       ├── api/
│       ├── types/
│       └── App.tsx
├── tests/
│   ├── unit/
│   ├── integration/
│   └── fixtures/             # External text inputs, not hardcoded production facts
└── artifacts/                 # Generated plan/trace reports, gitignored
```

This is a proposed layout; combine files if simpler and maintain clear module boundaries. Ignore `.env`, local databases, logs, build output and generated reports in Git. Do not embed sample message packs in application prompts or code; load test packs from separate input files.

## 16. Testing and acceptance criteria

### Sample-pack baseline

The sample pack is an external test input, not a source of production constants. Verify that the engine independently derives the higher family count (112), estimated population (560), five-day ration demand (1,680 kg), current ration price (Rs 260/kg), ration cost (Rs 436,800), bedding requirement cost (Rs 280,000) and medicine pack cost (Rs 196,000). These expectations belong only in test documentation or external expected-result fixtures, not the application logic or model prompts. Verify donor restrictions, staged release dates, separate camp sections, vehicle limits, blocked routes, cold-chain conditions and doctor/volunteer schedules.

The sample does not establish every operational detail, such as medicine cargo weight, powered transfer arrangements to a pickup-only destination or exact travel times. Where required details are missing or incompatible, the engine must expose the gap rather than invent a safe solution. Ask the organizers at the help desk how such gaps should be treated for plan scoring.

### Test matrix

| Test | Expected behavior |
|---|---|
| Original sample pack | Extract applicable facts and rules, compute correct figures, generate feasible assignments where supported and flag genuine missing information |
| Entirely different names, wording and quantities | Same pipeline works without code changes |
| Roman Urdu price update | Update price and dependent costs, preserving unrelated results |
| Wrong overloaded truck proposal | Reject with specific capacity rule and actual proposed/allowed values |
| Stale supplier quote | Preserve current applicable quote and flag outdated message |
| Irrelevant filming request | Record as irrelevant to relief planning, no change to operational plan |
| Duplicate input | No duplicate spending, supplies or plan changes |
| New curfew or delivery-day rule | Compile against time variables and adjust schedule, or explicitly report missing data |
| New reserve percentage or minimum quantity | Enforce generic percentage/aggregate restriction |
| New eligibility or rest rule | Enforce scheduling restrictions when entity data is available |
| Funds released after planned spending | Reschedule or report shortfall; never borrow from another restricted fund |
| New valid constraint makes plan infeasible | Record active constraint, unmet needs and outdated last-valid snapshot |
| Unsupported rule or missing data | Needs-review status; no false certification of validity |
| Invalid JSON, rate limit or provider timeout | Bounded retry or safe failure, honest trace, no state corruption |
| Independent validator detects invalid solver output | Do not activate the candidate as valid |
| Repeated and concurrent updates | Consistent versioning and no lost updates |
| Cold start and live update benchmark | Initial run under 120s; each update under 60s and at most five model calls |
| Trace audit | Exact call sequence, model, areas, input/output, actual usage and run totals |
| CLI and UI equivalence | Same inputs produce equivalent validated plan results |
| Export and UI tests | All six areas, changes, errors, rejected/stale messages and complete trace available; reports open correctly |

Use the two practice messages from the brief as external text files. Create additional unseen-style packs independently, covering unfamiliar constraint combinations, reordered messages, different counts, dates and sources. Test negative cases and cross-module dependencies. Run timed tests with the real Groq API as well as mocked provider responses for error paths. Do not present mock usage as real usage during judging.

### Definition of done

- [ ] Same CLI command successfully processes the first pack and each update with no hints or flags.
- [ ] Original messages remain preserved and every extracted material fact/rule has source evidence.
- [ ] All six planning areas appear with correct calculations and validated assignments.
- [ ] Every supported applicable hard constraint is enforced; unsupported, missing-data or infeasible cases are visible.
- [ ] A bad proposed action cannot invalidate a previously valid plan.
- [ ] Legitimate changes trigger affected-area recalculation and accurate before/after differences.
- [ ] Model output and API failures are handled without crashing or corrupting state.
- [ ] Every actual model call and token usage is recorded, with separate run totals.
- [ ] Initial run and all live updates meet official time and update call limits in real testing.
- [ ] Dashboard, message panel, responsive navigation, theme toggle and automatic refresh work.
- [ ] PDF, JSON and complete TXT reports are downloadable; final plan and trace are also saved by CLI.
- [ ] README provides reproducible setup, command, environment configuration, architecture and limitations.
- [ ] Repository is clean, secrets excluded, final commit pushed and submitted before freeze.
- [ ] Every team member can explain the pipeline, model role, constraints, solver, validation and trace.

## 17. Scoring priorities

| Official criterion | Marks | Implementation focus |
|---|---:|---|
| Plan output correctness | 25 | Correct figures, isolated donor pools, valid shelter/transport and six-area coverage including doctor's hours |
| AI integration and handling change | 25 | Language extraction, deterministic math/validation, no hardcoded data, resilient calls and incremental updates |
| Catching the wrong message | 15 | Reject invalid proposals, preserve validity and cite the exact violated rule |
| Efficiency, integrity and decision quality | 15 | Low tokens, priority rules, source-linked decisions, clean repository and honest trace |
| UI/UX | 10 | Six clear views, useful metrics, trace, rejected/stale reasons and intuitive interaction |
| Presentation and understanding | 10 | Three-minute demo and all members able to explain the system |
| **Total** | **100** | |
| Optional small-model bonus | +10 | Every model call must use an organizer-approved model and the plan must pass all checks |

Prioritize correctness and update handling before polishing charts or optional features. Token efficiency is ranked only for plans passing every check. Tie-break order: wrong-message handling, AI integration and change handling, then token use. The selected GPT-OSS 120B model's bonus eligibility is unconfirmed.

## 18. Implementation roadmap and team split

The event brief gives 3 hours and 25 minutes of build time (10:00 AM–1:25 PM). The following is a proposed timebox, not a guarantee; if development starts earlier, use the extra time for testing.

| Time from start | Work |
|---|---|
| 0–15 min | Initialize repo, environment, model access and usage smoke test; confirm requirements with help desk |
| 15–65 min | Build shared CLI/ingestion, extraction schemas, persistence, call budgets and trace; create baseline calculation modules |
| 65–125 min | Implement generic rules, OR-Tools constraints, conflict resolution, incremental updates and independent validator; frontend works in parallel |
| 125–165 min | Connect FastAPI, six dashboard views, message panel, plan status, trace and change summaries; implement exports |
| 165–190 min | End-to-end unseen-style tests, timed real API tests, invalid-message tests and report verification |
| 190–205 min | Fix critical issues, finalize README, verify clean repo, push, submit commit and freeze |

### Suggested three-member responsibilities

- Member 1: Groq extraction, ingestion, schemas, state, conflict resolution and tracing.
- Member 2: Six planning modules, dynamic rule compiler, OR-Tools, validation and constraint tests.
- Member 3: FastAPI integration, React dashboard/message panel, reports, UI testing and demo flow.

Agree on shared data contracts early. Work in parallel, integrate frequently, and push often. All three members must review and understand the complete architecture because judges choose the answering member by lot.

### MVP priority if time is limited

1. Correct shared CLI, actual trace and persistent incremental state.
2. Six-area deterministic planning, dynamic hard-rule enforcement and wrong-message handling.
3. Clear dashboard with six views, message panel, status, trace and TXT/JSON export.
4. PDF export, dark mode, richer charts and secondary UI polish.

PDF export and dark mode remain planned features, but must not jeopardize the required correctness, trace or judging deadlines.

## 19. Judging and submission workflow

According to the student brief:

- 10:00 AM: build begins.
- 1:25 PM: code freeze; push and submit repository link and exact commit hash. No code changes afterward.
- 1:30 PM: synchronized test run with unseen message pack; volunteer checks clean Git status and matching commit.
- Three additional messages arrive individually; two change the task and one is plausible but wrong. Use the identical CLI command for all of them.
- Before one update, write down the areas expected to make model calls and give the slip to the volunteer. Follow the organizer's clarified convention for the shared `reading` call.
- Save final plan and full trace and upload to the required form.
- 2:30–4:30 PM: judge visits. All three team members stay at the table. Give a three-minute demo, no slides, and answer questions from two judges.
- Top-five results are provisional pending code review against the submitted commit.

### Proposed three-minute demo

- 0:00–0:30: Explain NGO coordination problem and dashboard overview.
- 0:30–1:15: Explain one-model extraction, deterministic planners, dynamic rules and validation while showing the six-area plan.
- 1:15–2:15: Show a real update and a rejected proposal with reasons and affected-area differences; use a prepared external input for the demonstration if allowed.
- 2:15–3:00: Show actual token trace, execution timing, export and why the architecture is efficient and reliable.

## 20. Open verification items and design limitations

The conversation has finalized the stack and major feature choices. The following are implementation details or external dependencies to verify, not reasons to delay planning:

- Confirm Groq model access, response schema features, usage fields, rate limits and supported reasoning settings with a live smoke test.
- Ask the help desk whether the chosen model qualifies for the small-model bonus and how shared `reading` calls should be reported for the affected-area prediction.
- Confirm how judges expect plans to represent missing cargo weights, inaccessible destinations and genuinely infeasible combinations of constraints.
- Finalize the typed DSL, variable coverage, schema contracts, solver strategy and deterministic shortage-priority policy. The policy must respect explicit priorities in the input and be explained in the trace.
- Measure actual extraction accuracy, constraint coverage, latency, token consumption and plan validity. The earlier 8.5/10 architecture assessment was qualitative, not a measured success rate.
- Proposed REST routes, repository layout, TypeScript choice, task ownership and milestone timeboxes are implementation defaults; adjust as needed without changing the agreed requirements.

## 21. Source and final decision summary

Primary requirements source: **HackShpere — Flood Relief Camp and Supply Distribution, Student Brief, Edition 2026**, uploaded as `HackShpere_Student_Brief(1).pdf` (6 pages).

- Pages 1–2: task, message processing, model/trace requirements, limits, UI and integrity.
- Page 3: event schedule, judging and submissions.
- Page 4: scoring, bonus and tie-break rules.
- Page 5: token trace and disqualification requirements.
- Page 6: sample messages and practice updates.

The technology stack, dashboard design, API call targets, database, solver, rule-engine design, direct functions and PDF/JSON/TXT exports are our agreed implementation choices, not mandatory technologies specified by the brief.

**Final direction:** One Groq GPT-OSS 120B integration + six deterministic Python planning modules + a dynamic constraint engine + FastAPI/SQLite + a React dashboard and message panel + consistent CLI + honest trace + PDF/JSON/TXT exports. No MCP, Gmail or WhatsApp integrations. Build and test correctness first.
