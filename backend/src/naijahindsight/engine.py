"""NaijaHindsight deterministic incident-investigation engine.

Stdlib only. The bundled catalog below is a *sample* Nigerian fintech
lineage graph standing in for a live DataHub catalog — it is labelled as
such everywhere. Optional DataHub/LLM adapters live in adapters.py and
are not required for this demo path.
"""
from __future__ import annotations

import json
import re
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

# ---------------------------------------------------------------- catalog

@dataclass(frozen=True)
class Asset:
    id: str
    name: str
    type: str            # dataset | dashboard | ml_model | report | view
    owner: str
    criticality: int     # 1 (low) .. 5 (critical)
    description: str = ""
    aliases: tuple = ()


ASSETS = [
    Asset("raw_customers", "raw_customers", "dataset", "data-platform", 4,
          "Raw customer records landed from the core banking feed.",
          ("raw customers", "customers table", "customer table")),
    Asset("raw_orders", "raw_orders", "dataset", "data-platform", 4,
          "Raw order/transaction events landed from the payments switch.",
          ("raw orders",)),
    Asset("stg_customers", "stg_customers", "dataset", "data-platform", 3,
          "Cleaned, deduplicated customers.", ("staging customers",)),
    Asset("stg_orders", "stg_orders", "dataset", "data-platform", 3,
          "Cleaned orders, joined to customers on customer_id.",
          ("staging orders",)),
    Asset("orders", "orders (order_entry_db)", "dataset", "data-platform", 5,
          "Curated orders table consumed across the business.",
          ("orders table", "orders", "order_entry_db", "order entry")),
    Asset("payments_dashboard", "Payments dashboard", "dashboard",
          "finance-analytics", 5,
          "Executive payments volume/value dashboard.",
          ("payments dashboard", "dashboard")),
    Asset("fraud_model", "Fraud detection model", "ml_model", "risk-ml", 5,
          "Real-time fraud scoring model fed by orders features.",
          ("fraud model", "fraud detection")),
    Asset("cbn_report", "Regulatory (CBN) report", "report", "compliance", 5,
          "Daily regulatory returns report.",
          ("cbn report", "regulatory report", "cbn")),
    Asset("customer_care_view", "Customer-care view", "view",
          "customer-experience", 4,
          "Support agents' customer/order lookup view.",
          ("customer care", "customer-care", "support view")),
    Asset("revenue_report", "Revenue report", "report", "finance-analytics", 3,
          "Daily revenue reconciliation report.", ("revenue report",)),
    Asset("ops_monitor", "Ops freshness monitor", "dashboard", "data-platform", 2,
          "Pipeline freshness/row-count monitor.", ("ops monitor",)),
]

# upstream -> downstream
EDGES = [
    ("raw_customers", "stg_customers"),
    ("raw_orders", "stg_orders"),
    ("stg_customers", "orders"),
    ("stg_orders", "orders"),
    ("stg_orders", "ops_monitor"),
    ("orders", "payments_dashboard"),
    ("orders", "fraud_model"),
    ("orders", "cbn_report"),
    ("orders", "customer_care_view"),
    ("orders", "revenue_report"),
]

TYPE_WEIGHTS = {"dataset": 1.0, "view": 1.5, "dashboard": 2.0,
                "ml_model": 2.5, "report": 3.0}

REGIONS = ["Lagos", "Abuja", "Port Harcourt", "Kano", "Ibadan", "Enugu",
           "Benin City", "Kaduna", "Jos", "Abeokuta", "Onitsha", "Warri"]

SYMPTOMS = [
    ("nulls", r"\bnulls?\b|empty values|missing values"),
    ("stale", r"\bstale\b|not updating|delayed|late|old data|freshness"),
    ("duplicates", r"duplicate|duplicated|double.count"),
    ("drop", r"\bdrop(ped)?\b|row count|fewer rows|missing rows"),
    ("spike", r"\bspike\b|surg|too many"),
    ("schema", r"schema|column (renamed|removed|changed|missing)"),
    ("wrong_values", r"wrong|incorrect|mismatch|doesn'?t match"),
]


class Catalog:
    """Bundled sample catalog (stand-in for a live DataHub catalog)."""

    def __init__(self, assets=ASSETS, edges=EDGES):
        self.assets = {a.id: a for a in assets}
        self.down = {a.id: [] for a in assets}
        self.up = {a.id: [] for a in assets}
        for u, d in edges:
            self.down[u].append(d)
            self.up[d].append(u)

    def walk(self, start: str, direction: str, max_hops: int = 3):
        """BFS lineage walk. Returns [(asset, hops), ...] excluding start."""
        adj = self.down if direction == "downstream" else self.up
        seen, out, queue = {start}, [], deque([(start, 0)])
        while queue:
            node, hops = queue.popleft()
            if hops >= max_hops:
                continue
            for nxt in adj[node]:
                if nxt not in seen:
                    seen.add(nxt)
                    out.append((self.assets[nxt], hops + 1))
                    queue.append((nxt, hops + 1))
        return out


# ------------------------------------------------------------------ intake

@dataclass
class Incident:
    raw_text: str
    asset_id: Optional[str] = None
    asset_name: Optional[str] = None
    symptom: str = "unknown"
    column: Optional[str] = None
    since: Optional[str] = None       # e.g. "3:00 AM WAT"
    regions: list = field(default_factory=list)
    resolved: bool = False


def parse_incident(text: str, catalog: Catalog) -> Incident:
    low = text.lower()
    inc = Incident(raw_text=text)

    # Asset: earliest mention wins (the subject of the report), longest
    # alias breaks ties so "raw orders" beats "orders" at the same spot.
    best = None  # (position, -len(alias), asset)
    for asset in catalog.assets.values():
        for alias in (asset.name.lower(), asset.id.replace("_", " "),
                      *asset.aliases):
            pos = low.find(alias) if alias else -1
            if pos >= 0:
                key = (pos, -len(alias))
                if best is None or key < best[0]:
                    best = (key, asset)
    if best:
        inc.asset_id, inc.asset_name, inc.resolved = best[1].id, best[1].name, True
    # (best[0] is the match key, best[1] the asset)
    else:  # fall back to the most-consumed table, and say so via resolved=False
        inc.asset_id, inc.asset_name = "orders", catalog.assets["orders"].name

    for name, pattern in SYMPTOMS:
        if re.search(pattern, low):
            inc.symptom = name
            break

    m = re.search(r"\b(?:in|on|for)\s+(?:the\s+)?([a-z][a-z0-9_]*_[a-z0-9_]+)\b", low)
    if m:
        inc.column = m.group(1)

    m = re.search(r"\b(\d{1,2}:\d{2})\s*(am|pm)?\b", low)
    if m:
        inc.since = f"{m.group(1)} {(m.group(2) or '').upper()} WAT".replace("  ", " ").strip()
        if not m.group(2):
            inc.since = f"{m.group(1)} WAT"

    inc.regions = [r for r in REGIONS if r.lower() in low]
    return inc


# ------------------------------------------------------------------ memory

class Memory:
    """Local JSON postmortem store — the memory loop."""

    def __init__(self, path):
        self.path = Path(path)

    def load(self) -> list:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, OSError):
            return []

    def save_postmortem(self, record: dict) -> dict:
        records = self.load()
        records.append(record)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(records, indent=2))
        return record

    def recall(self, inc: Incident) -> list:
        """Past postmortems similar to this incident, best match first."""
        scored = []
        for rec in self.load():
            score, reasons = 0, []
            if rec.get("asset_id") == inc.asset_id:
                score += 3; reasons.append("same asset")
            if rec.get("symptom") == inc.symptom and inc.symptom != "unknown":
                score += 3; reasons.append("same symptom")
            if inc.column and rec.get("column") == inc.column:
                score += 2; reasons.append(f"same column ({inc.column})")
            if score >= 3:
                scored.append({**rec, "_match_score": score,
                               "_match_reasons": reasons})
        return sorted(scored, key=lambda r: -r["_match_score"])


# -------------------------------------------------------------- blast radius

def blast_radius(catalog: Catalog, asset_id: str, max_hops: int = 3):
    """Deterministic blast-radius score.

    Per downstream consumer:
        score = type_weight x criticality x owner_factor / hops
    owner_factor is 1.2 when a named owner must be notified, else 1.0.
    Total is the sum over all downstream consumers within max_hops.
    """
    entries = []
    for asset, hops in catalog.walk(asset_id, "downstream", max_hops):
        owner_factor = 1.2 if asset.owner else 1.0
        score = TYPE_WEIGHTS.get(asset.type, 1.0) * asset.criticality \
            * owner_factor / hops
        entries.append({"asset_id": asset.id, "name": asset.name,
                        "type": asset.type, "owner": asset.owner,
                        "criticality": asset.criticality, "hops": hops,
                        "score": round(score, 2)})
    entries.sort(key=lambda e: -e["score"])
    return entries, round(sum(e["score"] for e in entries), 2)


# --------------------------------------------------------------- root cause

def root_causes(inc: Incident, upstream: list, recalled: list) -> list:
    up_ids = [a.id for a, _ in upstream]
    hyps = []

    def add(title, evidence, score):
        hyps.append({"hypothesis": title, "evidence": evidence,
                     "score": score})

    if inc.symptom in ("nulls", "schema", "wrong_values"):
        if "raw_customers" in up_ids:
            col = inc.column or "customer_id"
            add(f"Schema drift upstream: {col} became nullable in raw_customers",
                f"{inc.asset_name} joins customers on {col}; raw_customers "
                f"is {dict((a.id, h) for a, h in upstream)['raw_customers']} "
                "hop(s) upstream, so NULLs there propagate straight through.",
                0.82)
        if "raw_orders" in up_ids:
            add("Partial/failed load in raw_orders ingestion",
                "raw_orders feeds this table; a truncated switch file "
                "leaves key columns empty for the affected window.", 0.61)
    if inc.symptom in ("stale", "drop"):
        add("Upstream batch job delayed or failed",
            "Freshness/row-count symptoms usually start at the earliest "
            "upstream landing job, not the curated table.", 0.78)
        add("Source system outage window",
            "No rows landed during the reported window; check the source "
            "feed before touching transforms.", 0.55)
    if inc.symptom == "duplicates":
        add("Retry without deduplication in staging",
            "A re-run load appended rows instead of merging on the "
            "natural key.", 0.8)
    if not hyps:
        add("Upstream change not yet identified",
            "Symptom did not match a known pattern; start from the "
            "nearest upstream asset and diff row counts/schema.", 0.4)

    # Memory boosts a previously-confirmed cause — the point of the loop.
    for rec in recalled:
        known = rec.get("root_cause")
        if known and any(h["hypothesis"] == known for h in hyps):
            for h in hyps:
                if h["hypothesis"] == known:
                    h["score"] = min(0.97, h["score"] + 0.12)
                    h["evidence"] += (f" Seen before on "
                                      f"{rec.get('created_at', 'an earlier run')[:10]} "
                                      f"(postmortem {rec.get('id', '?')}).")
    return sorted(hyps, key=lambda h: -h["score"])


# -------------------------------------------------------------- orchestrator

@dataclass
class Result:
    incident: dict
    phases: list = field(default_factory=list)
    recalled: list = field(default_factory=list)
    upstream: list = field(default_factory=list)
    blast: list = field(default_factory=list)
    blast_total: float = 0.0
    hypotheses: list = field(default_factory=list)
    actions: list = field(default_factory=list)
    approved: bool = False
    committed: list = field(default_factory=list)
    postmortem_id: Optional[str] = None

    def to_dict(self):
        return asdict(self)


def investigate(text: str, memory: Memory,
                approve: Callable[[list], bool],
                catalog: Optional[Catalog] = None,
                max_hops: int = 3,
                on_phase: Optional[Callable[[int, dict], None]] = None,
                before_gate: Optional[Callable[["Result"], None]] = None
                ) -> Result:
    """Run the 9-phase pipeline. `approve(actions) -> bool` is the human gate.

    `before_gate(result)`, if given, is called with the partial result
    (phases 1-6 complete) immediately before the gate, so a UI can show
    the investigation while `approve` blocks waiting for a human.
    """
    catalog = catalog or Catalog()
    inc = parse_incident(text, catalog)
    res = Result(incident=asdict(inc))

    def phase(name, detail):
        entry = {"phase": name, "detail": detail}
        res.phases.append(entry)
        if on_phase:
            on_phase(len(res.phases), entry)

    phase("Intake", f"symptom={inc.symptom}"
          + (f", column={inc.column}" if inc.column else "")
          + (f", since {inc.since}" if inc.since else "")
          + (f", regions={', '.join(inc.regions)}" if inc.regions else ""))
    phase("Resolve", f"matched asset: {inc.asset_name}"
          + ("" if inc.resolved else " (no exact match — defaulted, verify!)"))

    res.recalled = memory.recall(inc)
    if res.recalled:
        top = res.recalled[0]
        phase("Recall", f"{len(res.recalled)} similar past incident(s); "
              f"closest: {top['id']} ({', '.join(top['_match_reasons'])}) — "
              f"root cause then: {top.get('root_cause')}")
    else:
        phase("Recall", "no similar past incident in memory — first time "
                        "seeing this one")

    upstream = catalog.walk(inc.asset_id, "upstream", max_hops)
    res.upstream = [{"asset_id": a.id, "name": a.name, "type": a.type,
                     "owner": a.owner, "hops": h} for a, h in upstream]
    res.blast, res.blast_total = blast_radius(catalog, inc.asset_id, max_hops)
    owners = sorted({e["owner"] for e in res.blast})
    phase("Impact", f"blast radius {res.blast_total} across "
          f"{len(res.blast)} downstream consumer(s); owners to notify: "
          f"{', '.join(owners) or 'none'}")

    res.hypotheses = root_causes(inc, upstream, res.recalled)
    phase("Root cause", f"top hypothesis ({res.hypotheses[0]['score']:.0%}): "
          f"{res.hypotheses[0]['hypothesis']}")

    res.actions = [
        f"Tag {inc.asset_name} as naija-degraded in the catalog",
        *[f"Notify {o} (owner of affected consumers)" for o in owners],
        "Post incident banner on affected dashboards/reports",
        f"Open fix task for {catalog.assets[inc.asset_id].owner}: "
        f"{res.hypotheses[0]['hypothesis']}",
    ]
    phase("Propose", f"{len(res.actions)} action(s) proposed (dry-run)")

    if before_gate:
        before_gate(res)
    res.approved = bool(approve(res.actions))
    phase("Human gate", "approved by human" if res.approved
          else "REJECTED by human — nothing committed")

    if res.approved:
        # Recorded locally in this slice; a live catalog adapter would
        # apply the tag/banner and send the notifications.
        res.committed = [f"recorded: {a}" for a in res.actions]
        phase("Commit", f"{len(res.committed)} action(s) recorded")
    else:
        phase("Commit", "skipped")

    if res.approved:
        record = {
            "id": f"pm-{uuid.uuid4().hex[:8]}",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "incident_text": text,
            "asset_id": inc.asset_id, "asset_name": inc.asset_name,
            "symptom": inc.symptom, "column": inc.column,
            "since": inc.since, "regions": inc.regions,
            "blast_total": res.blast_total,
            "affected": [e["name"] for e in res.blast],
            "root_cause": res.hypotheses[0]["hypothesis"],
            "actions": res.actions, "approved": res.approved,
        }
        memory.save_postmortem(record)
        res.postmortem_id = record["id"]
        phase("Learn", f"postmortem {record['id']} saved to memory — the "
                       "next similar incident starts from here")
    else:
        # The gate gates learning too: a rejected investigation commits
        # nothing and writes no postmortem.
        phase("Learn", "skipped — rejected at the human gate, "
                       "no postmortem saved")
    return res
