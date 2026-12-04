"""Step 5: write the output files."""
import csv
import json
import os


def write_csv(path, fieldnames, rows):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def write_jsonl(path, objects):
    with open(path, "w", encoding="utf-8") as fh:
        for obj in objects:
            fh.write(json.dumps(obj, ensure_ascii=False) + "\n")


def write_all(out_dir, rejected, superseded, rule_rows, drafts):
    os.makedirs(out_dir, exist_ok=True)
    write_csv(os.path.join(out_dir, "rejected.csv"),
              ["line_number", "application_id", "reason"], rejected)
    write_csv(os.path.join(out_dir, "superseded.csv"),
              ["application_id", "replaced_by"], superseded)
    write_csv(os.path.join(out_dir, "rule_checks.csv"),
              ["application_id", "area_id", "check", "result", "detail"], rule_rows)
    write_jsonl(os.path.join(out_dir, "drafts.jsonl"), drafts)
