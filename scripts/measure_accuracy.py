"""Measure how well records are matched, and store the figures the website shows.

Run:  python scripts/measure_accuracy.py      (about a minute)

Three tests, each on data sets the model never saw:
  month  a normal month of Excel data, uploaded the way a user does it
  hard1  records with many mistakes at once: names, places, tax numbers, phones
  hard2  branches, sister companies, renamed firms, agents who order for others, two firms with one name
Each is run with the rules alone and with the trained model added.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
NAMES = {"month": "A normal month of Excel data", "hard1": "Hard test: many mistakes in every record", "hard2": "Hard test: branches, sister companies, agents, renamed firms"}


def month(seed: int, learns: bool) -> tuple[float, float]:
    folder = tempfile.mkdtemp()
    os.environ.update(KG_DB_PATH=folder + "/t.db", SUTRA_BACKGROUND_JOBS="false")
    from backend import database as db, workbook
    from backend.entity_resolution import Resolver
    from backend.pipeline import bootstrap, get_state
    from make_sample_workbook import generate, workbook as save
    Resolver.learns = learns
    sheets, truth = generate(seed)
    path = Path(folder) / "month.xlsx"
    save(sheets, path, "Sales Register")
    db.migrate()
    conn = db.connect()
    bootstrap(conn)
    workbook.load(conn, "month.xlsx", path.read_bytes(), 50_000, "replace", None, None)
    st = get_state(conn)
    key = lambda title: 6 if title == "Public Information" else 0  # noqa: E731
    owner = {(t, str(row[key(t)])): who for t, whos in truth.items() for row, who in zip(sheets[t][1:], whos)}
    sheet_of = {x["id"]: x["filename"].split(" · ")[1] for x in conn.execute("SELECT id, filename FROM import_batches").fetchall()}
    label = {}
    for x in conn.execute("SELECT record_id, batch_id, raw_values FROM raw_records").fetchall():
        t = sheet_of[x["batch_id"]]
        label[x["record_id"]] = owner[(t, str(json.loads(x["raw_values"])[sheets[t][0][key(t)]]))]
    got, real = defaultdict(list), defaultdict(list)
    for rid, account in st.account_of.items():
        got[account].append(rid)
        real[label[rid]].append(rid)
    pairs = lambda groups: {tuple(sorted(p)) for g in groups.values() for p in combinations(g, 2)}  # noqa: E731
    a, t = pairs(got), pairs(real)
    return len(a & t) / len(t), len(a - t) / max(1, len(a))


def hard(test: str, seed: int, learns: bool) -> tuple[float, float]:
    from backend import benchmark, benchmark_second, entity_resolution as E
    E.Resolver.learns = learns
    recs, labels, _ = (benchmark if test == "hard1" else benchmark_second).generate(seed, 1500)
    m = E.evaluate(E.resolve(recs)["clusters"], labels)
    return m["pairwise_recall"], 1 - m["pairwise_precision"]


def one(job: tuple[str, int, bool]) -> tuple[str, bool, float, float]:
    test, seed, learns = job
    return test, learns, *(month(seed, learns) if test == "month" else hard(test, seed, learns))


def main() -> None:
    from backend.match_model import PATH
    seeds = {"month": range(12, 20), "hard1": range(2000, 2008), "hard2": range(2000, 2008)}
    jobs = [(t, s, m) for t, ss in seeds.items() for s in ss for m in (False, True)]
    with ProcessPoolExecutor(min(6, os.cpu_count() or 2)) as ex:
        res = list(ex.map(one, jobs))
    tests = []
    for t, ss in seeds.items():
        mean = lambda learns, i: round(sum(r[i] for r in res if r[:2] == (t, learns)) / len(ss), 4)  # noqa: E731, B023
        tests.append({"name": NAMES[t], "sets": len(ss), "rules": {"found": mean(False, 2), "wrong": mean(False, 3)}, "both": {"found": mean(True, 2), "wrong": mean(True, 3)}})
        print(NAMES[t], tests[-1]["rules"], tests[-1]["both"])
    PATH.write_text(json.dumps({**json.loads(PATH.read_text(encoding="utf-8")), "tested": tests}, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
