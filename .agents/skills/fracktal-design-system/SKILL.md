---
name: fracktal-design-system
description: Rules, tokens, typography, component styles, and voice guidelines for Fracktal Works UI design system in fracktal-ops.
---

# Fracktal Works UI Design System Skill

Use this skill whenever creating or editing UI components, pages, layouts, styles, or copy in `apps/frontend`.

## 1. Color Tokens

- **Primary Accent / Red:** `#f25e50` (`hsl(5 86% 63%)` / `bg-primary` / `text-primary`)
- **Canvas (Light Background):** `#ffffff` (`hsl(0 0% 100%)` / `bg-background`)
- **Ink Body (Foreground Text):** `#3c3c3c` (`hsl(0 0% 23.5%)` / `text-foreground`)
- **Dark Band (Technical Surface):** `#111111` (`hsl(0 0% 6.7%)`)
- **Ink Muted (Subtext / Metadata):** `#5a5a5a` (`hsl(0 0% 35.3%)` / `text-muted-foreground`)
- **Hairline Border:** `#e6e6e6` (`hsl(0 0% 90.2%)` / `border-border`)

## 2. Geometry & Components

- **Border Radius:** `6px` (`--radius: 0.375rem` / `rounded-md`). Do NOT use large 16px/24px rounded pill cards.
- **Borders & Fills:** Flat fills with 1px hairline borders (`border border-border`). Avoid excessive drop-shadows or noisy glassmorphism.
- **Typography:**
  - UI Text: `font-sans` (`Montserrat`, `system-ui`, sans-serif)
  - Specs & G-code: `font-mono` (`JetBrains Mono`, monospace)

## 3. Brand Voice

- Write like an engineer, not a marketer. Active voice, concise declarative sentences.
- Use: *"built in Bangalore"*, *"in-house"*, *"from the ground up"*, *"OAM"*, *"Make in India"*.
- NEVER use: *"cutting-edge"*, *"revolutionary"*, *"ecosystem"*, *"leveraging"*, *"seamless"*.
