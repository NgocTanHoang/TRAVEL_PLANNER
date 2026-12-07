# MASTER SPECIFICATION: UI/UX Overhaul, 4-Module Architecture, Branding Unification & Map/Data Fixes for Vi Vu (`TRAVEL_PLANNER`)

You are a Principal Full-Stack Engineer and Design Systems Architect.
Your goal is to refactor the frontend experience, unify branding under **Vi Vu**, fix critical map/data/visual defects, and align the entire application into 4 cohesive core modules while preserving all verified backend algorithms and passing tests.

## Design Philosophy & Visual References
Adopt strict high-craft UI/UX engineering discipline inspired by `meta/astryx` (semantic design tokens, disciplined surface hierarchy), `erkamyaman/unslop-anything` (zero generic AI-slop aesthetics, no excessive neon glow, no cluttered decorative cards, intentional whitespace and crisp typography), and `voltagent/awesome-design-md` (structured `DESIGN.md` token discipline).
- **Dark Mode First**: Set **Dark Mode** as the default theme across the entire site (matte slate/obsidian surfaces, subtle hairline borders, restrained emerald/teal accents, crisp high-contrast Vietnamese typography). Keep Light Mode supported cleanly via toggle, but ensure Dark Mode is the flagship experience.
- **Preserve the Hero Section Layout**: Keep the current Landing Page Hero section composition and visual hierarchy intact, only fixing branding text, contrast, and navbar integration.

---

## PHASE 0: Pre-Flight Backend Alignment & Algorithm Preservation

1. **Unify ChromaDB Path**:
   - Inspect why `vivu_backend/vector_db` holds `15,603` embeddings while default `vector_db_data` holds `0`. Standardize the default vector DB path in `settings.py` and `.env.example` so the running app immediately loads the populated `15,603` embeddings and `20,760` POIs (`34` provinces) without manual workarounds.
2. **Preserve Deterministic Spatial Algorithms**:
   - Strictly preserve the existing **KNN / K-Means spatial clustering** and **2-opt TSP route optimization** modules in `vivu_backend/tools/` and `agents/`. Do NOT replace deterministic clustering or 2-opt routing with raw LLM sorting. Ensure the Trip Planner hybrid pipeline runs: Retrieval -> Spatial Clustering -> 2-opt Route Optimization -> LLM Time-Slot & Description Generation (Pydantic structured output).
3. **Create `DESIGN.md`**:
   - Document the unified Vi Vu design tokens (color palette for dark/light surfaces, typography scale, spacing, border radius, elevation, component rules) at the project root or `vivu_frontend/DESIGN.md`.

---

## PHASE 1: Global Branding, Navbar Restructuring, User Dropdown & Footer Redesign

1. **100% Branding Unification ("Vi Vu")**:
   - Search and replace every remaining reference to `"Atlas"`, `"Atlas AI"`, `"Vi Vu Atlas"`, `"Atlas Itinerary Engine"`, `"Atlas Online"`, and `"Mission Control"` across all templates, JS, and CSS files with **Vi Vu** (e.g., *"Khám phá Việt Nam cùng Vi Vu AI"*, *"Tại sao chọn Vi Vu?"*, *"Hãy để Vi Vu mở lối"*).
2. **Restructure Global Navbar (Clean, Single-Row, Sticky Glass Header)**:
   - **Left**: Minimalist **Vi Vu** brand mark + wordmark (transparent SVG/monochrome styling that blends seamlessly into dark/light backgrounds—no boxy borders). Clicking navigates to Landing Page (`/`).
   - **Center (Exactly 4 Primary Navigation Tabs)**:
     1. **Tạo lịch trình** (Trip Planner)
     2. **Khám phá** (Explore)
     3. **Chuyến đi** (My Trips)
     4. **Vivu AI** (AI Travel Agent)
   - **Right**:
     - Theme toggle button (Dark default / Light).
     - **Guest state**: Clean `Đăng nhập` and `Đăng ký` actions.
     - **Authenticated state**: Circular User Avatar button in the top-right corner. Clicking opens a polished, accessible dropdown menu (styled cleanly for Dark Mode & Light Mode) with the exact structure below:
       - **Header**: User avatar, display name (`Người dùng` / actual username), subtitle (`Tài khoản cá nhân` or user email).
       - **Menu Items** (with crisp minimal outline icons and working routes/modals):
         1. `Hồ sơ cá nhân` (Profile)
         2. `Địa điểm yêu thích` (Favorite Places)
         3. `Bộ sưu tập đã lưu` (Saved Collections)
         4. `Sở thích du lịch` (Travel Preferences)
         5. `Thông báo` (Notifications)
         6. `Cài đặt tài khoản` (Account Settings)
         7. `Quyền riêng tư & bảo mật` (Privacy & Security)
         8. `Trợ giúp & hỗ trợ` (Help & Support)
       - **Divider**
       - **Footer Action**: `Đăng xuất` (subtle muted-red/danger styling).
3. **Redesign Global Footer**:
   - Remove the jarring white square box around the Vi Vu logo. Use a clean transparent/dark-native logo lockup.
   - Reorganize into a balanced, restrained 4-column layout: Brand summary (Vi Vu - Du lịch Việt Nam), 4 Core Modules links, Support & Legal links, and Open-Data Attribution (*OpenStreetMap / Geofabrik & Wikipedia*). Keep height compact and typography sharp.

---

## PHASE 2: Critical Visual, Map & Asset Bug Fixes

1. **Fix `API KEY REQUIRED` Map Tiles (Explore & Trip Planner)**:
   - Replace the broken map tile provider requiring an API key with a **free, keyless tile provider**:
     - Dark Mode default: CartoDB DarkMatter (`https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png`) with proper OpenStreetMap/CARTO attribution.
     - Light Mode: CartoDB Voyager (`https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png`) or standard OpenStreetMap tiles.
   - Ensure map tiles dynamically switch when the user toggles Dark/Light mode.
2. **Fix Mismatched Stock Images**:
   - Replace the irrelevant laptop/office stock photos on the Landing Page ("Hạ Long", "Hội An"), the wrong coastal image on "Sa Pa", and the laptop image on the Login page with authentic, high-resolution Vietnam travel photography (or clean local static assets with proper dark gradient overlays for text legibility).
3. **Replace Hardcoded Counts & Fix Dark Mode Contrast Defects**:
   - Replace hardcoded `1289+` POI text on the Explore page with live database counts from backend context (displaying the real `20,760+` POIs and `34` provinces).
   - Fix the "Lưu ý địa phương" card on the Explore page so it uses a refined dark surface with subtle amber accent border instead of a blinding light-cream box.
   - Fix cramped column spacing in the Trip Planner Step 1 form so inputs, route summary, and weather preview cards breathe cleanly across desktop and mobile viewports.

---

## PHASE 3: Implement & Polish the 4 Core Functional Modules

Ensure each of the 4 navbar tabs maps to a cohesive, functional view backed by existing/extended Django REST APIs:

1. **Module 1: Tạo lịch trình — Trip Planner**
   - Support both **AI-generated itineraries** (using the 4-step wizard + hybrid KNN/2-opt/LLM pipeline) and **manual itinerary building/editing**.
   - Inputs: origin, destination, travel dates, budget, travel style/interests.
   - Display optimized route and travel times between stops (powered by backend 2-opt + routing logic).
   - Add **Drag & Drop reordering** of activities within and across days, automatically recalculating daily/total estimated costs.
   - Interactive split-view or synchronized **Leaflet map** displaying numbered markers and daily route polylines.

2. **Module 2: Khám phá — Explore (Google Maps-Style Discovery)**
   - Refactor into a spacious, Google Maps-inspired interactive map workspace (collapsible search/filter sidebar + live interactive map + slide-over place detail drawer).
   - Search POIs by name, province, or area.
   - Category quick-filters: `Nhà hàng` (Restaurants), `Khách sạn` (Hotels), `Khu vui chơi` (Entertainment), `Danh lam thắng cảnh` (Landmarks).
   - Advanced filters: distance/radius, minimum rating, estimated cost level.
   - Place detail panel: photos, address, opening hours, rating, Wikipedia/DB description, **"Lưu yêu thích" (Save to Favorites)** button, and **"Thêm vào lịch trình" (Add directly to an existing/draft trip)** action.

3. **Module 3: Chuyến đi — My Trips (Trip Lifecycle Management)**
   - Create a dedicated dashboard organizing user itineraries into 4 clear lifecycle tabs:
     - `Bản nháp` (Draft)
     - `Sắp tới` (Upcoming)
     - `Đang diễn ra` (Active)
     - `Đã hoàn thành` (Completed)
   - Full trip actions: **Edit**, **Duplicate (Sao chép)**, **Delete**, **Shareable link** (copy public/read-only share URL), and **Export to PDF** (clean print-styled PDF export).
   - Include an **Actual Expense vs. Estimated Budget tracker** and daily checklist/progress bar per trip.

4. **Module 4: Vivu AI — AI Travel Agent**
   - Natural language conversational workspace connected to the RAG + ChromaDB (`15,603` embeddings) + personal trip context backend.
   - Support destination consultation, side-by-side place search & comparison cards, retrieving the user's saved trips as conversation context, creating/adjusting itineraries directly via chat commands, and suggesting weather-aware indoor alternatives.
   - Add **Conversation History management** in the left sidebar (list past chats, start new session, rename/delete thread) backed by persistent storage or structured session management.

---

## PHASE 4: Verification, Testing & Audit Summary

1. **Automated Tests**:
   - Run `python vivu_backend/manage.py check` and the full Django SQLite test suite (`apps.api.tests.*`, `tests.test_save_travel_plan_view`, plus new tests covering the updated views, user profile/dropdown endpoints, My Trips duplicate/status transitions, and Explore filtering). Ensure **100% pass**.
2. **Frontend & Visual Verification**:
   - Verify zero console errors, zero broken image URLs, zero `"Atlas"` strings remaining (`grep -rn "Atlas" vivu_frontend/`), and confirm Dark Mode loads by default with working keyless map tiles.
3. **Final Report**:
   - Summarize all modified files, new endpoints/views, test pass counts, and exact commands to run the app locally (`docker compose up` or `manage.py runserver` for local preview).