# Vi Vu Page Patterns & Stitch Wireframe Mapping

Reference: `design_refs/stitch/INDEX.md` (Project `8991905903722464238`) & `design_refs/UI_SPEC_FOR_STITCH.md`.

## 1. Layout Shells

- **Shared Top Navbar (`72px` desktop):** Crane-and-V logo (`includes/brand_mark.html`), theme toggle (`vivu:themechange`), user dropdown (`Quản trị AI` visible only when `is_staff`), and 4 canonical links: `Tạo lịch trình` (`/planner`), `Khám phá` (`/explore`), `Chuyến đi` (`/trips`), `Vivu AI` (`/assistant`).
- **Standard Scrollable Pages** (`/`, `/planner`, `/trips`, `/admin/ai-ops/`, `/accounts/*`): Scrollable page with unified footer (compact footer on `/admin/ai-ops/`).
- **Full-Viewport Workspaces** (`/explore`, `/accounts/itineraries/new/`, `/accounts/itineraries/<pk>/edit/`, `/assistant`): `calc(100dvh - var(--navbar-height))` with `100vh` fallback, zero footer, independent panel scroll, mobile view switchers.

## 2. Page Directions & Stitch Files

| Page | Mode | Stitch Reference | Key Structure |
| :--- | :--- | :--- | :--- |
| `/` | Editorial Travel | `01_homepage_dark.html`, `05_homepage_light.html` | `100dvh` 3-tier hero over video, `#landing-command-form`, 3 quick prompts, 3 glass capability cards |
| `/planner` | Precision Workspace | `06_planner_light.html`, `07_planner_wizard_dark.html` | Compact Steps 1–3 above fold (`1366x768`) + sticky `#trip-summary`; Step 4 2-column split (timeline left, 1 synced Leaflet map right) |
| `/explore` | Map-First Interface | `09_explore_workspace_dark.html`, `11_explore_workspace_light.html` | Full-bleed Leaflet map, compact left search/results (`72x72px` thumbs), slide-over `#explore-detail` |
| `/assistant` | Conversational Minimalism | `03_vivu_ai_dark.html`, `13_vivu_ai_light.html` | 2-column chat + grounded POI cards + collapsible provenance details |
| `/accounts/*`, `/admin/ai-ops/` | Product & Data Minimalism | `02_my_trips_dark.html`, `08/12_itinerary_editor_*`, `14/15_ai_ops_*` | 2-column saved itinerary + synced map, separated live telemetry vs. offline benchmark tabs |

## 3. Preserved DOM / JS / Django Hooks

Never rename or duplicate:
- `#navbar`, `#landing-command-form`, `[data-quick-prompt]`
- `#origin-input`, `#destination-input`, `#trip-summary`, `#step4-sync-map`
- `explore-*`, `manual-*`, `optimize-route-btn`, `chat-*`, `ai-ops-*`
- `csrfmiddlewaretoken`, `json_script` blocks, and Leaflet -> map helper -> page script load order.
