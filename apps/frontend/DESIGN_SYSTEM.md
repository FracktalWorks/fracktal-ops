# Fracktal Works Design System & Principles

> Official design specification for **Fracktal OPS — Manufacturing Intelligence Platform**.
> Synchronized with `vjvarada/open-design/design-systems/fracktal-works`.

---

## 1. Brand & Voice Philosophy

**Voice:** Confident, direct, technical — write like an engineer, not a marketer. Use active voice and short declarative sentences.
- **Category Leadership:** "India's premier 3D printer manufacturer — Original Additive Manufacturer (OAM) based in Bangalore."
- **Indigenous Capability:** Emphasize "built in Bangalore," "in-house," "from the ground up," "OAM," "Make in India."
- **Forbidden Buzzwords:** Never use words like *"cutting-edge"*, *"revolutionary"*, *"ecosystem"*, *"leveraging"*, or *"seamless"*. Never describe Fracktal as a startup.
- **The Core Test:** *Would an engineer at a world-class aerospace or automotive manufacturing company trust this interface?*

---

## 2. Core Visual Language

| Element | Specification | Token / Value |
|---|---|---|
| **Canvas (Background)** | Light page surface by default | `#ffffff` / `hsl(0 0% 100%)` |
| **Ink Body (Foreground)** | Crisp body text | `#3c3c3c` / `hsl(0 0% 23.5%)` |
| **Fracktal Red (Accent)** | Primary CTAs, key accents, focus rings | `#f25e50` / `hsl(5 86% 63%)` |
| **Dark Band (Surface)** | Technical bands, hero headers, footers | `#111111` / `hsl(0 0% 6.7%)` |
| **Ink Muted (Subtext)** | Secondary text, overlines, metadata | `#5a5a5a` / `hsl(0 0% 35.3%)` |
| **Hairline (Borders)** | Dividers, card outlines | `#e6e6e6` / `hsl(0 0% 90.2%)` |
| **Success Status** | Watertight mesh, slice complete | `#52c41a` / `hsl(142 76% 40%)` |
| **Warning Status** | Overhang risk, thin wall alert | `#faad14` / `hsl(47 96% 48%)` |
| **Error Status** | Slicer failure, non-manifold geometry | `#ff4d4f` / `hsl(0 84% 60%)` |

---

## 3. Component Geometry & Styling Rules

1. **Border Radius:** Strict **6px** corners (`--radius: 0.375rem` / `rounded-md`). Never use overly rounded 16px/24px pill cards for industrial data containers.
2. **Flat Aesthetics:** Flat fills with crisp 1px borders (`#e6e6e6` in light mode, `#262626` in dark mode). Avoid heavy dropshadows or complex glassmorphism blurs on data tables.
3. **Typography Stack:**
   - **Primary UI & Display:** Montserrat (400, 500, 600, 700)
   - **Technical & Code Specs:** JetBrains Mono (G-code, bounding boxes, filament mass, dimensions)
4. **Data Overlines:** Use uppercase `tracking-wider text-xs font-semibold text-muted-foreground` overlines above section titles (e.g. `DFM ANALYSIS`, `MACHINE SPECS`, `CALCULATED PRICE`).

---

## 4. Frontend OpenGraph & Component Architecture Graph

```mermaid
graph TD
    %% OpenGraph Metadata Layer
    subgraph OG["OpenGraph & Brand Context"]
        OG_Meta["OpenGraph Meta Tags<br/>og:title: Fracktal OPS<br/>og:image: logos/Websitesd-Header.png<br/>og:description: Manufacturing Intelligence"]
    end

    %% Theme & Token Layer
    subgraph Tokens["Design System Tokens (index.css)"]
        Canvas["Canvas: #ffffff"]
        Primary["Fracktal Red: #f25e50"]
        InkBody["Ink Body: #3c3c3c"]
        DarkBand["Dark Band: #111111"]
        Radius["Radius: 6px"]
        FontSans["Font: Montserrat"]
        FontMono["Mono: JetBrains Mono"]
    end

    %% Layout Shells
    subgraph Layouts["Layout Components"]
        CustomerLayout["CustomerLayout.tsx<br/>Sidebar + Top Nav"]
        InternalLayout["InternalLayout.tsx<br/>Internal Quoting Ops"]
        AdminLayout["AdminLayout.tsx<br/>System Admin Panel"]
    end

    %% Core Pages
    subgraph Pages["Page Architecture"]
        CustomerHome["CustomerHomePage.tsx<br/>Upload + STL Viewer + Pricing"]
        ProjectsPage["ProjectsPage.tsx<br/>Saved CAD Projects"]
        QuotesPage["QuotesPage.tsx<br/>Official Quotations"]
        OrdersPage["OrdersPage.tsx<br/>Order History & Receipts"]
        DFMChecker["DFMCheckerPage.tsx<br/>Public DFM Diagnostic Tool"]
        InternalOrders["InternalOrders.tsx<br/>Operator Workflow"]
    end

    %% UI Components
    subgraph Components["Component Library"]
        InlinePartCard["InlinePartCard.tsx<br/>3D Part Card & Slice Controls"]
        STLViewer["STLViewer.tsx<br/>Three.js / R3F Canvas"]
        DFMReport["DFMReportModal.tsx<br/>Printability Feedback"]
    end

    OG --> Tokens
    Tokens --> Layouts
    Layouts --> Pages
    Pages --> Components
```

---

## 5. Summary Checklist for Developers & AI Agents

- [x] Use `Montserrat` for UI text and `JetBrains Mono` for engineering metrics.
- [x] Apply `#f25e50` (Fracktal Red) only for primary actions and active states.
- [x] Ensure cards and inputs use 6px rounded corners (`rounded-md`).
- [x] Keep copy direct, active, and engineering-focused.
- [x] Maintain high contrast and clean light canvas aesthetics by default.
