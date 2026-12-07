"""Measure the drafting step on labelled_sample.jsonl and write eval.md.

Every number in the report is computed here. Nothing is typed in.

  python -m brasswork.evaluate --input data --output output [--runs 3] [--offline]

Reports, for the offline drafter and (if LLM_* are set) the model:
  - tag agreement with the staff member (per tag and overall)
  - needs-review agreement
  - which cases go wrong
  - how much results change between runs
  - how long a draft takes
"""
import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime

from . import llm, offline, pipeline


def load_sample(path):
    items = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                items.append(json.loads(line))
    return items


def as_app(item):
    return {"application_id": str(item.get("sample_id", "")), "experience": item.get("experience", ""),
            "project_idea": item.get("project_idea", ""), "requested_areas": []}


def run_once(drafter, sample, areas, progress=False):
    """Returns list of (draft, seconds_total, seconds_spent_waiting) in sample order."""
    out = []
    for n, item in enumerate(sample, start=1):
        if progress and n % 10 == 0:
            print(f"  drafted {n}/{len(sample)} ...", file=sys.stderr)
        w0, t0 = llm.waited_seconds(), time.perf_counter()
        draft = drafter(as_app(item), [], areas)
        total = time.perf_counter() - t0
        waited = min(total, llm.waited_seconds() - w0)
        out.append((draft, total, waited))
    return out


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
    return p, r, f


def pct(x):
    return "n/a" if x is None else f"{100 * x:.0f}%"


def score(sample, results):
    """Metrics for ONE run."""
    tags = {t: [0, 0, 0] for t in offline.ALLOWED_TAGS}  # tp, fp, fn
    exact = 0
    rev = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    wrong = []
    for item, (draft, *_) in zip(sample, results):
        exp, got = set(item["expected_tags"]), set(draft["tags"])
        for t in offline.ALLOWED_TAGS:
            tags[t][0] += t in exp and t in got
            tags[t][1] += t not in exp and t in got
            tags[t][2] += t in exp and t not in got
        exact += exp == got
        e, g = bool(item["expected_needs_review"]), bool(draft["needs_review"])
        rev["tp" if e and g else "fp" if g and not e else "fn" if e and not g else "tn"] += 1
        if exp != got or e != g:
            wrong.append({"id": item.get("sample_id"), "expected_tags": sorted(exp), "got_tags": sorted(got),
                          "expected_review": e, "got_review": g, "drafted_by": draft["drafted_by"],
                          "text": (item.get("experience", "") + " | " + item.get("project_idea", ""))[:140]})
    tp = sum(v[0] for v in tags.values()); fp = sum(v[1] for v in tags.values()); fn = sum(v[2] for v in tags.values())
    return {"tags": tags, "micro": prf(tp, fp, fn), "exact": exact, "n": len(sample), "review": rev, "wrong": wrong}


def variability(sample, runs):
    """How much results change between runs of the same drafter."""
    n = len(sample)
    same_tags = same_review = 0
    for i in range(n):
        tag_sets = {tuple(sorted(r[i][0]["tags"])) for r in runs}
        reviews = {bool(r[i][0]["needs_review"]) for r in runs}
        same_tags += len(tag_sets) == 1
        same_review += len(reviews) == 1
    unstable = [sample[i].get("sample_id") for i in range(n)
                if len({tuple(sorted(r[i][0]["tags"])) for r in runs}) > 1
                or len({bool(r[i][0]["needs_review"]) for r in runs}) > 1]
    return {"runs": len(runs), "same_tags": same_tags, "same_review": same_review, "n": n, "unstable": unstable}


def latency(runs):
    net = sorted(x[1] - x[2] for r in runs for x in r)       # model time, without waiting for rate limits
    total = [x[1] for r in runs for x in r]
    waited = sum(x[2] for r in runs for x in r)
    if not net:
        return None
    p95 = net[min(len(net) - 1, int(round(0.95 * (len(net) - 1))))]
    return {"n": len(net), "mean": statistics.mean(net), "median": statistics.median(net), "p95": p95,
            "max": net[-1], "mean_total": statistics.mean(total), "waited": waited}


def section(title, drafter_desc, sample, runs):
    first = score(sample, runs[0])
    all_scores = [score(sample, r) for r in runs]
    var, lat = variability(sample, runs), latency(runs)
    kinds = {}
    for r in runs:
        for x in r:
            kinds[x[0]["drafted_by"]] = kinds.get(x[0]["drafted_by"], 0) + 1
    L = [f"## {title}", "", drafter_desc, ""]
    L.append(f"Drafts produced by: " + ", ".join(f"{k}: {v}" for k, v in sorted(kinds.items())) +
             f" (across {len(runs)} run(s) of {len(sample)} samples).")
    L.append("")
    L.append("### Agreement with the staff member (first run)")
    p, r, f = first["micro"]
    L.append(f"- Tag sets matching exactly: **{first['exact']}/{first['n']}** ({pct(first['exact'] / first['n'])})")
    L.append(f"- Tags overall (micro): precision {pct(p)}, recall {pct(r)}, F1 {pct(f)}")
    rv = first["review"]
    acc = (rv["tp"] + rv["tn"]) / first["n"]
    rp, rr, rf = prf(rv["tp"], rv["fp"], rv["fn"])
    L.append(f"- `needs_review` agreement: **{rv['tp'] + rv['tn']}/{first['n']}** ({pct(acc)}); "
             f"on the 'needs a person' class: precision {pct(rp)}, recall {pct(rr)}")
    L.append(f"- Confusion (staff vs draft): flagged by both {rv['tp']}, only draft {rv['fp']}, only staff {rv['fn']}, neither {rv['tn']}")
    L.append("")
    L.append("| Tag | TP | FP | FN | Precision | Recall |")
    L.append("|---|---|---|---|---|---|")
    for t, (tp, fp, fn) in first["tags"].items():
        pr, rc, _ = prf(tp, fp, fn)
        L.append(f"| {t} | {tp} | {fp} | {fn} | {pct(pr)} | {pct(rc)} |")
    L.append("")
    L.append("### Cases that go wrong (first run)")
    if not first["wrong"]:
        L.append("None.")
    for w in first["wrong"]:
        L.append(f"- **{w['id']}** ({w['drafted_by']}): expected tags {w['expected_tags']}, review {w['expected_review']}; "
                 f"got {w['got_tags']}, review {w['got_review']}. Text: _{w['text']}_")
    L.append("")
    L.append(f"### Change between runs ({var['runs']} runs)")
    if var["runs"] < 2:
        L.append("Only one run, so no variation could be measured.")
    else:
        L.append(f"- Same tags in every run: {var['same_tags']}/{var['n']} samples")
        L.append(f"- Same `needs_review` in every run: {var['same_review']}/{var['n']} samples")
        L.append(f"- Unstable samples: {', '.join(map(str, var['unstable'])) or 'none'}")
        exacts = [s["exact"] for s in all_scores]
        L.append(f"- Exact tag matches per run: {exacts} (min {min(exacts)}, max {max(exacts)})")
    L.append("")
    L.append("### Time per draft")
    L.append(f"- {lat['n']} drafts, time without rate-limit waiting: mean {lat['mean'] * 1000:.1f} ms, "
             f"median {lat['median'] * 1000:.1f} ms, 95th percentile {lat['p95'] * 1000:.1f} ms, slowest {lat['max'] * 1000:.1f} ms")
    L.append(f"- Including waiting for rate limits: mean {lat['mean_total'] * 1000:.1f} ms per draft; "
             f"{lat['waited']:.1f} s of waiting in total")
    L.append("")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="brasswork.evaluate")
    ap.add_argument("--input", default="data", help="folder with labelled_sample.jsonl and areas.json")
    ap.add_argument("--output", default="output", help="folder to write eval.md into")
    ap.add_argument("--runs", type=int, default=3, help="repeat each drafter this many times")
    ap.add_argument("--offline", action="store_true", help="skip the model; evaluate only the offline drafter")
    args = ap.parse_args(argv)

    try:
        areas, _, _ = pipeline.load_areas(os.path.join(args.input, "areas.json"))
        sample = load_sample(os.path.join(args.input, "labelled_sample.jsonl"))
    except (pipeline.InputError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    runs_n = max(1, args.runs)

    parts = [f"# Evaluation of the drafting step", "",
             f"Generated by `python -m brasswork.evaluate` on {datetime.now():%Y-%m-%d %H:%M}. "
             f"Sample: {len(sample)} labelled applications from `labelled_sample.jsonl`. "
             "Every number below was computed by the script.", "",
             "Caution: the offline keyword rules were tuned while looking at this same sample, so the offline "
             "scores here are optimistic. Judge them on new data, not on these 30.", ""]

    off_runs = [run_once(lambda a, r, ar: offline.draft_for(a, r, ar), sample, areas) for _ in range(runs_n)]
    parts.append(section("Offline drafter (no model)", "Keyword rules in `brasswork/offline.py`. Deterministic.", sample, off_runs))

    if not args.offline:
        llm.load_dotenv()
        try:
            settings = llm.Settings.from_env()
        except ValueError as exc:
            parts.append(f"## Model\n\nSkipped: {exc}.\n")
        else:
            print(f"running model {settings.model} x{runs_n} on {len(sample)} samples ...", file=sys.stderr)
            m_runs = [run_once(lambda a, r, ar: llm.draft_with_model(settings, a, ar, r), sample, areas, progress=True)
                      for _ in range(runs_n)]
            parts.append(section(f"Model: {settings.model}", f"Endpoint `{settings.base_url}`, temperature 0.", sample, m_runs))

    os.makedirs(args.output, exist_ok=True)
    path = os.path.join(args.output, "eval.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(parts) + "\n")
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
