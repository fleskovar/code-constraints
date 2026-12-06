# `architecture` — the order platform (spec 21.6)

## What this proves

This is the acceptance case of phase 6, the solution architecture view. A repository of three services in three languages, plus Postgres and Kafka, reproduces the relation table of spec 21.6. That includes the **undeclared** relation (Payments writes the `orders` table), the **ownership** breach it causes, and the **stale** one (Notifications no longer consumes `payments`). The dual write of `OrderService.place` is rolled up onto the Orders → Kafka relation.

**Engine:** architecture (R- keys, like the reference gate)  
**Constraint:** [`architecture`](../../../../../../docs/RULES_CATALOGUE.md#architecture)  
**Language:** polyglot: each container is analysed in its own language  
**Runner:** `tests/case_runner.py::_run_architecture`

## Inputs

`inputs/` plays the role of `.cdec/`, and `inputs/src/` is the repository.

| File | What it is |
| --- | --- |
| `inputs/case.yaml` | `engine: architecture`, `language: polyglot` |
| `inputs/rules.yaml` | `platform-architecture`: type `architecture`, also reporting `dual_write` rolled up onto relations |
| `inputs/architecture.yaml` | the declared layer: `root: inputs/src`, six allowed relations, and who owns `orders` and `payments` |
| `inputs/effects.yaml` | opt-in packs `confluent-kafka` and `stripe-dotnet`; `sql: true` on each service's database stub |
| `inputs/src/docker-compose.yml` | the five containers, their replicas, and the hosts their environment names |
| `inputs/src/orders/` | Python, FastAPI: `OrderService.place` inserts into `orders`, then sends to the Kafka topic `orders` |
| `inputs/src/payments/` | C#, ASP.NET Core (`Sdk.Web`): consumes `orders`, writes `payments` **and `orders`**, charges Stripe |
| `inputs/src/notifications/` | TypeScript, Node: its `payments` consumer was removed |

### How each element is derived

| Element | Derived from |
| --- | --- |
| `orders` (FastAPI, ×N) | `FastAPI()` in `orders/app/main.py`; the project folder is the one with `pyproject.toml`; compose `replicas: 4` |
| `payments` (ASP.NET Core, ×N) | `Payments.csproj` on `Microsoft.NET.Sdk.Web`; compose build context `./payments`, `replicas: 2` |
| `notifications` (Node, ×1) | `package.json` with a `main`; compose starts one instance when no `replicas` is given |
| `postgres` (PostgreSQL 16), `kafka` (Kafka 3.7) | compose services with only an `image:` |
| `stripe` (external) | the `stripe` lane of the `stripe-dotnet` pack, a built-in SDK external |
| orders → postgres (`orders`), W | `INSERT INTO orders …`: `sql: true` makes it W on lane `db`, target `orders`. `db` lands on the only SQL store |
| orders → kafka (`orders`), E | `send_and_wait("orders", …)` (the `aiokafka` pack): E on `kafka`, target `orders` |
| payments → kafka (`orders`), R | `_consumer.Subscribe("orders")` (`confluent-kafka`): R on `kafka`, target `orders` |
| payments → postgres (`payments`), W | `INSERT INTO payments …` |
| payments → postgres (`orders`), W | `UPDATE orders SET status …`: the change under review |
| payments → stripe | `PaymentIntentService.CreateAsync` (`stripe-dotnet`): a sync relation to the external system |
| notifications → kafka (`payments`), R | declared only: nothing in `notifications/` reads Kafka |

## Expected output

| rule | element | detail |
| --- | --- | --- |
| `platform-architecture` | `notifications` | `stale:notifications->kafka:payments` |
| `platform-architecture` | `orders` | `hazard:dual_write:orders->kafka:orders` |
| `platform-architecture` | `payments` | `ownership:postgres/orders` |
| `platform-architecture` | `payments` | `undeclared:payments->postgres:orders` |

## Walkthrough

`cdec architecture --config inputs` (run from the case folder) prints spec 21.6's table:

```
relation                           style  kinds  declared  derived  finding
notifications → kafka (payments)   async  R      yes       no       stale
orders → kafka (orders)            async  E      yes       yes      dual_write@app.OrderService.place
orders → postgres (orders)         data   W      yes       yes
payments → kafka (orders)          async  R      yes       yes
payments → postgres (orders)       data   W      no        yes      undeclared
payments → postgres (payments)     data   W      yes       yes
payments → stripe                  sync   calls  yes       yes
```

1. **Undeclared.** No declared relation matches `payments → postgres` via `orders`. The declared one names `via: payments`.
2. **Ownership.** `ownership: {postgres/orders: orders}` says only `orders` writes that table, and `payments` does.
3. **Stale.** The declared relation `notifications → kafka (payments)` matches no derived relation.
4. **Dual write.** `OrderService.place` writes `db` at s1 and emits on `kafka` at s2, with no atomic scope over both. That hazard is on lane `kafka`, at the step of the Kafka relation's evidence, so it rolls up onto `orders → kafka`. `rules.yaml` lists `dual_write`, so it is reported.
5. **Nothing else.** `CaptureAsync` charges Stripe on its own, so Payments has no dual write. Every other derived relation is declared.

## Why this proves the code is correct

- **It pins:**
  - container discovery from three kinds of entry point and a compose file;
  - one behaviour model per container, each in its own language;
  - lanes landing on stores and brokers, with the table or topic as `via`;
  - matching producers and consumers on a topic;
  - an SDK lane as an external system;
  - the comparison of declared and derived relations, both ways;
  - data ownership;
  - hazard roll-up.
- **It would catch:**
  - relations keyed without `via` (the undeclared `orders` write would hide behind the declared `payments` one);
  - a stale relation reported as passing;
  - a hazard rolled up onto the wrong relation;
  - a container analysed in the wrong language (its relations vanish).
- **It does not cover:** Kubernetes, Helm, Terraform, HTTP relations by host, and the baseline. [`tests/test_architecture.py`](../../../../../test_architecture.py) does.

## How to run and debug

```bash
make test-case CASE=architecture/architecture/polyglot/order-platform
cd tests/cases/architecture/architecture/polyglot/order-platform
cdec architecture --config inputs                 # the table and the findings
cdec architecture --config inputs -o arch.svg     # the drawing
cdec esd app.OrderService.place inputs/src/orders --lang python --config inputs
```

**Start here:** `code_constraints/effects/architecture/derive.py::_land`, and `compare.py::compare`.

## When to change this case

A red run is a regression until proven otherwise. Spec 21.6 documents this table.
