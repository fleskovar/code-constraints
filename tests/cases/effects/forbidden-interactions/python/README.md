# `forbidden-interactions` — the UI reads the domain, never writes it (Python)

## What this proves

This is the Phase 4 acceptance case: **`ui-reads-domain-only` fails on a write and passes on a read**. A layer rule allows `shop.ui` to import `shop.domain`, because the UI must show the cart. Only behaviour separates showing the cart from changing it.

The write can happen two ways, and both fail:

- **directly:** `self.cart.total = 0`;
- **through a domain method the UI calls:** `self.cart.add(...)` mutates `items` and `total`.

**Engine:** effects (`E-` keys)  
**Constraint:** [`forbidden-interactions`](../../../../../docs/RULES_CATALOGUE.md#forbidden-interactions)  
**Language:** Python  
**Runner:** `tests/case_runner.py::_run_effects`

## Inputs

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: effects`, `language: python` |
| `inputs/rules.yaml` | `ui-reads-domain-only`: `from: [shop.ui.**]`, `to: [shop.domain.**]`, `kinds: [W, M, E]` |
| `inputs/src/shop/domain/cart.py` | `Cart` with `items`, `total`, `add()` and `count()` |
| `inputs/src/shop/ui/views.py` | `CartView` (reads), `AddButton` (writes through `add`) and `ResetLink` (writes a field) |

### Why each element is there

| Element | Interaction with the domain | Fails? |
| --- | --- | --- |
| `CartView.render` | `self.cart.count()`, `self.cart.total`: reads | **no** |
| `AddButton.on_click` | `self.cart.add(item, 10)`: **M** on `Cart.items` and `Cart.total`, through the call | yes, two rows |
| `ResetLink.on_click` | `self.cart.total = 0`: **M** on `Cart.total`, directly | yes |
| `Cart.add` | the domain writing its own state | no (not in `from`) |

## Expected output

| rule | element | detail |
| --- | --- | --- |
| `ui-reads-domain-only` | `shop.ui.AddButton` | `shop.ui.AddButton->shop.domain.Cart.items:M` |
| `ui-reads-domain-only` | `shop.ui.AddButton` | `shop.ui.AddButton->shop.domain.Cart.total:M` |
| `ui-reads-domain-only` | `shop.ui.ResetLink` | `shop.ui.ResetLink->shop.domain.Cart.total:M` |

The element is the acting component, which is a class. The detail is `source->target:kinds`.

## Walkthrough

1. **Direct edges.** `cdec components` shows `ResetLink → Cart.total M` and `Cart → Cart.items/total M`. For `AddButton` and `CartView` it shows only `calls` edges to `Cart`: the graph attributes each write to the function that performs it.
2. **Writes through calls.** The rule also reads each function's transitive effects. `AddButton.on_click` has **M** on `shop.domain.Cart.items` and `Cart.total` *via* `Cart.add (line 21)`. Those effects target a lane that `AddButton` does not own, so they count as `AddButton → Cart.*` interactions. This is spec 19.3's aggregation of every ESD message.
3. **Reads.** `CartView.render` reaches no W, M or E effect, so it passes.
4. **A component's own state** reached through its own helpers is skipped. Without that, every owner would interact with itself.

## Why this proves the code is correct

- **It pins:** the read/write distinction; writes through a collaborator's method; and per-component rows with a stable detail.
- **It would catch:**
  - a direct-only rule, which would drop the `AddButton` rows;
  - reads reported;
  - the domain's own `add` reported as a UI interaction.

## How to run and debug

```bash
make test-case CASE=effects/forbidden-interactions/python
cdec components --scope subsystem:shop
cdec explain <E-key>
```

**Start here:** `code_constraints/lint/rules/interaction_rules.py::ForbiddenInteractions`.

## When to change this case

A red run is a regression until proven otherwise.
