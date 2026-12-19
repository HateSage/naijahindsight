# 🇳🇬 NaijaHindsight

**Your Nigerian data platform on-call agent.**

> "Dashboard waka break since 3AM!" NaijaHindsight walks your data
> lineage to find what broke, ranks who is affected, and writes the
> postmortem into memory — so the next incident starts where this one
> ended.

## Quick start

No installs, no Docker, no API keys, no network — Python 3.10+ standard
library only.

```bash
# Investigate an incident (you'll be asked to approve the proposed actions)
python3 run_agent.py "Orders table show NULL values in customer_id since 3:00 AM. Customer care is receiving complaints from Lagos and Port Harcourt customers."

# Run it again with a similar incident — it recalls the first postmortem
python3 run_agent.py "Orders table again show NULL values in customer_id since 4:15 AM, Abuja customers complaining"

# Non-interactive / machine-readable
python3 run_agent.py --auto-approve "Payments dashboard is stale since 6:00 AM"
python3 run_agent.py --json --auto-approve "Orders table show NULL values in customer_id since 3:00 AM"
```

Postmortems are stored in `.naijahindsight/memory.json` (override with
`--memory PATH` or the `NAIJAHINDSIGHT_MEMORY` environment variable).
Delete that file to reset the agent's memory.

## Web UI

```bash
python3 serve.py            # then open http://localhost:8765
python3 serve.py --port 9000
```

A dark ops-console page (stdlib `http.server`, no installs, no external
fonts or CDNs): paste an incident, watch the 9 phases run, see the
lineage graph with affected consumers and blast-radius scores, review
root-cause hypotheses, then approve or reject at the human gate —
nothing commits and no postmortem is saved until you approve. A
second-incident preset and a reset-memory button make the memory loop
easy to replay; past postmortems are listed in the memory panel, and a
similar incident shows a "Memory hit" banner recalling the last one.
The UI and CLI share the same engine and memory file.

## What it does

A 9-phase investigation pipeline:

1. **Intake** — parses free text: asset/table, symptom (NULLs, stale,
   duplicates, drops…), column, time (WAT), and affected regions
   (Lagos, Abuja, Port Harcourt…).
2. **Resolve** — matches the incident to a catalog asset (longest-alias
   match; says so when it has to guess).
3. **Recall** — searches past postmortems for similar incidents (same
   asset / symptom / column) and starts from the previous root cause.
4. **Impact** — walks downstream lineage and scores blast radius per
   consumer (formula below), listing owners to notify.
5. **Root cause** — ranks hypotheses with evidence from the upstream
   lineage; a previously-seen cause gets a confidence boost.
6. **Propose** — dry-run action list: tag the asset `naija-degraded`,
   notify owners, banner affected dashboards, open a fix task.
7. **Human gate** — nothing is committed without your approval
   (`--auto-approve` skips the prompt for demos/CI).
8. **Commit** — records the approved actions.
9. **Learn** — saves the postmortem to memory for the next incident.

### Blast-radius formula (deterministic)

For each downstream consumer within `--max-hops` (default 3):

```
score = type_weight × criticality × owner_factor ÷ hops
```

`type_weight`: report 3.0, ML model 2.5, dashboard 2.0, view 1.5,
dataset 1.0. `criticality` is 1–5 per asset. `owner_factor` is 1.2 when
a named owner must be notified, else 1.0. The total is the sum over all
affected consumers — e.g. the regulatory report downstream of `orders`
scores 3.0 × 5 × 1.2 = 18.0, the highest single consumer.

## The sample catalog

The bundled lineage graph models a Nigerian fintech platform:
`raw_customers` / `raw_orders` → staging → curated `orders` →
payments dashboard, fraud model, regulatory (CBN) report, customer-care
view, and revenue report, each with owners and criticality. It is a
**sample catalog standing in for a live DataHub catalog** — clearly
labelled in `backend/src/naijahindsight/engine.py`. Nigerian touches:
WAT time parsing, region detection, and `naija-degraded` tagging.

## Honest limits

- **Sample catalog, not live DataHub.** `adapters.py` contains clearly
  labelled stubs for a future DataHub (MCP/GraphQL) integration and an
  optional LLM drafter; neither is wired up or required.
- **Deterministic engine, no LLM.** Intake parsing and root-cause
  ranking are rules over the lineage graph — predictable and testable,
  but only as good as the catalog and symptom patterns.
- **Commit records actions locally** (postmortem JSON); it does not yet
  apply tags/banners to a real catalog or message owners.
- Memory recall matches on asset/symptom/column, not semantic
  similarity.

## Tests

```bash
python3 -m unittest discover -s backend/tests -v
```

Covers intake parsing, lineage walks, blast-radius scoring, the
approval gate, and memory recall across runs.

## Project layout

```
run_agent.py                     # CLI entry point (uses your incident text)
serve.py                         # web UI server (stdlib http.server)
frontend/index.html              # single-page ops-console UI
backend/
  pyproject.toml                 # valid TOML, zero runtime dependencies
  requirements.txt               # stdlib-only note
  src/naijahindsight/
    engine.py                    # catalog, intake, lineage, scoring, memory
    cli.py                       # terminal UI, --json, --auto-approve
    adapters.py                  # optional DataHub/LLM stubs (not live)
  tests/test_engine.py           # unittest suite
examples/naija-001.json          # sample incident
```

## Acknowledgements

Inspired by the original [Hindsight](https://github.com/gmassello/hindsight)
on-call agent by Germán Massello — the lineage-walk + postmortem-memory
idea — reimplemented here as a deterministic, stdlib-only slice for
Nigerian data teams. Built with AI assistance.

## License

Apache 2.0 — see [LICENSE](LICENSE).
