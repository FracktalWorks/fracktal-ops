# Fracktal OPS — UI/UX Specification & Wireframes

**Date:** 2026-07-30 · **Status:** proposed, for design + team review
**Companion docs:** [`AUDIT-2026-07-30.md`](./AUDIT-2026-07-30.md) · [`TARGET-ARCHITECTURE.md`](./TARGET-ARCHITECTURE.md) · [`ROADMAP.md`](./ROADMAP.md)

Wireframes are **structural, not visual** — they define layout, hierarchy, states,
and behaviour. Visual design (colour, type, spacing) stays with the existing
shadcn/Tailwind system, which is already coherent.

Legend: `[Button]` · `( ) radio` · `[x] checkbox` · `▾ dropdown` · `▸ collapsed` ·
`▾▾ expanded` · `⟨…⟩` dynamic content · **bold** = primary action

---

## 0. UX principles for this product

1. **Never block the upload.** The customer's first action must always succeed.
   Analysis, pricing, and DFM stream in afterwards.
2. **Progressive disclosure with a visible spine.** A part has 6 configuration
   decisions. Show one at a time, but always show where you are and what's left.
3. **Price is a promise — show its provenance.** Every quote shows *why* it costs
   that, because Fracktal's differentiator is a real slice, not a guess. Hiding
   the breakdown wastes the strongest trust asset in the product.
4. **DFM is a helper, never a wall.** A failing part offers *routes forward*
   (auto-orient, change material, talk to a human), never a dead end.
5. **The project is the unit of work.** Parts belong to a project; pricing,
   checkout, and conversation all happen at project level.
6. **Guest until it matters.** Identity is requested at checkout or "Get Help",
   never at upload.

---

## 1. Customer portal

### 1.0 Information architecture

```
/                    Project workspace — upload, configure, price   ← the product
/projects            All my projects (incl. guest-session projects)
/quotes  /quote/:id  Quotes sent to me by the team
/orders  /order/:id  My orders + status tracking
/checkout            Delivery, payment, confirm
/dfm-check           Public standalone DFM tool (lead magnet)
/account             Profile, addresses, company, GST  (new)
```

### 1.1 Landing / empty state — `/`

```
┌────────────────────────────────────────────────────────────────────────────┐
│  ⬢ FRACKTAL          Projects   Quotes   Orders          [Sign in]  ☾      │
├────────────────────────────────────────────────────────────────────────────┤
│                                                                            │
│              Upload your parts. Get a real price in seconds.               │
│         Priced from an actual slice — not an estimate. No login needed.    │
│                                                                            │
│        ┌──────────────────────────────────────────────────────────┐        │
│        │                                                          │        │
│        │            ⬆   Drag your 3D files here                   │        │
│        │                                                          │        │
│        │                 [ Browse files ]                         │        │
│        │                                                          │        │
│        │   STL · STEP · 3MF · OBJ · IGES     up to 100 MB · 50 files       │
│        └──────────────────────────────────────────────────────────┘        │
│                                                                            │
│   ✓ Real CuraEngine slice     ✓ 10-point DFM check    ✓ Made in Bengaluru  │
│                                                                            │
│   ── Recent projects ────────────────────────────────────────────────────  │
│   ▸ Project 03 · 4 parts · ₹12,480 · 2 days ago            [Open]          │
│   ▸ Project 02 · 1 part  · quoted   · 5 days ago           [Open]          │
└────────────────────────────────────────────────────────────────────────────┘
```

**Changes from today:** the trust strip ("real slice", "10-point DFM") is new and
cheap — it is the product's actual differentiator and is currently invisible.
Recent projects surfaced on the landing page rather than only under `/projects`.

### 1.2 Project workspace — `/` with parts

The heart of the product. Two-column on desktop, stacked on mobile.

```
┌────────────────────────────────────────────────────────────────────────────┐
│  ⬢ FRACKTAL          Projects   Quotes   Orders          [Sign in]  ☾      │
├────────────────────────────────────────────────────────────────────────────┤
│  ⟨Project 04⟩ ✎          3 parts · 2 priced · 1 needs attention            │
│  [+ Add parts]                                     [Save]  [Share]  [⋯]    │
├───────────────────────────────────────────┬────────────────────────────────┤
│                                           │  PROJECT SUMMARY               │
│  ┌─────────────────────────────────────┐  │  ─────────────────────────     │
│  │ ▾▾ bracket_v3.stl        ✓ Priced   │  │  Parts             3           │
│  │ ┌───────┐  84 × 40 × 22 mm          │  │  Subtotal   ₹  8,420           │
│  │ │  3D   │  PLA · Black · 20 % · Std │  │  Post-processing ₹  250        │
│  │ │ VIEW  │  Qty 2                    │  │  Shipping   ₹    180           │
│  │ └───────┘  DFM 92 ✓                 │  │  GST (18 %) ₹  1,592           │
│  │            ₹1,240 ea → ₹2,480       │  │  ─────────────────────────     │
│  │            [Edit]  [Duplicate] [🗑]  │  │  Total      ₹ 10,442           │
│  └─────────────────────────────────────┘  │                                │
│                                           │  ⓘ Prices valid 30 days        │
│  ┌─────────────────────────────────────┐  │                                │
│  │ ▾▾ housing.stl        ⚠ DFM 46      │  │  [ ▪ Checkout ]                │
│  │ ┌───────┐  Thin walls in 3 regions  │  │  [ Get expert help ]           │
│  │ │  3D   │  Overhang 34 % unsupported│  │                                │
│  │ │ VIEW  │                           │  │  ── Need help? ──────────      │
│  │ └───────┘  ▸ How to fix this        │  │  1 part needs review before    │
│  │   [Auto-orient] [Change material]   │  │  we can price it. Our team     │
│  │   [Talk to an engineer]             │  │  replies within 4 working hrs. │
│  └─────────────────────────────────────┘  │                                │
│                                           │                                │
│  ┌─────────────────────────────────────┐  │                                │
│  │ ▸ clip.stl            ⏳ Analysing…  │  │                                │
│  └─────────────────────────────────────┘  │                                │
└───────────────────────────────────────────┴────────────────────────────────┘
```

**Part card states** (one card, five states — must be visually unmistakable):

| State | Trigger | Card shows |
|---|---|---|
| `uploading` | file selected | filename, progress bar, cancel |
| `analysing` | upload done | skeleton thumbnail, "Analysing geometry…" |
| `needs-config` | analysis done | thumbnail + dimensions + **configurator open** |
| `priced` | price returned | collapsed summary + price + Edit |
| `blocked` | DFM below threshold | warning styling + **remediation actions** |

**Rules**
- Cards are independently async. One slow slice never blocks the others.
- A failed slice/DFM shows an inline error with **[Retry]** — never a silent
  `null` (today `upload.py` returns `analysisError`/`dfmError` that the frontend
  never reads; wire them here).
- The summary rail is sticky on desktop, a bottom sheet on mobile.
- **Checkout is disabled while any part is `blocked`**, with the reason stated in
  the rail — and this is *also* enforced server-side (audit P0-3).

### 1.3 Part configurator (expanded card)

Currently a 6-step wizard inside a 1439-line component. Keep the stepper — it
works — but make progress and reversibility explicit.

```
┌──────────────────────────────────────────────────────────────────────────┐
│  bracket_v3.stl                                              [Collapse]  │
├────────────────────────────┬─────────────────────────────────────────────┤
│                            │  ① Application   ✓ Functional › Enclosure   │
│      ┌──────────────┐      │  ② Process       ✓ FDM                      │
│      │              │      │  ③ Material      ▾▾  ← current step         │
│      │   3D VIEWER  │      │  ┌────────────────────────────────────────┐ │
│      │              │      │  │ ( ) PLA        ₹2.4/g  everyday parts  │ │
│      │  ⟲ rotate    │      │  │ (•) PETG       ₹3.1/g  tough, outdoor  │ │
│      │  ⊕ zoom      │      │  │ ( ) ABS        ₹2.9/g  heat resistant  │ │
│      └──────────────┘      │  │ ( ) CF-Nylon   ₹8.5/g  engineering     │ │
│  84 × 40 × 22 mm           │  │     ⓘ Recommended for enclosures       │ │
│  12.4 cm³ · 18,204 tris    │  └────────────────────────────────────────┘ │
│                            │                       [Back]  [Continue]    │
│  [ Show DFM overlay ]      │  ④ Colour        ▸ —                        │
│  [ Auto-orient ]           │  ⑤ Quality       ▸ —                        │
│                            │  ⑥ Infill        ▸ —                        │
│                            │  ⑦ Quantity      ▸ —                        │
├────────────────────────────┴─────────────────────────────────────────────┤
│  DFM  92 / 100  ✓ Ready to print                        ▸ View 10 checks │
├──────────────────────────────────────────────────────────────────────────┤
│                                            [ ▪ Calculate price ]         │
└──────────────────────────────────────────────────────────────────────────┘
```

**Rules**
- Any completed step is clickable to jump back; changing it invalidates the price
  and re-enables **Calculate** (never silently shows a stale price).
- Every option carries a **plain-language "why"** — customers do not know what
  20 % gyroid infill means. Materials show cost signal and use case, not just ₹/g.
- Material list is filtered by the chosen process (a resin cannot appear under
  FDM). Options come from the admin `Material`/`Process` tables.
- Recommended options are marked from the application category
  (`lib/applicationMapping.ts` already has this mapping — surface it).
- The 3D viewer supports a **DFM overlay** that highlights failing faces —
  `apps/dfm` already returns face indices; today they are only used in
  `/dfm-check`. Reusing it here is high-value and nearly free.

### 1.4 Price breakdown (after Calculate)

```
┌──────────────────────────────────────────────────────────────────────────┐
│  ₹1,240 per unit   ×2  =  ₹2,480                        ▾ Hide breakdown │
├──────────────────────────────────────────────────────────────────────────┤
│  Material     PETG, 34.2 g (incl. 5 % waste)              ₹   106        │
│  Machine time 4 h 12 min on Julia Advanced                ₹   462        │
│  Support      6.1 g                                       ₹    19        │
│  Labour       setup + post-processing                     ₹   150        │
│  ─────────────────────────────────────────────────────────────────       │
│  Cost                                                     ₹   737        │
│  Margin (25 %)                                            ₹   184        │
│  ─────────────────────────────────────────────────────────────────       │
│  Unit price                                               ₹   921        │
│                                                                          │
│  ⓘ Sliced with CuraEngine on Julia Advanced · 0.2 mm · 20 % gyroid       │
│    Estimate valid until 29 Aug 2026                                      │
└──────────────────────────────────────────────────────────────────────────┘
```

**Rules**
- Breakdown is **collapsed by default, one click to open**. Currently the debug
  slicer panel is dev-only — that is correct, but the *customer-grade* breakdown
  should be permanently available.
- "Sliced with CuraEngine on ⟨printer⟩" is the trust line. Say it.
- If the minimum unit price floor applied, say so explicitly: *"Minimum order
  value of ₹150 applied."* Silent floors read as pricing errors.
- The quantity control shows **price-per-unit dropping with quantity** (startup
  cost amortises) — a real and persuasive effect the engine already models.

### 1.5 DFM failure — the "Get Help" path

This is the highest-value lead in the product. Today it writes a DB row and
nothing else happens (audit P0-5).

```
┌──────────────────────────────────────────────────────────────────────────┐
│  ⚠  housing.stl needs a closer look          DFM 46 / 100                │
├──────────────────────────────────────────────────────────────────────────┤
│  What we found                                                           │
│   • Walls thinner than 2 mm in 3 regions      ▸ show on model            │
│   • 34 % of overhanging surface unsupported   ▸ show on model            │
│   • 1 trapped cavity (28 mm³) can't drain     ▸ show on model            │
│                                                                          │
│  What you can do                                                         │
│   ┌────────────────────────┐ ┌────────────────────────┐                  │
│   │ ⟲ Auto-orient          │ │ ⚙ Switch material      │                  │
│   │ DFM 46 → 71 (est.)     │ │ CF-Nylon handles 1.2mm │                  │
│   │ [Apply]                │ │ [Switch]               │                  │
│   └────────────────────────┘ └────────────────────────┘                  │
│                                                                          │
│   ┌────────────────────────────────────────────────────────────────┐     │
│   │ 👤 Talk to an engineer                                         │     │
│   │ Send this project to our team. We'll review and reply with a   │     │
│   │ quote within 4 working hours.                                  │     │
│   │ Email ⟨________________⟩  Phone ⟨__________⟩ (optional)        │     │
│   │ Notes ⟨_______________________________________________⟩        │     │
│   │                                          [ ▪ Send to team ]    │     │
│   └────────────────────────────────────────────────────────────────┘     │
└──────────────────────────────────────────────────────────────────────────┘
```

**Rules**
- Always offer a self-serve fix *before* the human hand-off. Auto-orient already
  computes the improved score — show the actual delta, not a vague promise.
- On send: confirmation screen + **email to customer** + **notification to the
  internal team** (Slack/email) + project status → `needs_help`. All three are
  currently missing.
- Set and display an SLA. "We'll reply within 4 working hours" converts far
  better than an unbounded "we'll be in touch."

### 1.6 Checkout — `/checkout`

```
┌──────────────────────────────────────────────────────────────────────────┐
│  Checkout · Project 04                              ①Details ②Pay ③Done  │
├──────────────────────────────────┬───────────────────────────────────────┤
│  CONTACT                         │  ORDER SUMMARY                        │
│  Name    ⟨_____________⟩         │  bracket_v3.stl  ×2      ₹  2,480     │
│  Email   ⟨_____________⟩         │  PETG · Black · 20 % · Standard       │
│  Phone   ⟨_____________⟩         │                                       │
│  Company ⟨_____________⟩         │  mount.stl       ×1      ₹  5,940     │
│  GSTIN   ⟨_____________⟩ optional│  CF-Nylon · Natural · 40 % · High     │
│                                  │  ───────────────────────────────      │
│  DELIVERY                        │  Subtotal                ₹  8,420     │
│  (•) Courier   3–5 days  ₹180    │  Post-processing         ₹    250     │
│  ( ) Pickup    Bengaluru  free   │  Shipping                ₹    180     │
│                                  │  GST 18 %                ₹  1,592     │
│  Address ⟨_______________⟩       │  ═══════════════════════════════      │
│  City ⟨______⟩ State ⟨______⟩    │  Total                   ₹ 10,442     │
│  PIN  ⟨______⟩                   │                                       │
│                                  │  Est. dispatch: 4 Aug 2026            │
│  PAYMENT                         │                                       │
│  (•) UPI / Card / Netbanking     │  [x] I accept the terms of service    │
│  ( ) Bank transfer               │                                       │
│  ( ) Pay later  (approved accts) │  [ ▪ Pay ₹10,442 ]                    │
│                                  │                                       │
│  [x] Create an account to track  │  🔒 Payments secured by ⟨gateway⟩     │
│      this order                  │                                       │
└──────────────────────────────────┴───────────────────────────────────────┘
```

**Rules**
- **Server recomputes the total before charging** (audit P0-1). The displayed
  price is a rendering of the server's `QuoteLine`s, never an input.
- GSTIN capture is required for B2B invoicing in India; make it optional but
  prominent.
- "Pay later" is gated on an account flag set by an admin, not self-selected.
- Account creation is an opt-in checkbox at checkout — this is how guest sessions
  become customers (see `TARGET-ARCHITECTURE.md` §4.1).
- Post-payment: order confirmation page + email with order number, itemised
  invoice PDF, and a tracking link.

### 1.7 Orders — `/orders` and `/order/:id`

The PRD asks for list + Kanban. Both views, one data source.

```
┌──────────────────────────────────────────────────────────────────────────┐
│  My Orders                    [ ▤ List ] [ ▦ Board ]     Search ⟨____⟩   │
├──────────────────────────────────────────────────────────────────────────┤
│  FW-1A2B3C   Project 04   3 parts   ₹10,442   ● In production   4 Aug    │
│  FW-19FE21   Project 02   1 part    ₹ 2,190   ● Shipped  ⟨track⟩ 28 Jul  │
│  FW-18DD04   Project 01   6 parts   ₹24,900   ✓ Delivered       12 Jul   │
└──────────────────────────────────────────────────────────────────────────┘

Board view — columns from the OrderStatus enum:
┌─────────┬─────────────┬───────────────┬────────────┬─────────┬──────────┐
│ Placed  │ Confirmed   │ In production │ QC         │ Ready   │ Shipped  │
├─────────┼─────────────┼───────────────┼────────────┼─────────┼──────────┤
│ ▪FW-1D  │ ▪FW-1C      │ ▪FW-1A        │            │ ▪FW-19  │ ▪FW-18   │
│ 2 parts │ 1 part      │ 3 parts       │            │ 1 part  │ 6 parts  │
└─────────┴─────────────┴───────────────┴────────────┴─────────┴──────────┘
```

Order detail shows a status timeline with timestamps, per-part thumbnails and
configs, the invoice, tracking number, and a **[Reorder]** button — which is only
possible because `OrderItem → QuoteLine` retains a full machine-consumable config
(`TARGET-ARCHITECTURE.md` §5.2).

---

## 2. Internal portal (operations + sales)

> **[Unreconciled conflict, `fix/architecture-beta`, 2026-07-31]** This
> branch already merged Internal + Admin into one role-gated `/dashboard`
> shell (`DashboardLayout.tsx`) — every `/internal/*` path below is now a
> redirect shim to its `/dashboard/*` equivalent (e.g. `/internal/quote/new`
> → `/dashboard/quote/new`), not a live standalone route. Same conflict as
> `docs/TARGET-ARCHITECTURE.md` §9's "three-portal split... stays" line —
> raised with the founder verbally, relayed answer was to keep the merge.
> Read every `/internal/...` path in §2 as its `/dashboard/...` equivalent;
> the pages/flows/IA themselves are otherwise accurate. See
> `docs/WORKFLOW.md`'s Portal Architecture section for the shipped shape.

Serves the team who quote manually, manage leads, and run production.

### 2.1 Information architecture

```
/internal              Dashboard — today's work
/internal/projects     Incoming leads ("Get Help" + abandoned carts)
/internal/quotes       Quotes: draft → sent → accepted/rejected
/internal/quote/new    Quote builder
/internal/orders       Order pipeline
/internal/production   Job board + machine assignment   (Phase 3, new)
/internal/customers    CRM                              (Phase 3, new)
```

### 2.2 Dashboard — `/internal`

Today: pending quotes + active orders. Target: a work queue with an SLA clock,
because the lead SLA promised at §1.5 has to be visible to someone.

```
┌──────────────────────────────────────────────────────────────────────────┐
│  Internal · ⟨Priya⟩                                    [+ New quote]     │
├──────────────────────────────────────────────────────────────────────────┤
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐        │
│  │ New leads│ │ Quotes   │ │ In prod  │ │ Pipeline │ │ Overdue  │        │
│  │    4     │ │ awaiting │ │    7     │ │ ₹2.4 L   │ │    1  ⚠  │        │
│  │  ⚠ 1 SLA │ │    6     │ │  orders  │ │ 30 days  │ │  SLA     │        │
│  └──────────┘ └──────────┘ └──────────┘ └──────────┘ └──────────┘        │
├──────────────────────────────────────────────────────────────────────────┤
│  NEEDS YOU NOW                                                           │
│  ⚠ Project 07 · rahul@acme.in · DFM 31 · waiting 5h 12m   [Open] [Quote] │
│  ● Project 06 · guest         · DFM 48 · waiting 1h 40m   [Open] [Quote] │
│  ● Quote Q-118 · sent 3d ago  · no response               [Follow up]    │
├──────────────────────────────────────────────────────────────────────────┤
│  PRODUCTION TODAY                    │  RECENT ACTIVITY                  │
│  Julia Advanced #2 · FW-1A · 2h left │  10:24 FW-1C payment received     │
│  Julia Pro #1     · FW-1B · queued   │  09:58 Project 07 sent to team    │
│  Julia Basic #3   · idle             │  09:12 Q-117 accepted → FW-1C     │
└──────────────────────────────────────┴───────────────────────────────────┘
```

### 2.3 Lead detail — `/internal/projects/:id`

The screen where a manual quote is won or lost.

```
┌──────────────────────────────────────────────────────────────────────────┐
│  ← Projects    Project 07 · rahul@acme.in       ⚠ SLA 5h 12m             │
│                                    [Assign ▾] [Quote] [Message customer] │
├────────────────────────────────────────┬─────────────────────────────────┤
│  PARTS (2)                             │  CUSTOMER                       │
│  ┌──────────────────────────────────┐  │  Rahul Menon                    │
│  │ ⟨3D⟩ manifold.stl    DFM 31 ✗    │  │  Acme Robotics · Bengaluru      │
│  │  CF-Nylon · 40 % · High · ×5     │  │  rahul@acme.in · +91 …          │
│  │  ⚠ thin walls (7)  ⚠ trapped     │  │  3 previous orders · ₹1.2 L LTV │
│  │    cavity  ⚠ 41 % overhang       │  │  [Open CRM record]              │
│  │  Auto-quote: ₹8,940 (unreliable) │  │                                 │
│  │  [Re-run DFM] [Re-slice] [Notes] │  │  CUSTOMER'S NOTE                │
│  └──────────────────────────────────┘  │  "Needs to survive 80 °C under  │
│  ┌──────────────────────────────────┐  │   the hood. Can we do PC?"      │
│  │ ⟨3D⟩ bracket.stl     DFM 88 ✓    │  │                                 │
│  │  PETG · 20 % · Std · ×2          │  │  INTERNAL NOTES                 │
│  │  Auto-quote: ₹2,480              │  │  ⟨_________________________⟩    │
│  └──────────────────────────────────┘  │  [Add note]                     │
├────────────────────────────────────────┴─────────────────────────────────┤
│  Auto-quote total ₹11,420 · not sent          [ ▪ Open in quote builder ] │
└──────────────────────────────────────────────────────────────────────────┘
```

### 2.4 Quote builder — `/internal/quote/new`

Exists (972 lines). The key additions are **margin override with audit** and
**send/accept mechanics**.

```
┌──────────────────────────────────────────────────────────────────────────┐
│  Quote Q-119 · draft          Customer ⟨Rahul Menon ▾⟩   From Project 07 │
├──────────────────────────────────────────────────────────────────────────┤
│  LINE ITEMS                                          [+ Add part]        │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │ manifold.stl  CF-Nylon▾ 40 %▾ High▾  Julia Pro▾  ×5                │  │
│  │   Engine price  ₹8,940     Override ⟨₹9,800⟩  reason ⟨_________⟩   │  │
│  │   Material ₹2,410 · Machine ₹4,980 · Labour ₹700 · Margin 25 %     │  │
│  │   ⚠ DFM 31 — surcharge rule "heavy support removal" +₹350 applied  │  │
│  └────────────────────────────────────────────────────────────────────┘  │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │ bracket.stl   PETG▾ 20 %▾ Standard▾  Julia Advanced▾  ×2           │  │
│  │   Engine price  ₹2,480     Override ⟨—⟩                            │  │
│  └────────────────────────────────────────────────────────────────────┘  │
├──────────────────────────────────────────────────────────────────────────┤
│  Subtotal ₹12,280 · Shipping ₹240 · GST ₹2,254 · Total ₹14,774           │
│  Valid until ⟨29 Aug 2026 ▾⟩   Message ⟨____________________________⟩    │
│                             [Save draft]  [Preview]  [ ▪ Send to customer]│
└──────────────────────────────────────────────────────────────────────────┘
```

**Rules**
- Overriding the engine price **requires a reason** and is logged (who, when,
  from, to). This is how the team later learns where the engine is systematically
  wrong — the single highest-value data source for pricing calibration.
- Changing material/quality/printer **re-slices and re-prices** the line.
- "Send" emails the customer a link to `/quote/:id` with accept/reject. Accept
  converts the quote to an order; reject captures a reason and routes back to the
  team. `QuoteLineItem.status` already exists for this (`draft|sent|accepted|
  rejected`) — wire it end-to-end.

### 2.5 Production board — `/internal/production` *(Phase 3, new)*

```
┌──────────────────────────────────────────────────────────────────────────┐
│  Production            [Board] [Machines] [Queue]        Week 31 ▾       │
├──────────┬───────────┬────────────┬───────────┬──────────┬──────────────┤
│ Queued   │ Assigned  │ Printing   │ Post-proc │ QC       │ Ready        │
├──────────┼───────────┼────────────┼───────────┼──────────┼──────────────┤
│ FW-1D/p1 │ FW-1C/p2  │ FW-1A/p1   │ FW-1B/p3  │          │ FW-19/p1     │
│ PETG 2h  │ Julia Adv │ Julia Pro#1│ support   │          │ packed       │
│          │ #2  4h    │ ▓▓▓▓░ 62 % │ removal   │          │              │
│          │           │ 1 h 34 left│           │          │              │
└──────────┴───────────┴────────────┴───────────┴──────────┴──────────────┘
   drag a card to move state · assigning a machine checks build-volume fit
```

Machine tab: per-printer utilisation, queue depth, availability toggle, current
job, and **actuals capture** (actual print time / mass on completion) — the input
that closes the pricing feedback loop.

---

## 3. Admin portal — configuration

> **[Unreconciled conflict, `fix/architecture-beta`, 2026-07-31]** Same note
> as §2 above — Admin is not a standalone portal today, it's the
> admin-role-gated subset of pages nested inside the same merged
> `/dashboard` shell (e.g. `/admin/pricing` → `/dashboard/engine`,
> `/admin/materials` → `/dashboard/materials`). Read every `/admin/...` path
> below as its `/dashboard/...` equivalent.

The user's explicit ask: *make it very clear how pricing settings, printers, and
processes are changed.* Every screen below follows the same contract:

> **Read the current value → edit with validation → preview the impact →
> save → see it audited.**

The **preview-the-impact** step is the important and currently missing one: an
admin should never change margin without seeing what it does to a real quote.

> **Full configuration spec:** [`PRICING-ENGINE-SPEC.md`](./PRICING-ENGINE-SPEC.md)
> §4–5 defines the config tables, the six-level resolution chain, and the
> per-technology screens. This section covers layout and interaction.

### 3.1 Admin IA

The organising decision: **materials, machines and parameters live *inside* a
technology, not beside it.** PLA belongs to FDM; PA12 belongs to SLS; Ti64
belongs to DMLS. A flat "Materials" page across five technologies becomes
unusable the moment the second technology goes live.

```
/admin                 Dashboard — revenue, margin, volume, engine health
/admin/pricing         Pricing engine
   ├── Global          margin · minimum · labour · electricity · overhead · tax · shipping
   ├── Technologies    FDM | SLA | SLS | MJF | DMLS      ← one tab each
   │     └── per technology:
   │           Parameters · Machines · Materials · Parameter sets
   │           Post-processing · DFM gate · Go-live checklist
   ├── Charges         one-off catalogue (joining, rush, custom finish)
   ├── Calibration     quoted vs actual per machine × material
   └── History         audit log, old → new, one-click revert
/admin/customers       Accounts, credit terms, per-customer pricing  (Phase 3)
/admin/users           Staff & roles
/admin/settings        Company, GST, tax, shipping, SLAs, integrations
```

Every technology tab has **identical inner structure**, so an admin who learns
FDM can configure DMLS. The inner forms are generated from `ProcessParameter`
rows — adding a sixth technology is a data migration, not a frontend project.

### 3.2 Pricing engine — `/admin/pricing`

Today `AdminEngine.tsx` (571 lines) has 4 tabs over `EngineSetting`,
`ProcessParameter`, `DfmRule`, `PostProcessingCharge`. Keep the structure; add
**live impact preview** and **audit**.

```
┌──────────────────────────────────────────────────────────────────────────┐
│  Pricing Engine                                    Engine v2.1 · 69 rows │
│  [ Global ] [ Per-process ] [ DFM rules ] [ Charges ] [ History ]        │
├──────────────────────────────────────────────────────────────────────────┤
│  GLOBAL SETTINGS                                        Search ⟨______⟩  │
│                                                                          │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │ Default margin                    ⟨ 25.0 ⟩ %      range 0–200      │  │
│  │ Applied to every quote unless the material overrides it.           │  │
│  │ last changed 12 Jul by vijay · 20 → 25                    [Reset]  │  │
│  ├────────────────────────────────────────────────────────────────────┤  │
│  │ Minimum unit price                ⟨  150 ⟩ ₹      range 0–10000    │  │
│  │ Price floor per unit. Small parts are dominated by setup cost.     │  │
│  ├────────────────────────────────────────────────────────────────────┤  │
│  │ Machine rate (default)            ⟨  100 ⟩ ₹/h    range 0–5000     │  │
│  │ Used when the selected printer has no rate of its own.             │  │
│  ├────────────────────────────────────────────────────────────────────┤  │
│  │ Startup cost per job              ⟨  100 ⟩ ₹                       │  │
│  │ Setup + first-layer labour. Amortised across quantity.             │  │
│  ├────────────────────────────────────────────────────────────────────┤  │
│  │ Support cost factor               ⟨ 0.50 ⟩ ratio                   │  │
│  │ Support material is charged at this fraction of part material.     │  │
│  ├────────────────────────────────────────────────────────────────────┤  │
│  │ Shipping rate ⟨80⟩ ₹/kg · minimum ⟨40⟩ ₹ · packaging ⟨1.20⟩ ×      │  │
│  ├────────────────────────────────────────────────────────────────────┤  │
│  │ Electricity rate ⟨ 8.0 ⟩ ₹/kWh              ← new, see arch §6.3   │  │
│  │ Overhead rate    ⟨  45 ⟩ ₹/h                ← new                  │  │
│  └────────────────────────────────────────────────────────────────────┘  │
│                                                                          │
│  ── IMPACT PREVIEW ────────────────────────────────────────────────────  │
│  Sample part ⟨bracket_v3.stl ▾⟩  PETG · 20 % · Standard · Julia Adv      │
│      current   ₹1,240      with your changes   ₹1,302   (+5.0 %)         │
│      Last 30 days of quotes would change by  +4.7 %  avg                 │
│                                                                          │
│                                   [Discard changes]  [ ▪ Save 3 changes ]│
└──────────────────────────────────────────────────────────────────────────┘
```

**Rules**
- Every field shows **unit, valid range, plain-language explanation, and last
  change**. The DB columns (`unit`, `minValue`, `maxValue`, `description`)
  already exist — surface them all.
- Changes stage until **Save**, so a multi-field edit is one atomic, auditable
  event rather than N silent PATCHes (today each field patches independently).
- Impact preview re-prices one saved sample part plus a 30-day backtest. This is
  the difference between "a form" and "a pricing console."
- Saving invalidates the config cache (already implemented) and writes an audit
  row.

**Per-process tab** — the same pattern grouped by family, driven by
`ProcessParameter`:

```
  Process family  [ FDM ] [ SLA ] [ DLP ] [ SLS ] [ MJF ] [ PolyJet ] [ Vacuum ]

  SLA parameters
   Layer cure time        ⟨ 6.0 ⟩ s/layer   Resin price       ⟨ 4500 ⟩ ₹/L
   Peel time              ⟨ 3.5 ⟩ s/layer   Support density   ⟨ 0.12 ⟩ ratio
   Vat amortisation       ⟨  12 ⟩ ₹/h       Wash + cure       ⟨  35 ⟩ ₹/part
   ⓘ These are engineering estimates, not measured shop costs. Calibrate
     against real jobs before quoting SLA commercially. (see ROADMAP D2)
```

**DFM rules tab** — the rule table exists; the evaluation wiring is the gap.

```
  Process ▾  Check ▾  Material ▾  Threshold   Severity   Action        Charge
  FDM        thin_wall   (all)      2.0 mm     warning    surcharge  → Heavy
                                                                       support
                                                                       removal
  FDM        thin_wall   CF-Nylon   1.2 mm     info       pass        —
  FDM        oversize    (all)      —          critical   consult     —
  *          manifold    (all)      —          critical   block       —
                                                          [+ Add rule]
  Actions:  pass · warn · surcharge · consult · block
  ⚠ Rules are stored but not yet evaluated in /pricing/calculate (ROADMAP C2).
```

### 3.2b Volume-based technology tab — SLA · SLS · MJF · DMLS

Non-FDM processes are priced from volume, so their tab shows a different rate set
(`PRICING-ENGINE-SPEC.md` §3.2). Same layout, different fields.

```
┌──────────────────────────────────────────────────────────────────────────┐
│  Pricing Engine ▸ Technologies ▸ SLS                    Status ⟨Draft ▾⟩ │
│  [Parameters] [Machines] [Materials] [Parameter sets] [Post] [DFM] [Live]│
├──────────────────────────────────────────────────────────────────────────┤
│  COSTING MODE                                                            │
│  ( ) Volume only        one blended ₹/cc, machine cost included          │
│  (•) Volume + time      material by volume, machine by derived time      │
│  ( ) Build allocation   full build economics — needs measured packing    │
│  ⓘ Fields the selected mode doesn't use are disabled below, so you can't │
│    accidentally charge machine cost twice.                               │
│                                                                          │
│  BILLING BASIS        ⟨Bounding box ▾⟩                                   │
│  ⓘ You charge for chamber space blocked, not just powder fused.          │
│                                                                          │
│  MATERIAL                                                                │
│  Powder cost      ⟨ 7,600 ⟩ ₹/kg   →  ₹7.60/cc  at 1.00 g/cm³            │
│  Refresh factor   ⟨ 1.50 ⟩ ×        virgin powder blended per build      │
│                                                                          │
│  BUILD OCCUPANCY                                                         │
│  Build-volume cost ⟨ 1.90 ⟩ ₹/cc    charged on the bounding box          │
│  Packing efficiency⟨ 10 ⟩ %    ⚠ still the seeded default — measure it   │
│                                                                          │
│  MACHINE TIME            ⓘ derived from geometry, never entered directly │
│  Layer height     ⟨ 0.12 ⟩ mm                                            │
│  Time per layer   ⟨ 10.0 ⟩ s/layer   recoat + spread + heat              │
│  Time per cc      ⟨  4.0 ⟩ s/cc      scan work · set 0 for DLP and MJF   │
│  Machine rate     ⟨  400 ⟩ ₹/h       from Machines tab                   │
│      → a 45 mm part = 375 layers × 10 s + 62 cc × 4 s = 1.11 h = ₹444    │
│                                                                          │
│  ── IMPACT PREVIEW ────────────────────────────────────────────────────  │
│  Sample ⟨housing.stl ▾⟩ PA12 · 62.4 cc part · 486 cc bbox · ratio 0.13   │
│      material ₹711 · occupancy ₹923 · machine ₹444 · post ₹60           │
│      current ₹2,650        with your changes ₹2,785   (+5.1 %)          │
│      Build: ₹42,000 · 17 parts/build · this part 6 %                    │
│                                                                          │
│                                 [Discard]  [ ▪ Save 3 changes ]          │
└──────────────────────────────────────────────────────────────────────────┘
```

**Rules that matter here**

- **Machine time is never a field.** There is no "hours per part" input anywhere.
  It is derived as `height ÷ layerHeight × timePerLayer + cc × timePerCc`, and the
  form shows the worked arithmetic live so the rate can be sanity-checked.
- **Enter rates in purchase units.** Powder is bought per kg, resin per litre.
  The form accepts ₹/kg or ₹/L and converts to ₹/cc using density, showing both.
  Staff should never do that arithmetic.
- **Costing mode disables the fields it doesn't use**, so double-counting machine
  cost against a blended ₹/cc rate is structurally impossible rather than merely
  discouraged.
- **Show the packing ratio on the sample part.** `0.13` immediately explains why
  occupancy (₹923) exceeds material (₹711) — it is a hollow part blocking chamber
  space it doesn't fill. That one number prevents most "why is this so expensive?"
  conversations.
- **Flag seeded defaults.** `packingEfficiency` and the two time rates start as
  engineering estimates; mark them until someone measures them, and block go-live
  on it.

### 3.3 Machines — `/admin/pricing → ⟨technology⟩ → Machines`

Scoped to the selected technology. `Printer` is renamed `Machine` because an SLA
vat and a DMLS system fill the same role without being printers.

```
┌──────────────────────────────────────────────────────────────────────────┐
│  Machine fleet                                          [+ Add printer]  │
├──────────────────────────────────────────────────────────────────────────┤
│  Name            Model         Build volume    Nozzle  ₹/h   Auto  Status│
│  Julia Basic #1  julia_basic   210×210×230     0.4     85    [x]   ● Idle│
│  Julia Adv  #2   julia_adv     280×280×300     0.4    120    [x]   ● Busy│
│  Julia Pro  #1   julia_pro_dual 300×300×400    0.6    180    [x]   ● Busy│
│  Snowflake  #1   snowflake     150×150×150     0.4     70    [ ]   ○ Off │
└──────────────────────────────────────────────────────────────────────────┘

Edit drawer:
┌────────────────────────────────────────────────────────────────────┐
│  Julia Advanced #2                                                 │
│  Display name    ⟨Julia Advanced #2⟩                               │
│  Slicer profile  ⟨julia_advanced ▾⟩  ✓ resolved in slicer-service  │
│      ⓘ This is what CuraEngine actually loads. Must exist.         │
│  Quality profile ⟨julia_extended  ▾⟩ ⚠ borrowed — no native profile│
│  Build volume    X ⟨280⟩ Y ⟨280⟩ Z ⟨300⟩ mm                        │
│  Nozzle          ⟨0.4⟩ mm                                          │
│  ── Economics ────────────────────────────────────────────────     │
│  Depreciation    ⟨ 95 ⟩ ₹/h        Power draw ⟨ 350 ⟩ W            │
│  Effective rate  ₹120/h  (95 + 0.35 kW × ₹8/kWh + overhead ₹45/h)  │
│  ── Availability ─────────────────────────────────────────────     │
│  [x] Available for production   [x] Eligible for auto-selection    │
│  Materials       [x] PLA [x] PETG [x] ABS [ ] CF-Nylon             │
│                                              [Cancel]  [ ▪ Save ]  │
└────────────────────────────────────────────────────────────────────┘
```

**Rules**
- **Profile keys are validated dropdowns**, not free text, backed by
  `GET /estimator/profiles`. This closes audit P1-2 — today an admin can create a
  printer the slicer has never heard of. FDM machines carry both a Tier 2 slicer
  profile and a Tier 1 kinematics profile; other technologies carry only Tier 1.
- Show the derived effective ₹/h so the economics are legible.
- Material compatibility drives which materials the customer sees per machine and
  feeds auto machine selection (`ROADMAP.md` P2-11).
- Warn visibly where a quality profile is borrowed rather than native — 8 Julia
  variants currently share `julia_extended` (`ROADMAP.md` P2-5).
- Show **calibration status** per machine × material pair: sample count,
  fitted correction, and residual error. This is where staff see whether the
  estimator can be trusted for that combination.

### 3.4 Materials — `/admin/pricing → ⟨technology⟩ → Materials`

```
┌──────────────────────────────────────────────────────────────────────────┐
│  Materials                    Process ⟨FDM ▾⟩  [x] Active only  [+ Add]  │
├──────────────────────────────────────────────────────────────────────────┤
│  Name       Process  ₹/g   Density  Colours       Slicer key    Active   │
│  PLA        FDM      2.40  1.24     ⬤⬤⬤⬤⬤ 5      pla       ✓   [x]      │
│  PETG       FDM      3.10  1.27     ⬤⬤⬤ 3        petg      ✓   [x]      │
│  CF-Nylon   FDM      8.50  1.16     ⬤ 1          cf-nylon  ✓   [x]      │
│  Std Resin  SLA      4.50  1.12     ⬤⬤ 2         —         ⚠   [x]      │
└──────────────────────────────────────────────────────────────────────────┘

Edit drawer:
┌────────────────────────────────────────────────────────────────────┐
│  CF-Nylon                                                          │
│  Name ⟨CF-Nylon⟩   Process ⟨FDM ▾⟩   Slicer key ⟨cf-nylon ▾⟩ ✓     │
│  Customer description ⟨Stiff, heat-resistant engineering nylon⟩    │
│  Price ⟨8.50⟩ ₹/g   Density ⟨1.16⟩ g/cm³   Waste ⟨8⟩ %             │
│  Colours  ⬤ Natural  [+ add colour]                                │
│  ── Pricing overrides (blank = use global) ───────────────────      │
│  Margin ⟨ 35 ⟩ %  ⓘ global is 25 %                                 │
│  Machine rate ⟨ — ⟩ ₹/h    Startup ⟨ — ⟩ ₹    Per-area ⟨ — ⟩ ₹/mm² │
│  ⚠ Overrides are exceptions. Prefer setting rates on the machine.  │
│  ── DFM thresholds ───────────────────────────────────────────      │
│  Min wall ⟨1.2⟩ mm   Max overhang ⟨50⟩ °   Warp risk ⟨High ▾⟩       │
│                                              [Cancel]  [ ▪ Save ]  │
└────────────────────────────────────────────────────────────────────┘
```

### 3.5 Processes — `/admin/processes`

```
┌──────────────────────────────────────────────────────────────────────────┐
│  Processes                                              [+ Add process]  │
├──────────────────────────────────────────────────────────────────────────┤
│  Name            Family   Pricing model      Multiplier  Materials  Live │
│  FDM             fdm      slicer-measured    1.00        3          [x]  │
│  SLA             sla      parametric         1.15        2          [x]  │
│  SLS             sls      parametric         1.30        1          [ ]  │
│  Vacuum Casting  vc       parametric+mould   1.00        2          [ ]  │
├──────────────────────────────────────────────────────────────────────────┤
│  ⓘ "slicer-measured" runs a real CuraEngine slice. "parametric" uses the │
│    first-principles model in process_models.py, tuned per family in the  │
│    Pricing Engine → Per-process tab.                                     │
└──────────────────────────────────────────────────────────────────────────┘
```

Turning a process **Live** should be gated on a checklist — has at least one
material, one capable machine, calibrated parameters, and DFM rules — so an
uncalibrated process cannot silently start quoting customers.

### 3.6 Settings & audit

`/admin/settings` — company + GSTIN, tax rates, invoice numbering, shipping
zones/rates, lead SLA, order status names, notification templates and recipients,
integration keys (payment gateway, email, Slack).

`/admin/audit` — every configuration change: who, when, what, old → new, and a
one-click revert. Non-negotiable once more than one person can change pricing.

---

## 4. Cross-cutting UX requirements

| Area | Requirement |
|---|---|
| **Loading** | Skeletons, never spinners-over-blank. Every async card shows what it is waiting for. |
| **Errors** | Every failure states what failed, what it means, and one action. No `console.warn`-only paths on customer flows. |
| **Empty states** | Every list has an empty state with a primary action. |
| **Mobile** | Customer portal fully responsive — the 3D viewer degrades to a static thumbnail below `sm`. Internal/Admin are tablet-and-up. |
| **Accessibility** | Keyboard-navigable configurator, visible focus, WCAG AA contrast, `aria-live` on price updates. |
| **Performance** | Landing interactive < 2 s on 4G; 3D viewer lazy-loaded; thumbnails generated once and cached. |
| **i18n-ready** | ₹ formatting and dates centralised now, even if English-only at launch. |
| **Design system** | Keep shadcn/Tailwind. Add tokens for the five part-card states and the three DFM verdicts so they are consistent everywhere. |
