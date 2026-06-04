# Freight Bill Processing System

An agentic system that ingests carrier freight bills, matches them against contracts/shipments/BOLs in a graph, validates charges with deterministic rules, computes a confidence score, and either auto-approves or pauses for human ops review.

Youtube Demo - https://youtu.be/izkLlFea-Vk 

Built with FastAPI, Postgres, NetworkX, LangGraph, LangChain (OpenAI).

## Quick Start

**Prerequisites:** Python 3.12+, a running Postgres instance, and `curl` for testing the API.

### Setup (first time)

```bash
# 1. Create a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Install all dependencies
pip install -r requirements.txt

# 3. Create the database (run once)
psql -h localhost -U postgres -c "CREATE DATABASE freight_db;"
```

### Start the server

```bash
source .venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Uvicorn is the ASGI server — it's the process that actually handles HTTP requests and makes your FastAPI code accessible over the network. It's installed automatically from `requirements.txt`, so you don't need to install anything extra.

The database URL defaults to `postgresql+asyncpg://postgres@localhost:5432/freight_db`. If your Postgres setup differs, override it:

```bash
DATABASE_URL="postgresql+asyncpg://user:password@host:5432/dbname" uvicorn app.main:app --host 0.0.0.0 --port 8000
```

On startup the server:
1. Creates all required tables
2. Loads seed data from `seed_data.json` (5 carriers, 8 contracts, 7 shipments, 7 BOLs)
3. Initializes the LangGraph agent with Postgres checkpointing
4. Starts listening on port 8000

You should see `Application startup complete.` when ready.

### Optional: LLM features

Set `OPENAI_API_KEY` in your environment for carrier name fuzzy matching and LLM-generated decision explanations:

```bash
export OPENAI_API_KEY="sk-..."
```

Without it, the system still works — carrier matching falls back to exact string comparison and explanations are omitted. All validation logic (weight, rate, dates, over-billing) is deterministic and never touches the LLM.

### Reset for a fresh run

```bash
psql -h localhost -U postgres -c "DROP DATABASE freight_db;" -c "CREATE DATABASE freight_db;"
# Then restart uvicorn
```

### Ingest a freight bill

```bash
curl -X POST http://localhost:8000/freight-bills \
  -H "Content-Type: application/json" \
  -d '{
    "id": "FB-2025-101",
    "carrier_id": "CAR001",
    "carrier_name": "Safexpress Logistics",
    "bill_number": "SFX/2025/00234",
    "bill_date": "2025-02-15",
    "shipment_reference": "SHP-2025-002",
    "lane": "DEL-BLR",
    "billed_weight_kg": 850,
    "rate_per_kg": 15.00,
    "base_charge": 12750.00,
    "fuel_surcharge": 1020.00,
    "gst_amount": 2479.00,
    "total_amount": 16249.00
  }'
```

### Check a bill's state

```bash
curl http://localhost:8000/freight-bills/FB-2025-101 | python3 -m json.tool
```

### Review queue

```bash
curl http://localhost:8000/review-queue | python3 -m json.tool
```

### Submit a reviewer decision

```bash
curl -X POST http://localhost:8000/review/FB-2025-102 \
  -H "Content-Type: application/json" \
  -d '{"decision": "approve", "notes": "Rate matches CC-2025-SFX-003"}'
```

## Architecture

```
                    ┌─────────────────────────┐
                    │      FastAPI (uvicorn)    │
                    │                           │
          ──────────│  POST /freight-bills     │──────────
                    │  GET  /freight-bills/{id}│
                    │  GET  /review-queue      │
                    │  POST /review/{id}       │
                    └──────────┬───────────────┘
                               │
                    ┌──────────▼───────────────┐
                    │     LangGraph Agent      │
                    │                           │
                    │  Duplicate → MatchCarrier │
                    │  → MatchContract          │
                    │  → MatchShipment → BOL    │
                    │  → Validate → Confidence  │
                    │  → Route: ┌─ Approve      │
                    │           ├─ Dispute      │
                    │           └─ interrupt()  │
                    │              → Reviewer   │
                    └──────────┬───────────────┘
                               │
                    ┌──────────▼───────────────┐
                    │      Data Layer          │
                    │                           │
                    │  ┌─────────────────┐     │
                    │  │ NetworkX Graph  │     │
                    │  │ carrier→contract│     │
                    │  │ →lane→shipment  │     │
                    │  │ →BOL→freight_bill│    │
                    │  └─────────────────┘     │
                    │  ┌─────────────────┐     │
                    │  │   Postgres      │     │
                    │  │ (source of truth)│    │
                    │  └─────────────────┘     │
                    └──────────────────────────┘
```

## Schema Design

### Why Relational + Graph

The assignment's data has two fundamentally different access patterns:

1. **CRUD and reporting** — "What's the state of bill FB-2025-103?" "How many bills are awaiting review?" — These are natural SQL queries. Postgres handles them efficiently with ACID guarantees and JSONB for semi-structured data like evidence trails and confidence breakdowns.

2. **Entity traversal and relationship discovery** — "Given carrier X, lane Y, and date Z, which active contracts apply?" "Which BOLs belong to this shipment?" — These are graph problems. Modeling them as SQL JOINs is possible but verbose and misses the point of graph reasoning.

So I use **both**: Postgres stores every entity row as the source of truth, and NetworkX builds an in-memory directed graph from those rows at startup (and refreshes on mutation). The agent's matching logic queries the graph, not raw SQL, so the code reads like the mental model: "follow the CONTRACT edge from CARRIER, filter by lane and date range."

### Tables

| Table | Purpose | Key columns |
|---|---|---|
| `carriers` | Registered carriers | `id`, `name`, `carrier_code`, `gstin` |
| `carrier_contracts` | Agreements with rate cards | `id`, `carrier_id`, `effective_date`, `expiry_date` |
| `contract_rate_cards` | Per-lane pricing (1:M from contract) | `lane`, `rate_per_kg`, `fuel_surcharge_percent`, `revised_on`, `unit` |
| `shipments` | Actual logistics movements | `id`, `carrier_id`, `contract_id`, `lane`, `shipment_date`, `total_weight_kg` |
| `bills_of_lading` | Delivery proof records | `id`, `shipment_id`, `actual_weight_kg`, `delivery_date` |
| `freight_bills` | Incoming invoices + agent decisions | `id`, `carrier_id`, `bill_number`, `lane`, `billed_weight_kg`, `status`, `decision`, `confidence_score`, `evidence` (JSONB), `validation_results` (JSONB), `llm_explanation` |

### Graph Model (NetworkX)

```
Nodes (typed as "TYPE:id"):
  CARRIER:CAR001    CARRIER:CAR002    ...    CARRIER:CAR005
  CONTRACT:CC-2024-SFX-001  ...  CONTRACT:CC-2024-VRL-001
  SHIPMENT:SHP-2025-001    ...    SHIPMENT:SHP-2025-007
  BOL:BOL-2025-001         ...    BOL:BOL-2025-007
  FREIGHT_BILL:FB-2025-101 ...    FREIGHT_BILL:FB-2025-110

Directed edges:
  CARRIER    → CONTRACT       (HAS_CONTRACT)
  SHIPMENT   → CONTRACT       (USES_CONTRACT)
  BOL        → SHIPMENT       (FOR_SHIPMENT)
  FREIGHT_BILL → CARRIER      (FROM_CARRIER)
  FREIGHT_BILL → SHIPMENT     (REFERENCES)
```

Traversal is done with the `GraphQueries` class wrapping NetworkX adjacency lookups. The graph is small (hundreds of nodes), so in-memory is fast and simple.

## Agent Decision Flow

### 1. Ingest & Persist
Freight bill is saved to Postgres. Graph edges are added: `FREIGHT_BILL → CARRIER` and (if shipment reference exists) `FREIGHT_BILL → SHIPMENT`.

### 2. Deduplication
Checks if a bill with the same `bill_number` + `carrier_id` already exists. If yes → immediate DISPUTE.

### 3. Carrier Matching
- If `carrier_id` is present and found in the graph → exact match.
- If only `carrier_name` is given → exact string match first, then **LLM fuzzy matching** against known carriers. The LLM normalizes names like "Safe Express Logistics" → "Safexpress Logistics" and returns a confidence score.
- If no match (genuinely unknown carrier like "Gati KWE Logistics") → route to human review.

### 4. Contract Matching
Traverses `CARRIER → CONTRACT` edges, then filters by:
1. **Lane match** — contract rate card covers the bill's lane
2. **Date range** — contract was active on the bill date
3. **Rate disambiguation** — if multiple contracts overlap, the one whose `rate_per_kg` matches the billed rate wins
4. **Recency** — if still ambiguous, the most recently effective contract is preferred

### 5. Shipment & BOL Matching
- If `shipment_reference` is set → exact match by ID
- Otherwise → search shipments by carrier + lane, preferring exact date matches
- BOLs are found by traversing `SHIPMENT ← BOL` edges

### 6. Deterministic Validation
Seven pure-function checks (no LLM, no I/O):

| Check | What it validates |
|---|---|
| **Duplicate** | Same bill_number + carrier already processed |
| **Contract active** | Bill date falls within effective/expiry range |
| **Weight** | Billed weight vs BOL actual weight (5% tolerance) |
| **Rate** | Billed rate/kg vs contract rate/kg (5% tolerance) |
| **Over-billing** | Sum of all bills for a shipment doesn't exceed total weight |
| **Fuel surcharge** | Billed surcharge matches contract fuel % (accounting for revisions) |
| **Unit reconciliation** | FTL contracts billed per-kg are validated against alternate rates |

### 7. Confidence Scoring (0-100)

Weighted additive model. Each factor contributes independently:

| Factor | Max | Scoring logic |
|---|---|---|
| Carrier match quality | 20 | Exact ID=20, exact name=15, fuzzy LLM=10, none=0 |
| Contract match quality | 25 | Unambiguous=25, rate-disambiguated=18, ambiguous=5 |
| Shipment match quality | 15 | Explicit reference=15, inferred=8, none=0 |
| Weight validation | 20 | Exact=20, ≤3%=15, ≤5%=10, ≤10%=5, >10%=0 |
| Rate validation | 20 | Exact=20, ≤2%=15, ≤5%=10, ≤10%=5, >10%=0 |

**Thresholds** (configurable via `app/config.py`):
- **>85**: AUTO-APPROVE
- **60–85**: FLAG FOR HUMAN REVIEW
- **<60**: AUTO-DISPUTE

**Critical flags override**: duplicates and over-billing cap the score regardless of other factors.

### 8. Decision Output

The agent records everything — matched entities, validation results, confidence breakdown, evidence trail, and LLM-generated explanation — in the `freight_bills` row. Every decision is fully auditable.

## LLM Usage

The LLM (ChatOpenAI via LangChain) is used in two places where it adds value that deterministic code can't easily replicate:

### 1. Carrier Name Normalization (fuzzy matching)
When a bill arrives with a carrier name that doesn't exact-match any registered carrier, the LLM does fuzzy matching. For example, "Safe Express Logistics" → "Safexpress Logistics". The LLM returns a confidence score for the match. Genuinely unknown carriers (e.g. "Gati KWE Logistics") are correctly left unmatched and escalated to human review.

### 2. Decision Explanation Generation
After every processing run, the LLM reads the evidence trail (all validation results, match decisions, and confidence breakdown) and produces a 1-2 sentence natural language summary. This is stored in the `llm_explanation` field and returned in API responses. It gives ops reviewers a quick, readable summary without needing to parse the raw evidence array.

All **validation is deterministic** — weight tolerance, rate deviation, date ranges, over-billing checks. None of it touches the LLM. If no API key is set, the system still works: carrier matching falls back to exact string comparison and explanations are simply omitted.

## Human-in-the-Loop

When confidence falls in the 60–85 range (or a carrier/contract can't be matched), the LangGraph agent calls `interrupt()`, which:

1. Pauses the graph execution
2. Persists the current state via the Postgres checkpointer
3. Sets the bill status to `AWAITING_REVIEW`

The bill appears in `GET /review-queue`. A human ops reviewer submits:

```bash
POST /review/FB-2025-102
{"decision": "approve", "notes": "Checked with carrier — correct rate"}
```

This calls `graph.ainvoke(Command(resume=...), config)`, which:
1. Loads the checkpointed state from Postgres
2. Resumes execution from the `interrupt()` call
3. Injects the reviewer's decision into the state
4. Routes to the final decision node (APPROVE or DISPUTE)
5. Generates a new LLM explanation for the final decision

The thread ID for checkpointing is the bill ID — state is always scoped to a single freight bill.

## Handling the Seed Data Scenarios

| Bill | Scenario | Expected outcome |
|---|---|---|
| FB-101 | Clean match | Auto-approve (score 100) |
| FB-102 | Ambiguous — 3 overlapping contracts, no shipment ref | Flag for review (contract disambiguated by rate matching CC-2025-SFX-003, but weight deviation + inferred shipment → score 73) |
| FB-103 | Partial delivery — 800 kg remaining of 2000 kg | Auto-approve if weight+billing checks pass |
| FB-104 | Over-billing — 1500 kg claimed when 2000 kg already accounted | Dispute (critical over-billing flag caps score at 40) |
| FB-105 | Rate drift 8.75% above contract | Flag for review (rate deviation >5% → score 85) |
| FB-106 | Expired contract — bill date after only matching contract expired | Dispute (contract inactive + rate can't be validated → score 53) |
| FB-107 | Unit mismatch FTL vs per-kg | Flag for review (alternate rate matches but unit difference → score 80) |
| FB-108 | Fuel surcharge revision correctly applied (18% not 12%) | Auto-approve (score 100) |
| FB-109 | Duplicate of FB-101 | Auto-dispute (duplicate flag → score 0) |
| FB-110 | Unknown carrier Gati KWE | Flag for review (LLM confirms no match → score 0) |

## Trade-offs

### Graph in memory vs dedicated graph DB
NetworkX is simple, zero-ops, and fast at this scale. In a production system with millions of entities, I'd use Neo4j or an edge-table approach with recursive CTEs for graph traversal. But for this assignment, NetworkX keeps the footprint small and the code easy to read.

### Confidence scoring: weighted additive vs ML
A simple weighted sum is transparent, debuggable, and doesn't need training data. You can look at the breakdown and see exactly why a score is what it is. A trained model would potentially be more accurate but less explainable.

### Synchronous matching before LangGraph
I run graph traversal (carrier/contract/shipment/BOL matching) *before* invoking the LangGraph agent. This keeps LangGraph focused on its strength — stateful workflow with checkpoints and interrupts — rather than using it as a data access layer. The matching is deterministic and fast; LangGraph orchestrates validation, confidence, and the HITL loop.

### LLM for explanations, not validation
The LLM summarizes decisions in natural language. It does not participate in validation — comparing two numbers doesn't require a language model. This keeps the core logic deterministic, testable, and independent of API availability.

