# `layer-dependencies` — sub-layers (Python)

## What this proves

A dotted layer name is a sub-layer: `domain.billing.tax` is in `domain.billing`, which is in
`domain`. This case pins the three rules of the hierarchy: the most specific key governs a
class, a reference inside the layer of that key is free, and a listed layer permits its
sub-layers.

**Engine:** A — drift — `cdec check`
**Constraint:** [`layer-dependencies`](../../../../../docs/RULES_CATALOGUE.md#layer-dependencies)
**Language:** Python
**Runner:** `tests/case_runner.py::_run_check`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | Engine and language |
| `inputs/rules.yaml` | One rule entry. Its `allow:` matrix has a key for a layer and a key for one of its sub-layers |
| `inputs/src/billing/invoice.py` | `domain.billing`, the sub-layer with a key of its own |
| `inputs/src/billing/tax.py` | `domain.billing.tax`, a sub-sub-layer with no key |
| `inputs/src/shipping/parcel.py` | `domain.shipping`, a sub-layer with no key |
| `inputs/src/shared/money.py` | `domain.shared`, the leaf of the domain |
| `inputs/src/db/tables.py` | `infrastructure.db`, a sub-layer of a listed layer |
| `inputs/src/services/billing_service.py` | `application` |

### Why each element is there

| Element | Demonstrates |
| --- | --- |
| `billing.Invoice` | Governed by its own key `domain.billing`. Money is listed, TaxRule is inside, Parcel is neither. **A violation.** |
| `billing.TaxRule` | No key for `domain.billing.tax`, so the key above it governs it (clause 2). **A violation** on Parcel |
| `shipping.Parcel` | No key for `domain.shipping`, so `domain` governs it. Its reference to Invoice is inside `domain` (clause 3) |
| `shared.Money` | The target that `domain.billing` lists |
| `db.InvoiceTable` | `[domain]` permits `domain.billing` (clause 4) |
| `services.BillingService` | `[domain]` does not permit `infrastructure.db`. **A violation** |

## Expected output

`outputs/violations.json` — one row per violation, sorted by `(rule, element, member)`.

```json
[
  {"element": "billing.Invoice", "member": "domain.billing->domain.shipping:shipping.Parcel"},
  {"element": "billing.TaxRule", "member": "domain.billing.tax->domain.shipping:shipping.Parcel"},
  {"element": "services.BillingService", "member": "application->infrastructure.db:db.InvoiceTable"}
]
```

(`rule` is `layering` and `severity` is `error` in each row.)

## Baseline provenance

**Computed by hand** from the rules below, then checked against the engine. The engine gave
the same three rows.

## Walkthrough

### The rules, stated once

1. A dotted name is a sub-layer. A class is in its own layer and in each layer above it.
2. The constraint of a class is the most specific `allow` key that holds its layer: its own
   layer, or the nearest layer above it that is a key. With no such key, the class is free.
3. A reference to a class inside the layer of that key is always permitted.
4. A listed layer permits itself and each of its sub-layers.
5. A reference to an untagged class is ignored.
6. The member is `{source_layer}->{target_layer}:{target}`, with the full layer names, so a
   flat project keeps its keys.

### Applying them

| Edge | Source layer | Key that governs | Target layer | Verdict |
| --- | --- | --- | --- | --- |
| `Invoice -> Money` | domain.billing | domain.billing | domain.shared | ✅ listed |
| `Invoice -> TaxRule` | domain.billing | domain.billing | domain.billing.tax | ✅ inside the key (3) |
| `Invoice -> Parcel` | domain.billing | domain.billing | domain.shipping | ❌ **fires** |
| `TaxRule -> Money` | domain.billing.tax | domain.billing (2) | domain.shared | ✅ listed |
| `TaxRule -> Parcel` | domain.billing.tax | domain.billing (2) | domain.shipping | ❌ **fires** |
| `Parcel -> Invoice` | domain.shipping | domain (2) | domain.billing | ✅ inside the key (3) |
| `InvoiceTable -> Invoice` | infrastructure.db | infrastructure (2) | domain.billing | ✅ `domain` covers it (4) |
| `BillingService -> Invoice` | application | application | domain.billing | ✅ `domain` covers it (4) |
| `BillingService -> InvoiceTable` | application | application | infrastructure.db | ❌ **fires** |

### Elements that produce nothing

| Element | Why it is absent from the output |
| --- | --- |
| `shipping.Parcel` | `domain` governs it, and its target is inside `domain`. The key of `domain.billing` restricts billing, not the classes that use billing. |
| `shared.Money` | It references nothing. |
| `db.InvoiceTable` | `infrastructure: [domain]` covers each sub-layer of `domain`. |

## Why this proves the code is correct

- **It pins:** the most specific key governs, a sub-layer with no key takes the key above
  it, a reference inside the key is free, and a listed layer covers its sub-layers.
- **It would catch:** a lookup that matched only the exact layer name (TaxRule would pass,
  InvoiceTable and BillingService → Invoice would fail), a lookup that took the least
  specific key (Invoice → Parcel would pass), and a list match on exact names only.
- **It does not cover:** a key for a layer that no class has, and the flat semantics; see
  `../python/`.

## How to run and debug

```bash
make test-case CASE=check/layer-dependencies/python-sub-layers
make debug-case CASE=check/layer-dependencies/python-sub-layers
```

**Start here:** breakpoint in `governing_layer` in
`src/code_constraints/lint/rules/layer_dependencies.py`.

## When to change this case

A red run is a regression until proven otherwise. Do not regenerate the baseline to get
green. If the requirement changed, add a new case for the new behaviour and retire this one
explicitly.
