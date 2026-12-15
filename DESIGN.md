# Vi Vu (`TRAVEL_PLANNER`) — Canonical Design System (`DESIGN.md`)

**Status:** Canonical Brand & UI Authority (Level 1)  
**Stack:** Django Templates + Vanilla JS + CSS Custom Properties + Leaflet (no React/Next.js migration)  
**Stitch Wireframe Reference:** Project `8991905903722464238` (`design_refs/stitch/` & `design_refs/UI_SPEC_FOR_STITCH.md`)

---

## 1. Governance & Skill Precedence

When designing, auditing, or modifying any frontend template or stylesheet in `vivu_frontend/` or `vivu_backend/apps/users/templates/`, apply skills in strict priority order:

| Priority | Authority / Skill | Role | Conflict Rule |
| :--- | :--- | :--- | :--- |
| **Level 1** | `DESIGN.md` + `.agent/skills/vivu-vietnam-travel-ui/` | Brand identity, dual-theme tokens, Vietnamese typography, Django/Leaflet DOM contracts | **Supreme authority.** Any external rule conflicting with Level 1 is rejected. |
| **Level 2** | `impeccable` | Visual hierarchy (`critique`), whitespace tightening (`distill`), detail refinement (`polish`), responsive fit (`adapt`) | Operates strictly within Vi Vu's tokens and stack. |
| **Level 3** | `unslop-anything` | Static HTML/CSS/JS slop detection (nested boxes, heavy shadows, gradient/emoji clutter, fabricated metrics) | Flags code-level tells without altering Vi Vu's brand decisions. |
| **Level 4** | `web-design-guidelines` | Keyboard navigation, `:focus-visible`, WCAG AA contrast (`>= 4.5:1`), form/loading/error states | Pure Web/A11y verification. |

### Stitch Wireframe Mapping Rule (`8991905903722464238`)
- Stitch screens (`design_refs/stitch/*.html`) are **layout and information-architecture wireframes only**.
- **Adopt from Stitch:** Column splits, Step 4 two-column workspace (itinerary left + single synchronized map right), 4-category budget bar placement, day tabs, and step flow.
- **Never copy raw from Stitch:** Raw Tailwind CDN classes, hardcoded dark/light hex colors, arbitrary border radii (`16px`), or prototype state-switcher bars (`Sẵn sàng | Đang tải | ...`). Always translate layout structure into Vi Vu's semantic CSS tokens (`vivu-theme.css`).

---

## 2. Dual-Theme Semantic Tokens (70 : 20 : 10 Ratio)

Root selector: `html[data-theme="dark"]` and `html[data-theme="light"]` in `vivu_frontend/static/css/vivu-theme.css`.

### Dark Theme (`html[data-theme="dark"]`)
| Role | Token | Value | Usage |
| :--- | :--- | :--- | :--- |
| **Page Canvas (70%)** | `--bg-page` | `#0B1114` | Deep Slate viewport background |
| **Card / Panel Surface** | `--bg-surface` | `#121C21` (or `#111A1E`) | Primary cards, sidebars, drawers |
| **Elevated Surface** | `--bg-elevated` | `#18252C` | Inputs, hover rows, nested strips |
| **Hairline Border** | `--border-subtle` | `#1E2E35` / `rgba(255, 255, 255, 0.08)` | `1px solid` crisp structural dividers |
| **Primary Text** | `--text-primary` | `#F1F5F9` | Headings, primary data, active labels |
| **Secondary / Muted Text** | `--text-secondary` / `--text-muted` | `#94A3B8` / `#64748B` | Captions, metadata, placeholders |
| **Brand Primary (20%)** | `--brand-teal` / `--brand-teal-hover` | `#249E96` / `#1B7F79` | Primary CTAs, active tabs, map pins |
| **Brand Soft Tint** | `--brand-teal-soft` | `rgba(36, 158, 150, 0.14)` | Selected chips, active pills |
| **Accent / Warning (10%)** | `--accent-gold` | `#DFB664` | Estimates, weather/budget advisories |
| **Semantic Status** | `--status-success` / `--status-warning` / `--status-error` / `--status-info` | `#22C55E` / `#F59E0B` / `#EF4444` / `#38BDF8` | Status badges and validation |

### Light Theme (`html[data-theme="light"]`)
| Role | Token | Value | Usage |
| :--- | :--- | :--- | :--- |
| **Page Canvas (70%)** | `--bg-page` | `#F7FAF9` | Mist background |
| **Card / Panel Surface** | `--bg-surface` | `#FFFFFF` | Primary cards, drawers, forms |
| **Elevated Surface** | `--bg-elevated` | `#F0F6F5` | Inputs, subtle hover surfaces |
| **Hairline Border** | `--border-subtle` | `#E2ECEA` / `rgba(11, 17, 20, 0.09)` | `1px solid` crisp dividers |
| **Primary Text** | `--text-primary` | `#0F172A` | Headings, primary labels (`>= 4.5:1`) |
| **Secondary / Muted Text** | `--text-secondary` / `--text-muted` | `#475569` / `#64748B` | Captions, helper text |
| **Brand Primary (20%)** | `--brand-teal` / `--brand-teal-hover` | `#1B7F79` / `#135E59` | Primary CTAs, active tabs, links |
| **Brand Soft Tint** | `--brand-teal-soft` | `#E6F4F2` | Selected chips, active pills |
| **Accent / Warning (10%)** | `--accent-gold` / `--status-warning` | `#B8862D` / `#D4A853` (text `#A16207`) | High-contrast warning/estimate text (`>= 4.5:1`) |
| **Semantic Status** | `--status-success` / `--status-error` / `--status-info` | `#15803D` / `#DC2626` / `#0369A1` | Accessible Light-mode status badges |

---

## 3. Vietnamese Typography, Precision Geometry & Glass Rules

- **Typeface:** `"Plus Jakarta Sans", system-ui, sans-serif`.
- **Vietnamese Diacritic Legibility:** `line-height >= 1.55` for body copy and `>= 1.25` for headings so stacked Vietnamese tone marks (`ấ`, `ệ`, `ỗ`, `ự`) never clip.
- **Numeric Precision:** Apply `font-variant-numeric: tabular-nums` to all VND prices (`1.250.000 ₫`), distances (`km`), durations (`phút`, `giờ`), ratings, and AI telemetry metrics.
- **Precision Radii:**
  - `4px`: pills, badges, status bars, progress bars
  - `6px`: buttons, inputs, selects, chips
  - `8px` (max): cards, tables, modals, slide-over drawers
  - Never use `16px+` bubbly containers or heavy drop shadows (`--card-shadow` stays subtle).
- **Lightweight Liquid Glass:**
  - Apply `backdrop-filter: blur(12px–16px)` **strictly** to top-level floating chrome (`.vivu-header` / `#navbar`, hero `#landing-command-form`, and modals).
  - Never apply `backdrop-filter` to repeating grid cards so scrolling stays at 60fps.

---

## 4. Page-Specific Design Directions

| Surface | Route(s) | Design Mode | Layout & Visual Rules |
| :--- | :--- | :--- | :--- |
| **Landing** | `/` | *Editorial Travel* | Authentic Vietnamese photography/video, clean 3-tier hero (`100dvh`), crisp `<h1>`, unified AI command bar + 3 quick prompts, 3 frosted glass capability cards; no decorative card clutter. |
| **Planner** | `/planner` | *Precision Workspace* | Compact above-the-fold Steps 1–3 fitting `1280x720` / `1366x768` alongside sticky `#trip-summary`; Step 4 uses Stitch `8991905903722464238` 2-column split (day tabs + weather strip + timeline left, **1** synchronized Leaflet map right, 4-category budget bar). |
| **Explore** | `/explore` | *Map-First Interface* | Full-viewport `calc(100dvh - var(--navbar-height))`, zero footer; Leaflet map leads, compact left search/filter list (`72x72px` thumbnails), slide-over `#explore-detail` drawer. |
| **Vivu AI** | `/assistant` | *Conversational Minimalism* | Full-viewport 2-column chat workspace; clean message bubbles, collapsible data-provenance details, grounded POI source cards with verified SQLite IDs. |
| **My Trips & AI Ops** | `/accounts/*`, `/admin/ai-ops/` | *Product & Data Minimalism* | Crisp tables/lists, `tabular-nums`, inline day progress controls, 2-column saved itinerary detail + synced map, separated live telemetry vs. offline benchmark tabs. |

---

## 5. Anti-Slop, Icon Restraint, Accessibility & Data Provenance

- **No Slop:** Zero nested bordered boxes inside cards, zero glowing gradients, zero decorative emojis in UI labels/headings/buttons, zero leaked `/api/...` strings in user-facing subtitles.
- **Icon Restraint:** Use crisp SVG icons only when they aid scanning (nav, map controls, favorites, status); never place tinted icon squares on every list row.
- **Accessibility (`web-design-guidelines`):**
  - Visible `:focus-visible` (`2px` Jade Teal ring) on every interactive control.
  - `Escape` closes drawers/modals and restores trigger focus; `>= 44x44px` touch targets on mobile.
  - Real `<button>` / `<a>` semantics (never `<div onclick>`), explicit `disabled` / `aria-disabled`, and inline field validation.
- **Data Provenance (Zero Fabrication):**
  - Display `"Chưa có đánh giá"` when `rating` is `0` or null (never `0.0` stars).
  - Never display `"0 ₫"` for unknown prices (`"Chưa xác định"` / `"Chưa rõ giá"`), and label estimates as `"Ước tính"`.
  - Distinguish tourism destinations (*Đà Lạt*, *Vũng Tàu*, *Hội An*, *Phú Quốc*) from administrative provinces (*Lâm Đồng*, *Thành phố Hồ Chí Minh*, *Đà Nẵng*, *An Giang*).
