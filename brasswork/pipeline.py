"""Glue: load -> dedupe -> rule checks -> draft -> write."""
import json
import os
import sys
from datetime import date

from . import dedupe, llm, loader, offline, rules, writers


class InputError(Exception):
    pass


def load_areas(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        areas = {a["area_id"]: a for a in data["areas"]}
        as_of = rules.parse_date(data.get("as_of")) or date(2026, 12, 1)
        slot_tz = data.get("slot_timezone") or "Asia/Kolkata"
    except FileNotFoundError:
        raise InputError(f"areas.json not found at {path}")
    except (ValueError, KeyError, TypeError) as exc:
        raise InputError(f"areas.json could not be read: {exc!r}")
    return areas, as_of, slot_tz


def run(input_dir, output_dir, use_offline=True, settings=None):
    apps_path = os.path.join(input_dir, "applications.jsonl")
    areas_path = os.path.join(input_dir, "areas.json")
    if not os.path.isfile(apps_path):
        raise InputError(f"applications.jsonl not found in {input_dir}")
    areas, as_of, slot_tz = load_areas(areas_path)

    records, rejected = loader.load_applications(apps_path, slot_tz)
    current, superseded = dedupe.dedupe(records)

    rule_rows, drafts = [], []
    for n, app in enumerate(current, start=1):
        if settings is not None and not use_offline and n % 10 == 0:
            print(f"  drafted {n}/{len(current)} ...", file=sys.stderr)
        try:
            rows = rules.check_application(app, areas, as_of, slot_tz)
            if use_offline or settings is None:
                draft = offline.draft_for(app, rows, areas)
            else:
                draft = llm.draft_with_model(settings, app, areas, rows)
        except Exception as exc:  # one bad application must never stop the run
            rejected.append({"line_number": app["_line"], "application_id": app["application_id"],
                             "reason": f"internal error while processing: {exc!r}"})
            continue
        rule_rows.extend(rows)
        drafts.append(draft)

    rejected.sort(key=lambda r: r["line_number"])
    writers.write_all(output_dir, rejected, superseded, rule_rows, drafts)
    return {"accepted": len(records), "rejected": len(rejected), "superseded": len(superseded),
            "current": len(drafts), "rule_rows": len(rule_rows),
            "drafted_by": [d["drafted_by"] for d in drafts]}


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(prog="brasswork", description="Triage makerspace applications. The model drafts; a person decides.")
    p.add_argument("--input", required=True, help="folder with applications.jsonl and areas.json")
    p.add_argument("--output", required=True, help="folder to write results into")
    p.add_argument("--offline", action="store_true", help="no network calls, no API key needed")
    args = p.parse_args(argv)

    settings = None
    if not args.offline:
        llm.load_dotenv()
        try:
            settings = llm.Settings.from_env()
        except ValueError as exc:
            print(f"error: {exc}. Set them in .env (see .env.example) or use --offline.", file=sys.stderr)
            return 2
    try:
        s = run(args.input, args.output, use_offline=args.offline, settings=settings)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"read {s['accepted'] + s['rejected']} lines: "
          f"{s['accepted']} accepted, {s['rejected']} rejected, {s['superseded']} superseded, "
          f"{s['current']} current applications drafted, {s['rule_rows']} rule rows.")
    kinds = {}
    for d in s.get("drafted_by", []):
        kinds[d] = kinds.get(d, 0) + 1
    if kinds:
        print("drafts by: " + ", ".join(f"{k}={v}" for k, v in sorted(kinds.items())))
    print(f"files written to {args.output}")
    return 0
