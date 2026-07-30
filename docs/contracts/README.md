# Interface Contracts

**These files are the reason three engineers can work in parallel.** Each one is
the frozen boundary between two tracks. Code against the contract, not against the
other person's half-finished implementation.

## The rule

> A PR that changes any file in `docs/contracts/` requires approval from **all
> three track owners.** Everything else needs one reviewer.

Changing a contract invalidates other people's in-flight work. That is fine when
it is deliberate and everyone knows; it is expensive when it is a surprise.

## The contracts

| File | Boundary | Producer | Consumers |
|---|---|---|---|
| [`estimate.md`](./estimate.md) | backend ↔ estimator (both tiers) | Track B | Track A |
| [`pricing-quote.md`](./pricing-quote.md) | frontend ↔ backend pricing | Track A + B | Track C |
| [`dfm.md`](./dfm.md) | backend ↔ DFM service *(separate repo)* | external | Track A, B |
| [`orders.md`](./orders.md) | frontend ↔ backend commerce | Track A | Track C |
| [`admin-config.md`](./admin-config.md) | frontend ↔ backend config | Track A + B | Track C |

## How to work against a contract you don't own

| Track | Technique |
|---|---|
| **C (frontend)** | MSW handlers generated from the examples in each contract. Never wait for a real endpoint. |
| **B (engines)** | Fixture meshes + a fake config resolver. The estimator is pure — it needs no backend at all. |
| **A (platform)** | A fake estimator returning canned responses keyed by geometry hash. Swap it for the real one at an integration checkpoint. |

Fakes live in `tests/fakes/` in each app and are **committed**, so anyone can run
any track's tests without the whole stack.

## Versioning

Every contract carries a version. Responses echo the version of the engine that
produced them (`engineVersion`, `estimatorVersion`, `dfmVersion`), and those are
snapshotted onto the `QuoteLine`. A quote from six months ago must remain
explainable.

Additive changes (new optional field) bump the minor version and need no
coordination beyond the approval rule. Removing or re-typing a field is a major
bump and needs an integration checkpoint.
