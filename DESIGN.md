# Vi Vu design system

Dark mode is the first visit default. The theme control remembers the visitor's choice.

Use the 70:20:10 palette across both themes: 70% neutral backgrounds and surfaces, 20% Vi Vu teal for primary actions and selected controls, and 10% warm gold for featured badges and rating stars. The shared stylesheet (`vivu_frontend/static/css/vivu-theme.css`) defines the tokens below and maps the existing UI variables to them.

```css
:root {
  /* LIGHT MODE — 70% Neutral / 20% Brand Teal / 10% Warm Gold */
  --bg-page: #F7FAF9;
  --bg-surface: #FFFFFF;
  --bg-elevated: #F0F6F5;
  --border-subtle: #E2ECEA;
  --text-primary: #0F172A;
  --text-secondary: #475569;
  --text-muted: #64748B;

  /* 20% brand teal */
  --brand-teal: #1B7F79;
  --brand-teal-hover: #135E59;
  --brand-teal-soft: #E6F4F2;
  --on-brand-teal: #FFFFFF;

  /* 10% warm gold */
  --accent-gold: #D4A853;
  --accent-gold-hover: #B58938;
  --accent-gold-soft: #FBF5E6;

  /* Backdrop & elevation */
  --nav-backdrop: rgba(247, 250, 249, 0.88);
  --card-shadow: 0 4px 16px rgba(15, 23, 42, 0.05);

  /* Semantic status & interactive states */
  --status-success: #15803D;
  --status-success-soft: #DCFCE7;
  --status-warning: #A16207;
  --status-warning-soft: #FEF9C3;
  --status-error: #DC2626;
  --status-error-soft: #FEE2E2;
  --status-info: #0369A1;
  --status-info-soft: #E0F2FE;
  --state-hover: rgba(15, 23, 42, 0.04);
  --state-focus-ring: #1B7F79;
  --state-selected-bg: #E6F4F2;
  --state-selected-border: #1B7F79;
  --state-disabled-bg: #E2ECEA;
  --state-disabled-text: #94A3B8;
}

[data-theme="dark"] {
  /* DARK MODE (Default) — 70% Deep Slate / 20% Brand Teal / 10% Warm Gold */
  --bg-page: #0B1114;
  --bg-surface: #121C21;
  --bg-elevated: #18252C;
  --border-subtle: #1E2E35;
  --text-primary: #F1F5F9;
  --text-secondary: #94A3B8;
  --text-muted: #64748B;

  --brand-teal: #249E96;
  --brand-teal-hover: #1B7F79;
  --brand-teal-soft: rgba(36, 158, 150, 0.14);
  --on-brand-teal: #0B1114;

  --accent-gold: #DFB664;
  --accent-gold-hover: #C89D4B;
  --accent-gold-soft: rgba(223, 182, 100, 0.14);

  --nav-backdrop: rgba(11, 17, 20, 0.84);
  --card-shadow: 0 8px 24px rgba(0, 0, 0, 0.24);

  --status-success: #22C55E;
  --status-success-soft: rgba(34, 197, 94, 0.14);
  --status-warning: #F59E0B;
  --status-warning-soft: rgba(245, 158, 11, 0.14);
  --status-error: #EF4444;
  --status-error-soft: rgba(239, 68, 68, 0.14);
  --status-info: #38BDF8;
  --status-info-soft: rgba(56, 189, 248, 0.14);
  --state-hover: rgba(241, 245, 249, 0.05);
  --state-focus-ring: #249E96;
  --state-selected-bg: rgba(36, 158, 150, 0.14);
  --state-selected-border: #249E96;
  --state-disabled-bg: #18252C;
  --state-disabled-text: #64748B;
}
```

## Typography, Spacing, & Radii

- **Typography**: `Plus Jakarta Sans` (`400, 500, 600, 700, 800`) for body text and headings; `JetBrains Mono` (`tabular-nums`) for prices, durations, coordinates, and status counters.
- **Icons**: Inline Lucide icons in shared navigation, footer, and UI cards.
- **Spacing**: `4px` base grid (`--space-unit: 4px`).
- **Radii**: `8px` for controls (`--radius-control`), `12px` for cards (`--radius-card`), `16px` for panels (`--radius-panel`).

## Global Shells

- **Standard Layout** (`data-layout="standard"`): `72px` desktop navbar + scrollable `1440px` max-width content shell (full-bleed hero on `/`, `1440px` inner containers) + compact 4-column footer (brand intro, product/support links, legal, open-data attribution, copyright, and AI disclaimer). Used for Landing Page (`/`), My Trips (`/trips`), Profile/Preferences, Support, and Legal.
- **Workspace Layout** (`data-layout="workspace"`): `72px` desktop navbar + `calc(100vh - 72px)` viewport-filling container with internal scrolling and no full footer. Used for Explore (`/explore`), Itinerary Editor (`/accounts/itineraries/new/` and `/accounts/itineraries/<pk>/edit/`), and Vivu AI (`/assistant`).
- **Shared Navbar**: Transparent Vi Vu crane-and-V logo (`static/img/logo_crop-Photoroom.png`), 4 canonical tabs (`/planner`, `/explore`, `/trips`, `/assistant`), Dark/Light theme toggle (Dark default), and authenticated user avatar dropdown (or `Đăng nhập` / `Đăng ký` for guests). On `/`, the navbar overlays the hero video with a tinted backdrop and becomes a floating pill when scrolled. On narrow screens, tabs wrap below the brand and account controls. Keep interactive controls at least `44px` high where space permits.

The map uses theme-specific CARTO tiles with visible OpenStreetMap and CARTO attribution. Keep keyboard access for dialogs and drag-and-drop alternatives.

## Keyboard and interactive states

- Drawers and confirmation dialogs close with Escape, keep keyboard focus inside while open, and return focus to the opener when closed.
- Use a visible 2px teal focus ring and 44px minimum touch targets. Use native disabled controls when an action is unavailable, with an explanation nearby. Pair inline validation errors with their fields.

## Travel photographs

- Sa Pa, Eerin25, CC0. [Source](https://commons.wikimedia.org/wiki/File:Rice_terraces_in_Sapa,_Vietnam.jpg)
- Hạ Long, Meiko21, CC BY-SA 4.0. [Source](https://commons.wikimedia.org/wiki/File:Limestone_mountains_of_Ha_Long_Bay.jpg) · [License](https://creativecommons.org/licenses/by-sa/4.0/)
- Hội An, Andre Hospers, CC BY 4.0. [Source](https://commons.wikimedia.org/wiki/File:Hoi_An_Ancient_Town.jpg) · [License](https://creativecommons.org/licenses/by/4.0/)

Photos are served as resized copies and cropped by CSS to fit each card.
