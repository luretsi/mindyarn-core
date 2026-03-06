# MindYarn UI Specifications
## Premium Layered Dashboard Design

**Version:** 1.2.0  
**Created:** 2026-03-06  
**Status:** Active

---

## Design Philosophy

MindYarn's interface should feel premium, focused, and calm. The current direction favors a high-contrast editorial dashboard: bright, crisp product surfaces floating over a dark purple-blue ambient canvas.

The design avoids decorative depth effects and instead relies on:

- strong surface contrast
- restrained borders
- rounded but not overly soft containers
- premium accent color usage
- clear information hierarchy

The result should feel closer to a modern product dashboard than a tactile experimental UI.

---

## Design System

### Color Palette

```
Ambient Background:
  Deep Plum:            #140F2D
  Indigo:               #1C1F4A
  Deep Blue:            #16295D

Atmospheric Glows:
  Violet Glow:          rgba(140, 92, 255, 0.28)
  Blue Glow:            rgba(76, 110, 245, 0.22)
  Teal Glow:            rgba(31, 184, 205, 0.16)
  Soft Violet Haze:     rgba(109, 76, 240, 0.12)

Primary Surfaces:
  Surface Base:         #FFFFFF
  Surface Soft:         rgba(255,255,255,0.96)
  Surface Elevated:     rgba(255,255,255,0.55)
  Surface Muted:        #DDE3EA
  Surface Panel Tint:   linear-gradient(180deg, rgba(255,255,255,0.45), rgba(255,255,255,0.12))

Text:
  Text Primary:         #0F172A
  Text Secondary:       #475467
  Text Muted:           #667085
  Text On Dark:         rgba(255,255,255,0.96)
  Text On Dark Soft:    rgba(255,255,255,0.62)

Borders:
  Border Soft:          rgba(61,74,92,0.10)
  Border Strong:        rgba(16,24,40,0.16)
  Border White Soft:    rgba(255,255,255,0.08)
  Focus Ring:           rgba(91,141,239,0.18)

Accents:
  Primary Violet:       #7C6CF2
  Primary Violet Light: #8B7FF4
  Primary Violet Hover: #978CFF
  Teal:                 #19C6A3
  Amber:                #F5B321
  Green:                #22C55E
  Red:                  #F04438

Domain Colors:
  Personal:             #22C55E
  Business:             #7C6CF2
  Research:             #F5B321
```

### Typography

```
Font Family:    "Inter", system-ui, sans-serif
Font Weights:   400, 500, 600, 700

Scale:
  Hero / Display:  28-34px / 700 / tight tracking
  Heading 1:       22px / 600
  Heading 2:       18px / 600
  Heading 3:       15px / 600
  Body:            14px / 400-500
  Small:           13px / 400
  Caption:         12px / 400
  Label:           11px / 600 / uppercase
```

### Border Radius

The current design uses tighter radii than previous versions.

```
Tiny:     6px
Small:    8px
Medium:   10px-12px
Large:    14px-18px
XLarge:   20px
Shell:    24px
Full:     9999px
```

### Surface System

All visual separation is created through surfaces and borders. No neumorphic shadows are used.

```css
.surface-shell {
  background: rgba(255,255,255,0.96);
  border: 1px solid rgba(255,255,255,0.08);
  border-radius: 24px;
}

.surface-card {
  background: linear-gradient(180deg, rgba(255,255,255,0.45), rgba(255,255,255,0.12)), #ECF0F5;
  border: 1px solid rgba(61,74,92,0.10);
}

.surface-control {
  background: rgba(255,255,255,0.55);
  border: 1px solid rgba(61,74,92,0.10);
}

.surface-muted {
  background: #DDE3EA;
  border: 1px solid rgba(61,74,92,0.12);
}

.surface-active {
  background: rgba(124,108,242,0.12);
  border: 1px solid rgba(124,108,242,0.20);
}
```

### Spacing Scale

```
4px, 6px, 8px, 10px, 12px, 14px, 16px, 18px, 20px, 22px, 24px, 32px
```

---

## Layout Architecture

### Overall Structure

```
┌────────────────────────────────────────────────────────────────────┐
│ ambient premium gradient background                                │
│                                                                    │
│ ┌──────────────┐  ┌──────────────────────────────────────────────┐ │
│ │ sidebar      │  │ sticky top bar                               │ │
│ │              │  ├──────────────────────────────────────────────┤ │
│ │ nav + agents │  │ page content                                 │ │
│ │ + profile    │  │                                              │ │
│ └──────────────┘  │ whole page scrolls                           │ │
│                   └──────────────────────────────────────────────┘ │
└────────────────────────────────────────────────────────────────────┘
```

- The page itself scrolls
- The sidebar is sticky on desktop
- The top bar is sticky on desktop
- The content area does **not** use its own internal scrollbar
- Shell padding is 24px on desktop
- Sidebar and top bar sit as bright surfaces over the ambient gradient

### Background Treatment

The global page background is a premium dark gradient with layered radial glows.

```css
background:
  radial-gradient(circle at 14% 18%, rgba(140, 92, 255, 0.28), transparent 24%),
  radial-gradient(circle at 82% 14%, rgba(76, 110, 245, 0.22), transparent 22%),
  radial-gradient(circle at 68% 76%, rgba(31, 184, 205, 0.16), transparent 24%),
  radial-gradient(circle at 42% 44%, rgba(109, 76, 240, 0.12), transparent 30%),
  linear-gradient(135deg, #140f2d 0%, #1c1f4a 42%, #16295d 100%);
```

---

## Component Specifications

### 1. Sidebar

**Width:** 240px  
**Desktop behavior:** sticky, pinned with 24px top offset  
**Surface:** soft white shell with subtle white border  
**Radius:** 24px

#### Brand Block
- 72px tall
- Compact brand mark with violet-tinted fill
- Brand name in strong dark text
- Supporting copy in muted slate text

#### Navigation Items
- Height: 44px
- Radius: 10px
- Default: transparent surface, muted text
- Hover: soft light fill with subtle border
- Active: violet-tinted fill + violet icon/text
- Active indicator: 3px violet strip on the left

#### Sidebar Agent Cards
- Compact cards with 4px domain strip on the left
- Radius: 12px
- White panel surface with soft border
- Status dot on right side
- Personal / Business / Research color-coded strip

#### Profile Footer
- Pinned to bottom of sidebar
- Avatar uses violet gradient fill
- Tier badge uses a light pill treatment

---

### 2. Top Bar

**Desktop behavior:** sticky, pinned with 24px top offset  
**Min height:** 68px  
**Radius:** 24px  
**Surface:** soft white shell with subtle white border

#### Elements
- Left: page title and breadcrumb
- Center: search field
- Right: notification and quick action icon buttons

#### Search Field
- Rounded rectangular field, not a perfect capsule
- Height: ~42px
- Radius: 14px
- Background: muted surface
- Placeholder in muted slate

#### Icon Buttons
- 40px square/circle hybrid feel
- Bright surface with border
- Hover strengthens border clarity

---

### 3. Dashboard Home Page

#### Summary Stats Row
- Four stat cards in a row on desktop
- Cards use tighter rounding than earlier versions
- Metric value is bold and high-contrast
- Trend text uses semantic green/red

#### Activity Feed
- Large white panel with dense but readable list layout
- Each row includes:
  - domain color strip
  - icon container
  - title and supporting text
  - timestamp and pill badge
- Hover interaction strengthens border instead of adding depth

#### Agent Activity Panel
- Three stacked agent cards
- Each card includes:
  - initial avatar with violet gradient
  - status row
  - progress bar where relevant

#### Second Row

**Memory Graph**
- White card with muted graph frame
- SVG preview on a light neutral inset surface

**Upcoming Tasks**
- White card with simple checkbox list
- Checked state uses green-tinted border/fill

**Quick Capture**
- Textarea uses muted inset surface
- Domain pills use compact bordered chips
- Primary CTA uses violet gradient button

---

### 4. Agent Detail Pages

#### Page Header on Ambient Background
- Large title and supporting subtitle sit directly on the dark gradient background
- Title color: near-white
- Subtitle color: softened white
- This is required for contrast on subpages

#### Agent Hero Card
- Large bright panel below the page header
- Radius: 20px
- Large gradient avatar
- Dense typographic hierarchy with bold hero headline
- Progress information below descriptive copy

#### Task Queue
- Compact stacked queue cards
- Border-based hover feedback
- Colored queue status dots

#### Memory Panel
- Right-side support panel on desktop
- White bordered cards within white panel container

---

### 5. Knowledge Base / Search Page

#### Search Hero
- White card wrapper
- Large muted search field
- Filter chips below using the same compact pill system

#### Result Cards
- White cards with reduced rounding
- Top strip color indicates domain
- Footer uses muted metadata and chip labels

---

### 6. Settings Page

#### Layout
- Two columns on desktop
- Left: settings navigation panel
- Right: stacked settings sections

#### Navigation Items
- Compact rows
- Active state uses violet-tinted fill and border

#### Form Fields
- Inputs and selects use muted surface styling
- Toggles use muted track and white thumb
- Focus state uses subtle blue focus ring

---

## Interactive States

### Navigation and Secondary Controls

**Default**
- transparent or light surface
- soft border or no visible border emphasis

**Hover**
- lighter background
- stronger border clarity
- slight lift through transform only where appropriate

**Active / Selected**
- violet-tinted surface
- stronger violet border
- violet text/icon color

### Primary Button

The primary CTA is a dedicated premium violet gradient and must not inherit generic panel hover styling.

```
Default:
  background: linear-gradient(180deg, #8B7FF4 0%, #7C6CF2 100%)
  border: 1px solid rgba(91,141,239,0.28)
  text: white

Hover:
  background: linear-gradient(180deg, #978CFF 0%, #8878FF 55%, #7868EF 100%)
  border: 1px solid rgba(124,108,242,0.46)

Active:
  background: linear-gradient(180deg, #7364E9 0%, #695ADF 100%)
  border: 1px solid rgba(124,108,242,0.52)
```

### Inputs

```
Default:
  muted surface
  1px soft border

Focus:
  stronger accent border
  2px focus ring
```

### Cards on Hover

- No shadow escalation
- Use border strengthening and slight background clarification
- Preserve a calm, premium feel

---

## Motion & Animation

Motion remains restrained.

```
Micro state changes:    150ms ease
Standard hover:         200ms ease
Enter fade:             250ms ease-out
```

### Agent Activity Pulse
- Active status dots use a soft pulse ring
- Teal pulse expands and fades
- Duration: 1.8s infinite ease-out

---

## Scrolling Behavior

- The browser/page scrollbar is the only vertical scrollbar on desktop
- The inner content area should not scroll independently
- Sidebar remains sticky while the page scrolls
- Top bar remains sticky while the page scrolls
- Spacing below the top bar should soften the transition into content and avoid harsh clipping under rounded corners

---

## Responsive Behavior

### Desktop (≥1280px)
- Sidebar visible at full width
- Sticky sidebar and sticky top bar
- 3-column dashboard sections

### Tablet (768–1279px)
- Sidebar collapses to icon-focused narrow rail
- Dashboard grids reduce to 2 columns or 1 column depending on section

### Mobile (<768px)
- Sidebar becomes bottom navigation
- Top bar stacks vertically
- Main content becomes single-column
- Extra bottom padding keeps content clear of the bottom nav

---

## Accessibility

- Strong contrast between ambient background and primary surfaces
- Subpage headers on dark gradient must use light text
- Focus states must remain visible on all interactive controls
- State changes are always reinforced by color or content, not just border shifts
- Reduced motion should disable non-essential animation

---

## Design Tokens Summary

```json
{
  "color": {
    "ambient-plum": "#140F2D",
    "ambient-indigo": "#1C1F4A",
    "ambient-blue": "#16295D",
    "surface-base": "#FFFFFF",
    "surface-soft": "rgba(255,255,255,0.96)",
    "surface-elevated": "rgba(255,255,255,0.55)",
    "surface-muted": "#DDE3EA",
    "text-primary": "#0F172A",
    "text-secondary": "#475467",
    "text-muted": "#667085",
    "text-on-dark": "rgba(255,255,255,0.96)",
    "text-on-dark-soft": "rgba(255,255,255,0.62)",
    "border-soft": "rgba(61,74,92,0.10)",
    "border-strong": "rgba(16,24,40,0.16)",
    "accent-violet": "#7C6CF2",
    "accent-violet-light": "#8B7FF4",
    "accent-violet-hover": "#978CFF",
    "accent-teal": "#19C6A3",
    "accent-amber": "#F5B321",
    "accent-green": "#22C55E",
    "accent-red": "#F04438"
  },
  "radius": {
    "tiny": "6px",
    "small": "8px",
    "medium": "12px",
    "large": "18px",
    "xlarge": "20px",
    "shell": "24px",
    "full": "9999px"
  },
  "layout": {
    "shell-gap": "24px",
    "shell-padding": "24px",
    "sidebar-width": "240px",
    "sticky-offset": "24px"
  }
}
```

---

**Document History:**

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.2.0 | 2026-03-06 | MindYarn Team | Updated specs to match current premium purple-blue gradient mockup, sticky shell behavior, tighter radii, and revised interaction states |
| 1.1.0 | 2026-03-06 | MindYarn Team | Removed neumorphic shadows and shifted to a flatter layered surface system |
| 1.0.0 | 2026-03-06 | MindYarn Team | Initial UI specification |
