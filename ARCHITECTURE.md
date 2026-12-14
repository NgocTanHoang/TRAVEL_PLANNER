# Vi Vu — System Architecture

Vi Vu is an **Agentic AI Travel Planning & Recommendation System** for Vietnam built on **Django 5 + Django REST Framework**, a **LangGraph multi-agent workflow**, a **Shared Service Layer**, and a **dual-theme (Dark/Light) workspace UI**.

---

## 1. System Overview & Module Boundaries

```mermaid
flowchart TB
    UI["Dual-Theme Frontend (Django Templates + Vanilla JS + Leaflet)"]
    API["Django 5 + DRF API Layer (/api/v1/*, /api/trips/*, /api/admin/ai-ops/*)"]
    Services["Shared Service Layer (vivu_backend/services/)"]
    Agents["LangGraph Multi-Agent Workflow (vivu_backend/agents/)"]
    DB[("SQLite / PostgreSQL (DIADIEM, TINHTHANH, LICHTRINH, AI_OPERATION_LOG)")]
    Vector[("ChromaDB Persistent Index (vietnam_places)")]

    UI -->|REST / SSE| API
    API --> Services
    API --> Agents
    Agents --> Services
    Services --> DB
    Services --> Vector
```

| Layer | Location | Responsibility |
| --- | --- | --- |
| **Frontend Workspaces** | `vivu_frontend/templates/`, `vivu_frontend/static/` | 4 canonical routes (`/planner`, `/explore`, `/trips`, `/assistant`), itinerary editor (`/accounts/itineraries/new/`, `/accounts/itineraries/<pk>/edit/`), and staff AI Ops console (`/admin/ai-ops/`). |
| **API & Views** | `vivu_backend/apps/api/`, `vivu_backend/apps/analytics/ai_ops_views.py`, `vivu_backend/apps/users/` | Request validation, rate limiting, ownership/staff guards, SSE streaming, and JSON serialization. |
| **Shared Service Layer** | `vivu_backend/services/` | Domain-agnostic retrieval, administrative normalization, grounding/ID hydration, quality scoring, and spatial route optimization shared across views and agents. |
| **Multi-Agent Graph** | `vivu_backend/agents/` | `LangGraph` orchestration across `transport_agent`, `flight_agent`, `accommodation_agent`, `activities_agent`, `budget_agent`, `planning_agent`, and `rag_agent`. |

---

## 2. Retrieve-First, ID Verification & SQLite Hydration (Anti-Hallucination)

Both `/assistant` (`ChatView`) and `/planner` (`PlanningAgent`) enforce a **Retrieve-First, Candidate-Set ID Verification & ID Hydration** pipeline so the LLM cannot invent non-existent POIs or alter canonical facts:

1. **Structured Constraint Extraction** (`services/assistant_grounding.py` -> `extract_query_constraints`):
   - Extracts `AssistantQueryConstraints` (`province`, `destination`, `category`, `max_price_vnd`, `radius_km`) deterministically prior to retrieval.
2. **Candidate Retrieval & Zero-Result Short-Circuit**:
   - Queries `HybridSearchService.search(...)` for active SQLite POIs (`trangThai='active'`).
   - If `0` active POIs match in `/assistant`, `ChatView` short-circuits immediately via `build_zero_result_response(...)` with relaxed-filter suggestions—never invoking the LLM.
3. **Pydantic Selection & Candidate-Set Intersection**:
   - `/assistant`: `parse_and_verify_llm_output(...)` validates `GroundedAssistantResponse(reply_text, selected_place_ids)` and intersects `selected_place_ids` against the exact candidate IDs retrieved in Step 2, stripping any hallucinated IDs.
   - `/planner`: `PlanningAgent._post_process_structured_output` + `_resolve_grounded_place` validates `FullTravelPlanOutput` and resolves every timeline stop to a verified `maDiaDiem` in the destination province.
4. **Canonical SQLite ID Hydration**:
   - `hydrate_places_from_sqlite(...)` queries `DiaDiem` + `HinhAnhDiaDiem` directly from SQLite to populate `name`, `address`, `city`, `category`, `lat`, `lng`, `estimated_cost_vnd`, `image`, and `rating_display`, overriding any mismatched text from the LLM.
5. **Timeouts & Deterministic Fallback**:
   - Assistant tool/LLM calls enforce `ASSISTANT_TOOL_TIMEOUT_SECONDS = 5.0` and `ASSISTANT_MAX_ITERATIONS = 3`.
   - On timeout, HTTP error, or malformed JSON, `/assistant` falls back deterministically to top-ranked `HybridSearchService` candidates hydrated from SQLite and records `status='fallback'` in `AI_OPERATION_LOG`.

---

## 3. Hybrid Retrieval & Administrative Normalization

Implemented in `vivu_backend/services/hybrid_search.py` and `vivu_backend/services/admin_normalization.py`:

- **Vietnamese Administrative Normalization**:
  - Supports **34 canonical province-level units** (2025/2026 restructuring) with **63 historical-to-canonical mappings** and **tourism-destination isolation** (e.g., *Phú Quốc* -> `Tỉnh An Giang` within island radius; *Đà Lạt* -> `Tỉnh Lâm Đồng`; *Hội An* -> `Thành phố Đà Nẵng`), keeping user-facing tourism labels accurate without corrupting administrative province codes.
- **Multi-Stage Hybrid Pipeline**:
  1. **Query Routing**: Classifies queries into `fast_lexical`, `hybrid_rrf`, or `hybrid_rerank`.
  2. **BM25 + Dense Vector**: Combines accent-folded Vietnamese BM25 lexical scoring with ChromaDB (`vietnam_places`) semantic similarity.
  3. **Metadata & Geo Filtering**: Applies province/destination isolation, category matching, budget caps (`max_price_vnd`), and Haversine radius filtering (`radius_km`).
  4. **Reciprocal Rank Fusion (RRF) & Reranking**: Fuses candidate lists and applies cross-encoder/heuristic reranking with explainable `match_reason` and `sources[]` provenance.

---

## 4. Spatial Clustering (KNN) & 2-opt TSP Route Optimization

Implemented in `vivu_backend/services/route_optimizer.py` and `vivu_backend/agents/utils/spatial_routing.py`, exposed via `POST /api/trips/<trip_id>/optimize-route/`:

1. **Multi-Day Spatial Clustering**: Groups itinerary stops with valid coordinates into `N` geographic day clusters using K-Means / KNN spatial balancing so stops in the same area are visited on the same day.
2. **2-opt TSP Sequencing**: Runs `2-opt` intra-day route optimization over Haversine distances (`distance_before_km -> distance_after_km`, `distance_saved_pct`) to eliminate zigzag backtracking.
3. **Graceful Partial-Coordinate Handling**: Stops missing valid coordinates are preserved cleanly without crashing and surfaced as UI coordinate warnings in the Itinerary Editor.

---

## 5. Non-Blocking AI Telemetry & Staff AI Ops Console

Implemented in `vivu_backend/apps/analytics/telemetry.py`, `apps/analytics/models.py` (`AIOperationLog` / `AI_OPERATION_LOG`), and `apps/analytics/ai_ops_views.py`:

- **Non-Blocking Dispatch**: `record_ai_operation(...)` writes telemetry asynchronously on background daemon threads in production (and synchronously during in-memory `:memory:` test runs), tracking `module`, `endpoint`, `provider`, `model_name`, `retrieval_mode`, `latency_ms`, `prompt_tokens`, `completion_tokens`, `estimated_cost_usd`, `tool_calls_count`, `tool_success_count`, `poi_grounding_rate`, `status` (`success` / `fallback` / `error`), and `trace_metadata`.
- **Staff-Only Console (`/admin/ai-ops/`)**:
  - Protected by staff authorization (`is_staff`).
  - Displays 6 live operational KPI cards, daily stacked volume chart, module/model/error distribution bars, filterable execution logs with `Escape`/focus-restored trace inspection modal (`#trace-modal`), and separated **Retrieval** vs. **2-opt Route Optimization** benchmark tabs backed by `vivu_backend/evaluation/results/latest_benchmark.json`.
