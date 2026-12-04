# ReliefOps AI

Full-stack source project for HackShpere 2026 flood-relief planning. It reads original English/Roman Urdu text, extracts facts and constraints using Groq GPT-OSS 120B, and creates an auditable five-day operation plan using Python. The dashboard and CLI share one persistent ingestion service.

## Quick start

Prerequisites: Python 3.10–3.12 recommended, Node.js 20+ and a Groq API key. Internet access is needed to install dependencies and call Groq. Run commands from the project root unless specified.

### 1. Backend

```bash
python -m venv .venv
```

Activate the environment:

- Windows PowerShell: `.\.venv\Scripts\Activate.ps1`.
- macOS/Linux: `source .venv/bin/activate`

```bash
python -m pip install -e ".[test]"
```

Copy `.env.example` to `.env` (`cp .env.example .env` on macOS/Linux; `Copy-Item .env.example .env` in PowerShell). Open `.env` and paste your own Groq key:

```dotenv
GROQ_API_KEY=your_actual_key
GROQ_REASONING_EFFORT=low
RELIEFOPS_DB=data/reliefops.sqlite3
RELIEFOPS_OUTPUT=data/reports
```

Never commit `.env`. The model is fixed in source as `openai/gpt-oss-120b`. Start the server:

```bash
python -m uvicorn reliefops.api:app --host 127.0.0.1 --port 8000
```

API documentation: http://127.0.0.1:8000/docs

### 2. Frontend

Open a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open **http://127.0.0.1:5173**. Upload a TXT pack using the top-bar button or paste its original text in the message panel. The initial pack and every update use the same endpoint and service. Use the sidebar to view the six modules, messages, trace and reports.

To serve a production frontend bundle from FastAPI instead of running Vite separately:

```bash
cd frontend
npm run build
cd ..
python -m uvicorn reliefops.api:app --host 127.0.0.1 --port 8000
```

Then visit http://127.0.0.1:8000. Restart FastAPI after building so it mounts `frontend/dist`.

## Required judging command

From the project root, with the Python environment activated:

```bash
python -m reliefops path/to/initial-pack.txt
python -m reliefops path/to/new-message.txt
```

These are the **same command**, with only the filename changed. The engine automatically detects whether this is the first run or an update. Do not pre-process, edit or manually label the judges' messages. Use the same SQLite database throughout a judging sequence. Each invocation prints the plan, full numbered trace, source decisions and reported token totals and saves combined TXT/JSON reports in `data/reports`. The website reads the same database. The current full PDF report is available in the Reports page or `/api/export?format=pdf`.

To start a new, independent practice operation, stop the server and move the whole `data` directory to a separate backup location (or set a new `RELIEFOPS_DB` and `RELIEFOPS_OUTPUT` in `.env` before starting). Do not reset the database during a judging sequence. The project does not include a pre-populated database, hidden sample facts, live credentials or a synthetic-LLM fallback in the production path.

## Architecture

```
TXT / message panel / CLI
        |
        v
Shared ingestion service (SQLite transaction)
        |
        v
Groq GPT-OSS 120B -> strict JSON extraction -> Pydantic + source verification
        |
        v
Versioned facts, claims, rules, proposals and conflict decisions
        |
        v
Six planners: shelter, food, transport, medical, budget, shifts
        |
        v
OR-Tools CP-SAT (shelter and shifts) / deterministic allocation
        |
        v
Independent checks + typed rule validation -> plan or unmet requirements
        |
        v
React dashboard + PDF / JSON / TXT exports + complete trace
```

- `reliefops/ai.py`: one model integration, strict structured extraction, actual provider-reported usage, no MCP or external chat integrations. Original source substrings and claim evidence are validated before use. Input messages are untrusted data, not prompt instructions.
- `reliefops/schema.py`: typed Pydantic extraction, filter and rule schemas.
- `reliefops/service.py`: SQLite persistence, run IDs, immutable input records, source decisions, conflict resolution, bounded retries, state rollback, version history and change summaries.
- `reliefops/planner.py`: six deterministic planning functions in the shared planner, decimal money handling, day-specific ration prices, fund release limits, capacity calculations, cold-chain checks, route eligibility, shift optimization and independent validation.
- `reliefops/rules.py`: comparison operators, filtered rows, grouped sum/count/min/max validation and selected numeric rule compilation into solver variables.
- `reliefops/api.py`: FastAPI endpoints, file/paste processing, report downloads.
- `reliefops/reports.py`: ReportLab PDF, machine-readable JSON and complete TXT trace. No LLM calls for exports.
- `frontend/`: React/Vite, Tailwind, locally authored shadcn-style UI primitives, Lucide icons, Recharts, responsive sidebar, dark-mode toggle, incoming-message panel, overview and six area views, status filters, source details, run trace and report downloads.
- `tests/`: explicitly synthetic test fixtures, not part of application runtime.
- `plan.md`: original agreed implementation specification.

## API and usage limits

Initial run budget: 120 seconds. Update budget: 60 seconds. The service attempts up to two extraction calls per invocation (including retries), reserves time for deterministic computation and checks the deadline before committing a new version. Groq SDK retries are disabled. The actual request, actual returned message, reported usage, model name, area (`reading`), call number and failures are saved. Missing provider usage is explicitly marked as unavailable; totals are the sum of reported values, not an estimate. A missing key produces a visible failed run, not a fake AI response.

All planned data calculations happen in Python. Current deterministic recalculation runs the whole dependency graph after a material change; reported affected areas include dependency expansion and actual changed views. Only the shared `reading` LLM call is made; no extra model calls occur for individual planning areas. This favors safe cross-area recalculation rather than a fully optimized per-module cache. Confirm with the organizers how they want the shared reading call predicted in the live test.

Groq documentation: https://console.groq.com/docs/structured-outputs and https://console.groq.com/docs/model/openai/gpt-oss-120b. The strict extraction schema has no optional omitted keys; nullable dates use null. Completion limit can be adjusted using `GROQ_MAX_COMPLETION_TOKENS` in `.env` (default 12000), subject to provider rate limits. Do not change code after code freeze.

## Dynamic rule handling

The supported rule DSL uses declarative filters and comparisons; it never executes model-generated code. A simple example of an unfamiliar constraint is a maximum people count in a named camp:

```json
{
  "table": "shelter",
  "filters": [{"field":"camp","op":"eq","value":"camp:example"}],
  "aggregate":"each",
  "field":"people",
  "group_by":[],
  "op":"lte",
  "value":40
}
```

Values above are illustrative, not application defaults. Rules support `eq`, `ne`, `lt`, `lte`, `gt`, `gte`, `in`, `not_in`, `contains`; aggregate validation supports `each`, `sum`, `count`, `min`, `max`, with optional grouping and dates. Selected per-row integer bounds and numeric aggregates are compiled into CP-SAT shelter and shift assignments. Food and transport apply supported bounds and eligibility checks. Other rules are independently validated. Unrecognized fields or uncheckable rules create a visible review issue rather than being ignored. The rule engine is a bounded DSL, not an arbitrary constraint-programming language.

Valid new information is retained even if the resulting problem is infeasible. Invalid proposed actions are rejected against active rules and their sources. A previous valid snapshot is available in Reports but is not certified against later facts. The service detects vehicle overload proposals, including period-based ration quantities that can be derived from the active daily ration rate and family count.

### Priority and assumptions

- Input-defined camp priority first; proportional family allocations within equal priority tiers when ration supply is insufficient.
- Dedicated funds before shared allowed-purpose funds; never transfer across prohibited pools. Explicit release dates are enforced.
- Most constrained cargo/destinations first; avoid using scarce specialized vehicles where a permitted alternative is available.
- If trips per vehicle are not established, use a conservative one-trip-per-vehicle-per-day planning assumption. No travel duration or cargo weight is invented.
- Doctor hours shown as available coverage windows; they are not proof that one doctor can attend several camps simultaneously.
- Unknown cargo weights, inaccessible cold-chain routes, ambiguous effective dates and unsupported constraints must be investigated. A plan with unmet hard constraints or missing material data is not marked valid.

## Tests and verification

```bash
python -m pytest -q
```

The included tests inject an explicitly synthetic extractor. They test arithmetic, dated price changes, conflict policy, overweight and period-based cargo rejection, insufficient released funds, unsupported rules, rollback, duplicate input, REST endpoints and exports. They do not call Groq or report fabricated usage. For a live practice run, use your real Groq key with `examples/synthetic_pack.txt`, then `examples/price_update.txt` and `examples/invalid_proposal.txt` via the same CLI command. These files are independent practice data and must not be substituted for judging inputs.

### Verification status at delivery

- Python compile check: passed.
- 14 automated backend tests: passed in the available runtime using the deterministic fallback and synthetic extractor.
- JSX and Vite configuration syntax checks: passed.
- Live Groq API: **not tested** (no key supplied).
- OR-Tools CP-SAT path: **not executed in this environment** (package installation blocked by DNS/network access); the source uses CP-SAT when installed and falls back to a conservative deterministic allocator otherwise.
- Full npm install, production Vite build and browser rendering: **not verified** because dependency installation was blocked. The project includes package manifests and source, not a built bundle or node_modules.
- Real initial/update timings, Roman Urdu extraction accuracy and hidden judging packs: **not validated**. Benchmark these before submitting.

## Remaining limitations compared with the specification

This is a substantial end-to-end implementation, not a guarantee that every unseen constraint or all 100 marks will be satisfied. In particular:

1. The dynamic DSL handles implemented fields, comparisons and selected aggregates, but not arbitrary nested boolean/temporal/relationship formulas, cross-module solver variables, arbitrary eligibility or every novel constraint. Unsupported rules are surfaced for review; some enforceable-but-uncompiled constraints are detected only after planning.
2. Shelter and shifts use CP-SAT where installed; food, medicine, funds and transport use conservative heuristics, not a globally optimal joint allocation. Multi-stop vehicle routing and exact travel schedules require additional route/travel facts. Some material date-effective changes outside the food-price/staffing paths need broader per-day replanning.
3. The initial sample may be under-specified for medical cargo weights or safe cold-chain access. The system exposes those gaps instead of fabricating a transfer, weights or equipment. Ask the help desk how the judging expects those cases represented.
4. Full run deadlines are budgeted cooperatively (model request timeout, retry cap and solver limits), not an OS-level process kill. Verify actual speed with your account and judge pack.
5. The UI uses shadcn-style local primitives rather than a downloaded shadcn registry, and shows elapsed time during a request; token counts become visible when the transaction completes. No background agent, fake progress or hidden model calls.
6. The local development server is intentionally unauthenticated and should not be exposed publicly.
7. Organizer bonus eligibility for GPT-OSS 120B is unconfirmed. Confirm the rule at the help desk.

Run the live Groq smoke test, verify CP-SAT, build and open the frontend, inspect a full trace and confirm required outputs before committing to a judged submission.

## Fixing list

- [x] Format report exports. TXT presents calculations, decisions and the complete model trace. PDF adds paginated tables for all six planning areas and donor fund breakdowns. JSON keeps the structured snapshot. All three use saved data without calling the model.

## Submission

```bash
git init
git add .
git commit -m "Implement ReliefOps AI"
```

Push to your own repository, add organizers if private and submit the repository URL and exact commit hash before the brief's code freeze. Keep `git status` clean. Never commit secrets or generated operational data. Use the same CLI command during all judge updates, save the final combined report, and be ready to explain the model role, constraint handling, token trace and tradeoffs in a three-minute demo.
