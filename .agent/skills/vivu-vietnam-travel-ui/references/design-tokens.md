# Vi Vu Design Tokens Reference

Canonical source: `DESIGN.md` and `vivu_frontend/static/css/vivu-theme.css`.

## 1. Dual-Theme Palette (70 : 20 : 10)

| Semantic Role | CSS Variable | Dark (`html[data-theme="dark"]`) | Light (`html[data-theme="light"]`) |
| :--- | :--- | :--- | :--- |
| Page Canvas (70%) | `--bg-page` | `#0B1114` | `#F7FAF9` |
| Surface Card | `--bg-surface` | `#121C21` | `#FFFFFF` |
| Elevated Input/Hover | `--bg-elevated` | `#18252C` | `#F0F6F5` |
| Hairline Border | `--border-subtle` | `#1E2E35` | `#E2ECEA` |
| Primary Text | `--text-primary` | `#F1F5F9` | `#0F172A` |
| Secondary Text | `--text-secondary` | `#94A3B8` | `#475569` |
| Muted Text | `--text-muted` | `#64748B` | `#64748B` |
| Brand Teal (20%) | `--brand-teal` | `#249E96` | `#1B7F79` |
| Brand Teal Hover | `--brand-teal-hover` | `#1B7F79` | `#135E59` |
| Brand Soft Tint | `--brand-teal-soft` | `rgba(36, 158, 150, 0.14)` | `#E6F4F2` |
| Warm Gold (10%) | `--accent-gold` | `#DFB664` | `#D4A853` (text `#A16207` / `#B8862D` for `>= 4.5:1`) |
| Focus Ring | `--state-focus-ring` | `#249E96` | `#1B7F79` |
| Error | `--status-error` | `#EF4444` | `#DC2626` |
| Success | `--status-success` | `#22C55E` | `#15803D` |

## 2. Typography & Geometry Rules

- **Font:** `"Plus Jakarta Sans", system-ui, sans-serif`
- **Line heights:** `>= 1.55` body, `>= 1.25` headings (prevents clipping stacked Vietnamese diacritics).
- **Tabular numbers:** `font-variant-numeric: tabular-nums` on VND amounts, distances (`km`), durations, and AI telemetry.
- **Target Radii (`DESIGN.md`):** `4px` (pills/badges), `6px` (buttons/inputs/selects), `8px` max (cards/tables/modals). Flag any `--radius-card: 12px` or `--radius-panel: 16px` drift for tightening.
- **Lightweight Liquid Glass:** `backdrop-filter: blur(12px–16px)` allowed ONLY on `.vivu-header` / `#navbar`, `#landing-command-form`, and modal overlays — never on repeating cards.
