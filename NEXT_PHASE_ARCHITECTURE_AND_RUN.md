# TASK: Unify Routes, TravelPreferences, Shared Service Layer, Safe Action-Proposal Agent & Live Project Verification for Vi Vu (`TRAVEL_PLANNER`)

You are a Principal Full-Stack Engineer and AI Systems Architect.
Build on the current verified working tree (35/35 SQLite tests passing, dark-mode default, 4 workspaces, 34 provinces, 20,760 POIs, 15,603 Chroma embeddings, KNN + 2-opt routing intact). Do NOT regress any existing tests, UI polish, or spatial algorithms.

---

## PHASE 1: Official 4-Route Sitemap & Account Dropdown Alignment

1. **Standardize Canonical Routes**:
   - Ensure the 4 primary navigation tabs resolve to these exact official URLs (while preserving legacy routes via clean redirects/aliases so no existing tests or links break):
     - `Tạo lịch trình` (Trip Planner) -> `/planner`
     - `Khám phá` (Explore) -> `/explore`
     - `Chuyến đi` (My Trips) -> `/trips`
     - `Vivu AI` (Vivu AI) -> `/assistant`
2. **Verify Authenticated User Dropdown**:
   - Confirm the top-right avatar dropdown includes working routes/views for `Hồ sơ cá nhân`, `Địa điểm yêu thích`, `Bộ sưu tập đã lưu`, `Sở thích du lịch`, `Thông báo`, `Cài đặt tài khoản`, `Quyền riêng tư & bảo mật`, `Trợ giúp & hỗ trợ`, and `Đăng xuất`.

---

## PHASE 2: `TravelPreferences` Model & Cross-Module Personalization

1. **Database Model & API (`apps/users/` & `apps/api/`)**:
   - Create/extend a `TravelPreferences` model linked `OneToOneField` to `User` storing:
     - `travel_style` (e.g., relaxed, adventure, cultural, luxury, budget)
     - `budget_tier` / `default_budget_vnd`
     - `culinary_preferences` (dietary restrictions, local street food, seafood, vegetarian, etc.)
     - `preferred_transport` (motorbike, car/taxi, flight, public transit, walking)
     - `pace` (slow, balanced, packed)
   - Generate and apply clean Django migrations.
   - Expose `GET/PUT /api/users/preferences/` and wire it to the `Sở thích du lịch` UI page/modal under the account dropdown.
2. **Inject Preferences Automatically**:
   - Pre-fill defaults in `/planner` (Trip Planner) when an authenticated user starts a new trip.
   - Automatically inject the user's saved `TravelPreferences` into the `/assistant` (Vivu AI) system context without requiring extra LLM tool calls.

---

## PHASE 3: Shared Service Layer & Safe "Read-Only Agent + Action Proposal" Architecture

Avoid duplicating business logic between `/planner` (GUI) and `/assistant` (Conversational UI), and prevent LLM mutations from corrupting DB state or slowing down the web app.

1. **Extract / Consolidate Shared Services (`vivu_backend/services/`)**:
   - `PlaceSearchService`: Unified POI search & filtering (province, category, max cost, rating, fast in-memory/SQL **Haversine** distance calculation in milliseconds—do NOT call external OSRM during candidate search).
   - `TripService`: Unified read/update/duplicate/status logic for trips and daily activities.
   - `PreferenceService`: Read/write user `TravelPreferences`.
   - `PlannerPipelineService`: Wraps existing KNN/K-Means clustering + 2-opt routing + LLM scheduling pipeline.
2. **Implement Safe Tool Calling with Action Proposals (Level 1)**:
   - Restrict Vivu AI to **Read-Only, coarse-grained tools** (e.g., `get_trip_summary`, `search_places_nearby`, `propose_replace_activity`).
   - **Hard Performance & Stability Guardrails**:
     - `max_iterations = 3` per chat turn.
     - `timeout = 5s` per tool call with graceful fallback to a clean text response (never crash with HTTP 500 or block other pages).
     - **ID Verification Gate**: Before returning any `proposal` JSON to the frontend, deterministically verify in Python that every `place_id`, `trip_id`, and `activity_id` exists in the relational DB and belongs to the authorized user. Strip or reject hallucinated IDs.
   - **Proposal Payload & Frontend Confirmation Flow**:
     - For commands like *"Thay nhà hàng ngày thứ hai bằng một quán ăn gần khách sạn, giá dưới 200k"*, `/assistant` returns a structured JSON `proposal` alongside the text reply (e.g., `action: "replace_activity"`, `trip_id`, `day`, `old_activity_id`, and verified `candidates` with `place_id`, `name`, `distance_km`, `est_cost_vnd`).
     - Render an interactive **Action Proposal Card** in `/assistant` showing candidate options and a **"Xác nhận thay đổi"** button.
     - Clicking **"Xác nhận thay đổi"** calls the deterministic REST endpoint (e.g., `PATCH /api/trips/<trip_id>/activities/<activity_id>/`), updates the DB safely, recalculates trip cost/2-opt route if needed, and displays a confirmation state.

---

## PHASE 4: Automated Testing & Regression Verification

1. Run `python vivu_backend/manage.py check` (must report 0 issues).
2. Add unit and integration tests covering:
   - Canonical routes (`/planner`, `/explore`, `/trips`, `/assistant`) returning HTTP 200.
   - `TravelPreferences` CRUD and automatic injection into planner/assistant context.
   - `PlaceSearchService` Haversine distance filtering (fast, no external network calls).
   - Vivu AI Action Proposal generation, **ID Verification Gate** (rejecting fake `place_id`), tool timeout fallback, and deterministic `PATCH` commit upon user confirmation.
3. Run the entire SQLite test suite inside `.venv` and ensure **100% pass** (all 35 existing tests + all new tests).

---

## PHASE 5: Launch & Live Smoke-Test the Project

1. **Start the Application Locally**:
   - Verify migrations are applied (`manage.py migrate`), static files are ready, and the populated ChromaDB path (`vivu_backend/vector_db` with `15,603` embeddings) is actively connected.
   - Start the local Django server on `http://127.0.0.1:8000` (in background or dedicated test runner) and run a live end-to-end smoke test (via Edge/headless browser or HTTP client):
     - Confirm `/`, `/planner`, `/explore`, `/trips`, `/assistant` all return HTTP 200 with 0 console errors and 0 broken images.
     - Verify `/explore` returns real POIs from the `20,760` local dataset and renders keyless dark map tiles cleanly.
     - Verify the `TravelPreferences` save flow and the `/assistant` Action Proposal -> Confirm `PATCH` flow end-to-end.
2. **Stop temporary background test server cleanly (or leave clear start command)** and output a concise verification table:
   - Test pass counts & execution time
   - Verified routes & live HTTP status
   - Exact PowerShell command to launch the app locally so I can test it immediately in my browser.