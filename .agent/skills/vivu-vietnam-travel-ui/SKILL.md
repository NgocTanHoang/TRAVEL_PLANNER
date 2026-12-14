---
name: vivu-vietnam-travel-ui
description: Design and integrate editorial, accessible, dual-theme (Dark/Light) UI/UX for Vi Vu — Vietnam Travel & Agentic AI Platform, preserving Vietnamese typography, cultural restraint, DOM/Django contracts, and anti-slop standards.
---

# Vi Vu — Vietnamese Travel & Agentic AI UX/UI Skill

Apply this skill whenever auditing, designing, generating Stitch prompts, or syncing HTML/CSS into `vivu_frontend/templates/` and `vivu_backend/apps/users/templates/`.

## 1. Vietnamese Cultural & Domain UX Rules
- **Editorial Restraint (No Clichés)**: Express Vietnamese identity through refined lacquer/ceramic color harmony (70% Deep Slate `#0B1114` or Mist `#F7FAF9` : 20% Jade Teal `#249E96`/`#1B7F79` : 10% Warm Gold `#DFB664`/`#D4A853`) and authentic Vietnamese copy. Never use bronze drum backgrounds, lotus watermarks, or neon glows.
- **Vietnamese Diacritic & Numeric Legibility**:
  - Use `Plus Jakarta Sans` with `line-height >= 1.55` for body copy and `>= 1.25` for headings so stacked Vietnamese tone marks (`ấ`, `ệ`, `ỗ`, `ự`) never clip.
  - Format all VND prices (`1.250.000đ`), distances (`km`), durations, and AI metrics with `tabular-nums`.
- **Tourism Destination vs. Administrative Province**:
  - Always distinguish canonical tourism destinations (*Đà Lạt*, *Mũi Né*, *Hội An*, *Vũng Tàu*, *Phú Quốc*) from current administrative provinces (*Lâm Đồng*, *Đà Nẵng*, *Hồ Chí Minh*, *An Giang*). Never disguise a user's tourism query as an official administrative province.
- **Transparent Data Provenance (Zero Fabrication)**:
  - Render `"Chưa có đánh giá"` when `rating` is `0` or null—never display `0.0` stars.
  - Label `recommendation_score` (0–100) explicitly as `"Độ phù hợp đề xuất"`.
  - Render provenance badges (`OpenStreetMap`, `Wikipedia`, `Overture Maps`, `Foursquare OS`) only when returned in `sources[]`.
  - Label route distances and costs as estimates (`"Ước tính"`), never turn-by-turn navigation guarantees.

## 2. Layout Shells & Responsive Rules
- **Shared Top Navbar (`72px` desktop, `96px` mobile)**: Keep transparent crane-and-V logo, theme toggle (`vivu:themechange`), user avatar dropdown (`Quản trị AI` visible only for `is_staff`), and 4 canonical tabs: `Tạo lịch trình` (`/planner`), `Khám phá` (`/explore`), `Chuyến đi` (`/trips`), `Vivu AI` (`/assistant`).
- **Standard Layout** (`/`, `/planner` wizard, `/trips`, `/admin/ai-ops/`, `/accounts/*`): Scrollable page with unified 4-column footer (compact footer on `/admin/ai-ops/`).
- **Workspace Layout** (`/explore`, `/accounts/itineraries/new/`, `/accounts/itineraries/<pk>/edit/`, `/assistant`): Full-viewport `calc(100dvh - var(--navbar-height))` with `100vh` fallback, zero footer, independent panel scrolling, and mobile view switchers (List / Map / Detail).

## 3. Interaction & Accessibility Standards (Astryx-Inspired)
- **Keyboard & Focus Management**: All slide-over drawers (`explore-detail`, `trace-modal`) and confirmation dialogs (`vivu-confirmation`) must close on `Escape`, trap focus while open, and restore focus to the trigger button on close.
- **Explicit Interactive States**: Style `:focus-visible` (`2px` Teal ring), `disabled` / `aria-disabled="true"` (for unimplemented prototypes like Assistant Action Proposal confirmation until backend mutation contract exists), inline field validation errors, and `44x44px` minimum touch targets.

## 4. Anti-Slop, Precision Geometry & Django Contract Guardrails (Unslop Anything + Awesome DESIGN.md)
- **Precision Geometry & Anti-Slop**:
  - Use sharp, disciplined border radii: `4px` for pills/badges/bars, `6px` for buttons/inputs/selects, and `8px` max for cards/tables—never use `16px` bubbly containers or heavy drop shadows.
  - Anchor data visualizations strictly to Vi Vu's brand palette: Primary Teal (`#1B7F79` light / `#249E96` dark) for primary series and success, Accent Gold (`#D4A853` light / `#DFB664` dark) for fallback/warnings, muted Slate (`#64748B` / `#94A3B8`) for secondary bars, and semantic Red (`#DC2626` / `#EF4444`) strictly for critical errors.
  - Prohibit raw `/api/...` endpoint strings in user-facing subtitles and prohibit leaked Stitch state-switcher bars (`Sẵn sàng | Đang tải | ...`).
- **Lightweight Liquid Glass**:
  - Apply `backdrop-filter: blur(12px–16px)` strictly to top-level floating chrome (navbar, hero command bar, modals)—never on repeating grid cards—so scrolling stays at a steady 60fps.
- **Data Leads Decoration**: Keep KPI cards, search filters, timelines, and maps primary; never let decorative badges compete with operational data. Separate live AI monitoring logs from offline `latest_benchmark.json` evaluation tables.
- **Preserve All DOM/JS/Django Hooks**: Never rename or duplicate template IDs (`explore-*`, `manual-*`, `optimize-route-btn`, `chat-*`, `ai-ops-*`), `data-*` attributes, `csrfmiddlewaretoken`, `json_script` blocks, or Leaflet -> map helper -> page script load order listed in `design_refs/UI_SPEC_FOR_STITCH.md`.
