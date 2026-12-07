import json
import os
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

from brasswork import app as review_app, evaluate, pipeline
from brasswork.store import DecisionError, Store
from tests.test_core import AREA, app
from tests.test_llm import FakeModel
from brasswork import llm
from http.server import HTTPServer


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.s = Store(os.path.join(tempfile.mkdtemp(), "d.sqlite3"))

    def test_append_only_history_and_current(self):
        self.s.record("A", "more_info", "", "Sam")
        self.s.record("A", "book_induction", "", "Sam")
        self.assertEqual(self.s.current()["A"]["decision"], "book_induction")
        self.assertEqual([h["decision"] for h in self.s.history("A")], ["book_induction", "more_info"])
        with self.assertRaises(sqlite3.DatabaseError):
            with self.s._conn() as c:
                c.execute("UPDATE decisions SET decision='decline'")
        with self.assertRaises(sqlite3.DatabaseError):
            with self.s._conn() as c:
                c.execute("DELETE FROM decisions")

    def test_validation(self):
        with self.assertRaises(DecisionError): self.s.record("A", "decline", "  ", "Sam")
        with self.assertRaises(DecisionError): self.s.record("A", "approve", "", "Sam")
        with self.assertRaises(DecisionError): self.s.record("A", "more_info", "", " ")

    def test_csv_export_current_vs_history_and_formula_guard(self):
        self.s.record("A", "more_info", "=SUM(1)", "Sam")
        self.s.record("A", "decline", "no", "Sam")
        cur = self.s.export_csv().strip().splitlines()
        full = self.s.export_csv(True).strip().splitlines()
        self.assertEqual((len(cur), len(full)), (2, 3))
        self.assertIn("'=SUM(1)", "\n".join(full))


class AppTests(unittest.TestCase):
    def test_pages_escape_applicant_text_and_save_decisions(self):
        src, out = tempfile.mkdtemp(), tempfile.mkdtemp()
        with open(os.path.join(src, "areas.json"), "w") as fh:
            json.dump({"as_of": "2026-12-01", "slot_timezone": "Asia/Kolkata", "areas": [AREA]}, fh)
        evil = app(application_id="APP-X", experience="<script>alert(1)</script> I print.", project_idea="<img src=x onerror=alert(1)>")
        with open(os.path.join(src, "applications.jsonl"), "w") as fh:
            fh.write(json.dumps(evil) + "\n")
        pipeline.run(src, out)
        server = ThreadingHTTPServer(("127.0.0.1", 0), review_app.make_handler(
            review_app.Data(src, out), Store(os.path.join(out, "d.sqlite3"))))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            B = f"http://127.0.0.1:{server.server_port}"
            page = urllib.request.urlopen(B + "/app/APP-X").read().decode()
            self.assertNotIn("<script>alert", page)
            self.assertNotIn("<img src=x", page)
            self.assertIn("DRAFT", page)
            data = urllib.parse.urlencode({"token": review_app.TOKEN, "application_id": "APP-X",
                                           "decision": "book_induction", "reason": "", "staff": "Sam"}).encode()
            urllib.request.urlopen(urllib.request.Request(B + "/decide", data))
            csv_text = urllib.request.urlopen(B + "/export/decisions.csv").read().decode()
            self.assertIn("APP-X,book_induction", csv_text)
            # the draft file is untouched by deciding
            self.assertEqual(json.loads(open(os.path.join(out, "drafts.jsonl")).readline())["application_id"], "APP-X")
        finally:
            server.shutdown(); server.server_close()


class EvalTests(unittest.TestCase):
    def test_eval_writes_report_with_model_section(self):
        model = HTTPServer(("127.0.0.1", 0), FakeModel)
        threading.Thread(target=model.serve_forever, daemon=True).start()
        FakeModel.reply = json.dumps({"tags": ["woodworking"], "summary": "s", "needs_review": False})
        src, out = tempfile.mkdtemp(), tempfile.mkdtemp()
        with open(os.path.join(src, "areas.json"), "w") as fh:
            json.dump({"areas": [AREA]}, fh)
        with open(os.path.join(src, "labelled_sample.jsonl"), "w") as fh:
            fh.write(json.dumps({"sample_id": "S1", "experience": "I build birdhouses.", "project_idea": "",
                                 "expected_tags": ["woodworking"], "expected_needs_review": False}) + "\n")
        env = {"LLM_BASE_URL": f"http://127.0.0.1:{model.server_port}/v1", "LLM_MODEL": "fake", "LLM_API_KEY": "k"}
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            self.assertEqual(evaluate.main(["--input", src, "--output", out, "--runs", "2"]), 0)
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
            model.shutdown(); model.server_close()
        report = open(os.path.join(out, "eval.md")).read()
        self.assertIn("## Model: fake", report)
        self.assertIn("Tag sets matching exactly: **1/1**", report)


if __name__ == "__main__":
    unittest.main()
