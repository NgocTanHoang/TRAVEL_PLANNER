# Vi Vu — Agentic AI Travel Planning & Recommendation System

Vi Vu is a Vietnamese travel planning and POI recommendation platform combining **Django 5 + DRF**, a **LangGraph multi-agent planner**, **Hybrid RAG retrieval (BM25 + ChromaDB + RRF + Reranking)**, **2-opt spatial route optimization**, and a **staff AI Operations & Evaluation console**.

See [`ARCHITECTURE.md`](ARCHITECTURE.md) for module boundaries, anti-hallucination ID hydration, retrieval fusion, and telemetry design.

---

## Core Capabilities

- **Retrieve-First, Anti-Hallucination Grounding (`/assistant` & `/planner`)**: Extracts structured constraints (`province`, `destination`, `category`, `max_price_vnd`, `radius_km`) before retrieval, verifies LLM-proposed `selected_place_ids` against retrieved candidates via Pydantic, hydrates canonical fields directly from SQLite `DIADIEM`, short-circuits 0-result queries, and logs real `poi_grounding_rate` telemetry.
- **Hybrid Search & Administrative Normalization (`/explore`)**: Combines BM25 lexical search, ChromaDB dense vectors, Reciprocal Rank Fusion (RRF), Haversine geo-filtering, and reranking across **34 canonical Vietnamese provinces** with tourism-destination isolation (*Phú Quốc*, *Đà Lạt*, *Hội An*, *Mũi Né*, *Vũng Tàu*).
- **Interactive Itinerary Editor & 2-opt Route Optimization (`/accounts/itineraries/new/`, `/accounts/itineraries/<pk>/edit/`)**: Drag-and-drop multi-day editor with live budget/coordinate warnings, save-first optimization gating, and `KNN + 2-opt TSP` route resequencing (`POST /api/trips/<id>/optimize-route/`).
- **AI Operations & Evaluation Console (`/admin/ai-ops/`)**: Staff-only observability dashboard with 6 live KPIs, daily volume & error distribution charts, filterable execution trace logs, and separated Retrieval vs. 2-opt Route benchmark tabs.

---

## Verified Data & Evaluation Benchmarks

Measured from [`vivu_backend/evaluation/results/latest_benchmark.json`](vivu_backend/evaluation/results/latest_benchmark.json) (generated `2026-12-08T07:52:41Z`):

- **Database & Vector Index Snapshot**: **52,866** total POIs (**52,825** active), **34** canonical province units, **18,293** ChromaDB embeddings.
- **Retrieval Benchmark** (**80** queries: 70 in-scope + 10 out-of-scope edge cases):

| Experiment | Recall@5 | Recall@10 | Precision@5 | MRR | nDCG@10 | ID Validity | P50 (ms) | P95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline 1: BM25 Keyword Only | 0.4082 | 0.4798 | 0.1114 | 0.4298 | 0.4084 | 100.00% | 125.17 | 270.64 |
| Baseline 2: Dense Vector Only (ChromaDB) | 0.0482 | 0.0482 | 0.0171 | 0.0405 | 0.0412 | 100.00% | 324.62 | 401.98 |
| Experiment 1: Hybrid Search (BM25 + Dense + RRF) | 0.3559 | 0.4117 | 0.0886 | 0.2755 | 0.2869 | 100.00% | 403.35 | 548.62 |
| **Experiment 2: Hybrid + Metadata/Geo Filter + Reranking** | **0.4921** | **0.5592** | **0.1629** | **0.4452** | **0.4441** | **100.00%** | **381.86** | 8712.59 |

- **Spatial Route Optimization Benchmark** (**20** sample itineraries / **59** days evaluated):
  - **Average Daily Distance**: `243.64 km` (unoptimized) → `36.95 km` (optimized) (**-84.84%**)
  - **Total Distance**: `14,375.04 km` → `2,179.89 km`
  - **Optimization Latency**: `5.56 ms` average (`16.05 ms` P95)

---

## Live UI Showcase (Dark & Light Themes)

### Homepage (`/`)
| Dark Mode | Light Mode |
| --- | --- |
| ![Homepage Dark](docs/screenshots/01_home_dark.png) | ![Homepage Light](docs/screenshots/01_home_light.png) |

### Explore Workspace (`/explore`)
| Dark Mode | Light Mode |
| --- | --- |
| ![Explore Dark](docs/screenshots/02_explore_dark.png) | ![Explore Light](docs/screenshots/02_explore_light.png) |

### Itinerary Editor (`/accounts/itineraries/new/`)
| Dark Mode | Light Mode |
| --- | --- |
| ![Itinerary Editor Dark](docs/screenshots/03_itinerary_editor_dark.png) | ![Itinerary Editor Light](docs/screenshots/03_itinerary_editor_light.png) |

### Vivu AI Assistant (`/assistant`)
| Dark Mode | Light Mode |
| --- | --- |
| ![Vivu AI Dark](docs/screenshots/04_assistant_dark.png) | ![Vivu AI Light](docs/screenshots/04_assistant_light.png) |

### Staff AI Operations Console (`/admin/ai-ops/`)
| Live Telemetry (Dark) | Live Telemetry (Light) |
| --- | --- |
| ![AI Ops Dark](docs/screenshots/05_ai_ops_dark.png) | ![AI Ops Light](docs/screenshots/05_ai_ops_light.png) |

| Benchmark Tabs (Dark) | Benchmark Tabs (Light) |
| --- | --- |
| ![AI Ops Benchmark Dark](docs/screenshots/06_ai_ops_benchmark_dark.png) | ![AI Ops Benchmark Light](docs/screenshots/06_ai_ops_benchmark_light.png) |

---

## Local Quickstart (SQLite + `.venv`, Zero Redis Required)

```powershell
# 1. Create & activate virtual environment (Python 3.11)
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# 2. Configure local SQLite environment (PowerShell)
Copy-Item .env.example .env
$env:DEBUG="True"
$env:DJANGO_SECRET_KEY="local-dev-secret-key"
$env:DATABASE_ENGINE="django.db.backends.sqlite3"
$env:SQLITE_DB_PATH="$PWD\vivu_backend\vivudb.sqlite3"
$env:CHROMA_HOST=""
$env:CHROMA_PERSIST_DIRECTORY="$PWD\vivu_backend\vector_db"
$env:REDIS_URL=""

# 3. Migrate & run server
python vivu_backend/manage.py migrate
python vivu_backend/manage.py runserver
```

Open `http://127.0.0.1:8000/`. Configure an LLM key (`GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, or `OPENAI_API_KEY`) in `.env` if testing live LLM generation; retrieval and deterministic fallbacks work offline.

- `REDIS_URL=` (Optional — leave empty for single-process in-memory run state & cache; set for multi-worker deployment).

---

## Verification & Evaluation Commands

Run from `vivu_backend/` inside `.venv`:

```powershell
# Django system check
..\.venv\Scripts\python.exe manage.py check

# Full SQLite test suite (73 tests)
..\.venv\Scripts\python.exe manage.py test apps/api/tests tests.test_save_travel_plan_view --verbosity=2

# Re-run Retrieval & 2-opt Route Optimization benchmark
..\.venv\Scripts\python.exe manage.py run_ai_eval
```
