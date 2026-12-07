"""Review app for staff. Runs on your own computer.

  python -m brasswork.app --input data --output output

Open http://127.0.0.1:8000 . The page shows the application, the rule results
(computed by code) and the draft (labelled as a draft). The staff member
records their own decision, which is stored separately from the draft.
Everything that came from an applicant is HTML-escaped before it is shown.
"""
import argparse
import csv
import html
import json
import os
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

from . import dedupe, loader, pipeline
from .store import DECISIONS, DecisionError, Store

TOKEN = secrets.token_hex(16)   # simple guard against forms posted from other sites
e = lambda v: html.escape("" if v is None else str(v), quote=True)

CSS = """
body{font-family:-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f4f5f7;color:#1c2330}
header{background:#0b3c49;color:#fff;padding:12px 24px}header a{color:#fff;text-decoration:none;font-weight:600}
main{max-width:1100px;margin:20px auto;padding:0 16px}
.card{background:#fff;border:1px solid #d8dde3;border-radius:8px;padding:16px;margin-bottom:16px}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #e5e8ec;vertical-align:top;font-size:14px}
th{background:#eef1f4}.badge{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;font-weight:600}
.pass{background:#d6f0dc;color:#146c2e}.fail{background:#f8d7da;color:#a01c2b}.unclear{background:#fff0c2;color:#7a5a00}
.review{background:#f8d7da;color:#a01c2b}.ok{background:#e3e8ee;color:#3d4a5c}
.draft{border:2px dashed #c9780a;background:#fff9ee}.draft h2{color:#9a5b00;margin-top:0}
.decided{background:#d6e8f8;color:#0b4a82}pre{white-space:pre-wrap;word-wrap:break-word;background:#f4f5f7;padding:8px;border-radius:6px;margin:4px 0}
form.filters{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}input,select,textarea,button{font:inherit;padding:6px 8px}
button{background:#0b3c49;color:#fff;border:0;border-radius:6px;cursor:pointer}.muted{color:#5b6674;font-size:13px}.err{color:#a01c2b;font-weight:600}
"""


def page(title, body):
    return (f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{e(title)}</title><style>{CSS}</style><header><a href='/'>Brasswork review</a> "
            f"<span class=muted style='color:#bcd'>&nbsp;The model drafts. A person decides.</span></header><main>{body}</main></html>")


def badge(result):
    return f"<span class='badge {e(result)}'>{e(result)}</span>"


class Data:
    """Reads the pipeline outputs and the applications fresh for each request."""

    def __init__(self, input_dir, output_dir):
        self.input_dir, self.output_dir = input_dir, output_dir

    def load(self):
        _, as_of, slot_tz = pipeline.load_areas(os.path.join(self.input_dir, "areas.json"))
        records, _ = loader.load_applications(os.path.join(self.input_dir, "applications.jsonl"), slot_tz)
        current, _ = dedupe.dedupe(records)
        apps = {a["application_id"]: a for a in current}
        drafts = {}
        path = os.path.join(self.output_dir, "drafts.jsonl")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        d = json.loads(line)
                        drafts[d["application_id"]] = d
        rules = {}
        path = os.path.join(self.output_dir, "rule_checks.csv")
        if os.path.isfile(path):
            with open(path, encoding="utf-8", newline="") as fh:
                for r in csv.DictReader(fh):
                    rules.setdefault(r["application_id"], []).append(r)
        return apps, drafts, rules


def rules_summary(rows):
    bad = sum(1 for r in rows if r["result"] == "fail" and r["check"] != "induction")
    unc = sum(1 for r in rows if r["result"] == "unclear")
    return bad, unc


# ------------------------------------------------------------------ pages
def list_page(apps, drafts, rules, decisions, q):
    def g(k): return (q.get(k, [""])[0] or "").strip()
    status, review, area, rule_f, text = g("status"), g("review"), g("area"), g("rules"), g("q").lower()
    all_areas = sorted({a for app in apps.values() for a in app.get("requested_areas", []) if isinstance(a, str)})
    rows = []
    for aid, app in apps.items():
        d, rr, dec = drafts.get(aid, {}), rules.get(aid, []), decisions.get(aid)
        bad, unc = rules_summary(rr)
        name = (app.get("applicant") or {}).get("name", "")
        if text and text not in (aid + " " + str(name)).lower():
            continue
        if status == "undecided" and dec: continue
        if status in DECISIONS and not (dec and dec["decision"] == status): continue
        if review == "yes" and not d.get("needs_review"): continue
        if review == "no" and d.get("needs_review"): continue
        if area and area not in app.get("requested_areas", []): continue
        if rule_f == "problems" and not (bad or unc): continue
        if rule_f == "clean" and (bad or unc): continue
        rows.append((aid, app, d, bad, unc, dec))
    rows.sort(key=lambda r: (r[5] is not None, not r[2].get("needs_review"), r[0]))

    def opt(v, label, cur): return f"<option value='{e(v)}'{' selected' if v == cur else ''}>{e(label)}</option>"
    f = ("<form class=filters method=get>"
         f"<input name=q placeholder='Search id or name' value='{e(g('q'))}'>"
         "<select name=status>" + opt("", "Any decision", status) + opt("undecided", "Undecided", status)
         + "".join(opt(k, v, status) for k, v in DECISIONS.items()) + "</select>"
         "<select name=review>" + opt("", "Any flag", review) + opt("yes", "Needs a person's read", review) + opt("no", "Not flagged", review) + "</select>"
         "<select name=area>" + opt("", "Any area", area) + "".join(opt(a, a, area) for a in all_areas) + "</select>"
         "<select name=rules>" + opt("", "Any rule result", rule_f) + opt("problems", "Has failed/unclear rules", rule_f) + opt("clean", "No rule problems", rule_f) + "</select>"
         "<button>Filter</button> <a href='/'>reset</a></form>")
    body = [f"<div class=card><h1 style='margin-top:0'>Applications</h1>{f}",
            f"<p class=muted>{len(rows)} of {len(apps)} current applications. Flagged and undecided first. "
            f"<a href='/export/decisions.csv'>Export decisions.csv</a> · <a href='/export/decisions.csv?all=1'>with history</a></p>",
            "<table><tr><th>Application</th><th>Name</th><th>Areas</th><th>Draft tags</th><th>Flag</th><th>Rules</th><th>Decision</th></tr>"]
    for aid, app, d, bad, unc, dec in rows:
        flag = "<span class='badge review'>read closely</span>" if d.get("needs_review") else ("<span class='badge ok'>no flag</span>" if d else "<span class='badge unclear'>no draft</span>")
        rl = (f"<span class='badge fail'>{bad} fail</span> " if bad else "") + (f"<span class='badge unclear'>{unc} unclear</span>" if unc else "") or "<span class='badge pass'>ok</span>"
        dc = f"<span class='badge decided'>{e(DECISIONS[dec['decision']])}</span>" if dec else "<span class=muted>undecided</span>"
        body.append(f"<tr><td><a href='/app/{quote(aid)}'>{e(aid)}</a></td><td>{e((app.get('applicant') or {}).get('name'))}</td>"
                    f"<td>{e(', '.join(str(a) for a in app.get('requested_areas', [])))}</td>"
                    f"<td>{e(', '.join(d.get('tags', [])))}</td><td>{flag}</td><td>{rl}</td><td>{dc}</td></tr>")
    body.append("</table></div>")
    return page("Applications", "".join(body))


def detail_page(aid, app, draft, rules, history, token, error=""):
    a = app.get("applicant") or {}
    av = app.get("availability") or {}
    wins = "; ".join(f"{w.get('day')} {w.get('from')}-{w.get('to')}" for w in av.get("windows", []) if isinstance(w, dict))
    inds = "; ".join(f"{i.get('induction')} ({i.get('completed_on')})" for i in app.get("inductions", []) if isinstance(i, dict)) or "none"
    g = app.get("guardian")
    guardian = f"{g.get('name')} ({g.get('relationship', '')})" if isinstance(g, dict) else "none"
    b = [f"<p><a href='/'>&larr; All applications</a></p><h1>{e(aid)}</h1>",
         "<div class=card><h2 style='margin-top:0'>The application <span class=muted>(as submitted)</span></h2><table>"]
    for k, v in [("Name", a.get("name")), ("Email", a.get("email")), ("Phone", a.get("phone")),
                 ("Date of birth", a.get("date_of_birth")), ("Stated age", a.get("stated_age")),
                 ("Guardian", guardian), ("Channel", app.get("channel")), ("Submitted", app.get("submitted_at")),
                 ("Requested areas", ", ".join(str(x) for x in app.get("requested_areas", []))),
                 ("Availability", f"{wins or 'none given'} (time zone: {av.get('timezone') or 'missing'})"),
                 ("Availability notes", av.get("notes")), ("Inductions on record", inds)]:
        if v not in (None, ""):
            b.append(f"<tr><th style='width:180px'>{e(k)}</th><td>{e(v)}</td></tr>")
    b.append("</table>")
    for k in ("experience", "project_idea"):
        b.append(f"<p><b>{e(k.replace('_', ' ').capitalize())}</b></p><pre>{e(app.get(k)) or '(empty)'}</pre>")
    b.append("</div>")

    b.append("<div class=card><h2 style='margin-top:0'>Rule results <span class=muted>(checked by code, not by a model)</span></h2>")
    if rules:
        b.append("<table><tr><th>Area</th><th>Check</th><th>Result</th><th>Detail</th></tr>")
        for r in rules:
            b.append(f"<tr><td>{e(r['area_id'])}</td><td>{e(r['check'])}</td><td>{badge(r['result'])}</td><td>{e(r['detail'])}</td></tr>")
        b.append("</table><p class=muted>Induction &ldquo;fail&rdquo; only means no valid induction is on record yet.</p>")
    else:
        b.append("<p>No rule results found. Run the pipeline first.</p>")
    b.append("</div>")

    if draft:
        by = draft.get("drafted_by", "")
        b.append("<div class='card draft'><h2>DRAFT &mdash; not a decision</h2>"
                 f"<p class=muted>Written by <b>{e(by)}</b>{' (' + e(draft.get('model')) + ')' if draft.get('model') else ''}. "
                 "It may be wrong. Read the original above.</p>"
                 f"<p><b>Summary:</b> {e(draft.get('summary'))}</p>"
                 f"<p><b>Tags:</b> {e(', '.join(draft.get('tags', []))) or 'none'}</p>")
        if draft.get("needs_review"):
            b.append("<p><span class='badge review'>A person should read this closely</span></p><ul>"
                     + "".join(f"<li>{e(r)}</li>" for r in draft.get("review_reasons", [])) + "</ul>")
        if draft.get("suggested_areas"):
            b.append("<p><b>Suggested areas:</b></p><ul>" + "".join(
                f"<li>{e(s.get('area_id'))}: {e(s.get('reason'))}</li>" for s in draft["suggested_areas"]) + "</ul>")
        if draft.get("evidence"):
            b.append("<p><b>Evidence (exact words from the form):</b></p><ul>" + "".join(
                f"<li>{e(x.get('field'))}: &ldquo;{e(x.get('quote'))}&rdquo;</li>" for x in draft["evidence"]) + "</ul>")
        if draft.get("questions_for_staff"):
            b.append("<p><b>Questions you may want to ask:</b></p><ul>" + "".join(
                f"<li>{e(q)}</li>" for q in draft["questions_for_staff"]) + "</ul>")
        b.append("</div>")
    else:
        b.append("<div class='card draft'><h2>DRAFT</h2><p>No draft for this application.</p></div>")

    cur = history[0] if history else None
    b.append("<div class=card><h2 style='margin-top:0'>Your decision</h2>")
    if error:
        b.append(f"<p class=err>{e(error)}</p>")
    if cur:
        b.append(f"<p>Current decision: <span class='badge decided'>{e(DECISIONS[cur['decision']])}</span> by {e(cur['staff'])} on {e(cur['decided_at'])}</p>")
    b.append(f"<form method=post action='/decide'><input type=hidden name=token value='{TOKEN}'>"
             f"<input type=hidden name=application_id value='{e(aid)}'>"
             "<p><label>Decision<br><select name=decision required>"
             + "".join(f"<option value='{k}'>{e(v)}</option>" for k, v in DECISIONS.items()) + "</select></label></p>"
             "<p><label>Reason or note (required when declining)<br><textarea name=reason rows=3 cols=60 maxlength=2000></textarea></label></p>"
             "<p><label>Your name<br><input name=staff required maxlength=100></label></p>"
             "<button>Save my decision</button></form>")
    if history:
        b.append("<h3>History</h3><table><tr><th>When</th><th>Who</th><th>Decision</th><th>Reason</th></tr>"
                 + "".join(f"<tr><td>{e(h['decided_at'])}</td><td>{e(h['staff'])}</td><td>{e(DECISIONS[h['decision']])}</td><td>{e(h['reason'])}</td></tr>" for h in history)
                 + "</table>")
    b.append("</div>")
    return page(aid, "".join(b))


# ----------------------------------------------------------------- server
def make_handler(data, store):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, body, ctype="text/html; charset=utf-8", extra=None):
            raw = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _local(self):
            host = (self.headers.get("Host") or "").split(":")[0]
            return host in ("127.0.0.1", "localhost", "[::1]")

        def do_GET(self):
            if not self._local():
                return self._send(403, "forbidden")
            url = urlparse(self.path)
            try:
                apps, drafts, rules = data.load()
            except Exception as exc:
                return self._send(500, page("Error", f"<div class=card><p class=err>Could not load data: {e(exc)}</p>"
                                            "<p>Run the pipeline first, then start the app.</p></div>"))
            if url.path == "/":
                return self._send(200, list_page(apps, drafts, rules, store.current(), parse_qs(url.query)))
            if url.path.startswith("/app/"):
                from urllib.parse import unquote
                aid = unquote(url.path[5:])
                if aid not in apps:
                    return self._send(404, page("Not found", "<div class=card>No such application.</div>"))
                return self._send(200, detail_page(aid, apps[aid], drafts.get(aid), rules.get(aid, []), store.history(aid), TOKEN))
            if url.path == "/export/decisions.csv":
                body = store.export_csv(include_history="all" in parse_qs(url.query))
                return self._send(200, body, "text/csv; charset=utf-8",
                                  {"Content-Disposition": "attachment; filename=decisions.csv"})
            return self._send(404, page("Not found", "<div class=card>Not found.</div>"))

        def do_POST(self):
            if not self._local() or urlparse(self.path).path != "/decide":
                return self._send(403, "forbidden")
            length = min(int(self.headers.get("Content-Length") or 0), 20000)
            form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode("utf-8", "replace")).items()}
            if not secrets.compare_digest(form.get("token", ""), TOKEN):
                return self._send(403, "bad form token; reload the page")
            apps, drafts, rules = data.load()
            aid = form.get("application_id", "")
            if aid not in apps:
                return self._send(404, page("Not found", "<div class=card>No such application.</div>"))
            try:
                store.record(aid, form.get("decision", ""), form.get("reason", ""), form.get("staff", ""))
            except DecisionError as exc:
                return self._send(400, detail_page(aid, apps[aid], drafts.get(aid), rules.get(aid, []), store.history(aid), TOKEN, str(exc)))
            self.send_response(303)
            self.send_header("Location", f"/app/{quote(aid)}")
            self.end_headers()

        def log_message(self, fmt, *args):
            pass
    return Handler


def main(argv=None):
    ap = argparse.ArgumentParser(prog="brasswork.app", description="Review app: the model drafts, a person decides.")
    ap.add_argument("--input", default="data")
    ap.add_argument("--output", default="output")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args(argv)
    if not os.path.isfile(os.path.join(args.output, "drafts.jsonl")):
        print(f"No drafts found in {args.output}. Running the offline pipeline first ...", file=sys.stderr)
        try:
            pipeline.run(args.input, args.output, use_offline=True)
        except pipeline.InputError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    os.makedirs(args.output, exist_ok=True)
    store = Store(os.path.join(args.output, "decisions.sqlite3"))
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(Data(args.input, args.output), store))
    print(f"Review app running at http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
