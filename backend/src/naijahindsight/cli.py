"""NaijaHindsight CLI — stdlib only, no API keys, no network."""
from __future__ import annotations

import argparse
import json
import os
import sys

from .engine import Memory, investigate

DEFAULT_MEMORY = os.environ.get(
    "NAIJAHINDSIGHT_MEMORY", ".naijahindsight/memory.json")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="naijahindsight",
        description="NaijaHindsight — on-call agent for Nigerian data "
                    "platforms. Walks lineage, ranks blast radius and "
                    "root cause, and remembers every incident.")
    p.add_argument("incident", nargs="*",
                   help='incident description, e.g. "Orders table show '
                        'NULL values in customer_id since 3:00 AM"')
    p.add_argument("--auto-approve", action="store_true",
                   help="skip the human approval prompt (demo/CI)")
    p.add_argument("--json", action="store_true", dest="as_json",
                   help="print the full result as JSON")
    p.add_argument("--memory", default=DEFAULT_MEMORY,
                   help=f"postmortem memory file (default {DEFAULT_MEMORY})")
    p.add_argument("--max-hops", type=int, default=3,
                   help="lineage traversal depth (default 3)")
    return p


def _prompt_approve(actions) -> bool:
    print("\nProposed actions:")
    for a in actions:
        print(f"  - {a}")
    try:
        answer = input("\nApprove these actions? [y/N] ").strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes")


def _print_human(res) -> None:
    # Phases were already streamed live via on_phase.

    if res.recalled:
        top = res.recalled[0]
        print(f"\n🧠 Memory hit: this looks like postmortem {top['id']} "
              f"({', '.join(top['_match_reasons'])}).")
        print(f"   Last time the root cause was: {top.get('root_cause')}")
        print("   Starting from there instead of from zero.")

    print(f"\n💥 Blast radius: {res.blast_total} "
          f"({len(res.blast)} downstream consumers)")
    for e in res.blast:
        print(f"   {e['score']:>6}  {e['name']:<28} {e['type']:<9} "
              f"owner={e['owner']} crit={e['criticality']} hops={e['hops']}")

    print("\n🔍 Root-cause hypotheses:")
    for h in res.hypotheses:
        print(f"   {h['score']:.0%}  {h['hypothesis']}")
        print(f"        {h['evidence']}")

    print(f"\n{'✅ Approved' if res.approved else '⛔ Not approved'} — "
          f"{len(res.committed)} action(s) recorded.")
    if res.postmortem_id:
        print(f"📝 Postmortem {res.postmortem_id} saved. "
              "Run a similar incident again and watch it recall this one.")
    else:
        print("📝 No postmortem saved — rejected at the human gate.")


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    words = list(args.incident)
    if words and words[0] == "investigate":   # tolerate subcommand style
        words = words[1:]
    if not words:
        build_parser().print_help()
        return 2
    text = " ".join(words)

    approve = (lambda actions: True) if args.auto_approve else _prompt_approve
    # In JSON mode, never block on a prompt unless explicitly interactive.
    if args.as_json and not args.auto_approve and not sys.stdin.isatty():
        approve = lambda actions: False

    on_phase = None
    if not args.as_json:
        print("🇳🇬 NaijaHindsight — investigating")
        print(f"   \"{text}\"\n")
        on_phase = lambda i, ph: print(
            f"  [{i}/9] {ph['phase']:<11} {ph['detail']}")
    res = investigate(text, Memory(args.memory), approve,
                      max_hops=args.max_hops, on_phase=on_phase)
    if args.as_json:
        print(json.dumps(res.to_dict(), indent=2))
    else:
        _print_human(res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
