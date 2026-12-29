"""Train the model in backend/match_model.json and report it honestly on sets it has not seen.

    pip install scikit-learn        (only needed here, never on the running site)
    python scripts/train_matcher.py

Two generators make labelled messy records (backend/benchmark.py and backend/benchmark_second.py). Seeds 1000+ train, seeds 2000+ only test.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
STYLES, SEEDS = ("first", "second"), 40


def records(style: str, seed: int):
    from backend import benchmark, benchmark_second
    return (benchmark if style == "first" else benchmark_second).generate(seed, 1500)


def rows(job):
    """The unclear pairs of one set: clues, label, and how many record pairs hang on it."""
    style, seed = job
    from collections import Counter

    from backend import match_model
    from backend.entity_resolution import Resolver
    recs, labels, _ = records(style, seed)
    r = Resolver()
    r.model = True
    r._learned = lambda groups, joined, _rows: (groups, [])  # stop after the strong links
    r.update(recs)
    main = [Counter(labels[x] for x in c).most_common(1)[0][0] for c in r.clusters]
    return style, [(v, main[i] == main[j], (len(r.clusters[i]) * len(r.clusters[j])) ** 0.5) for i, j, v, *_ in match_model.candidates(r.clusters, r.recs, r.feats)]


def fit(data):
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier
    x, y, w = (np.array([d[i] for d in data]) for i in range(3))
    m = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.06, max_leaf_nodes=15, min_samples_leaf=40, l2_regularization=3, random_state=0).fit(x, y, sample_weight=w)
    trees = [[[-1, round(float(n["value"]), 5)] if n["is_leaf"] else [int(n["feature_idx"]), round(float(n["num_threshold"]), 6), int(n["left"]), int(n["right"])] for n in p[0].nodes] for p in m._predictors]
    return m, {"base": float(m._baseline_prediction.ravel()[0]), "typical": [float(v) for v in np.median(x, axis=0)], "trees": trees, "trained_on": len(y)}, x


def main() -> None:
    from backend import match_model as M
    with ProcessPoolExecutor(7) as ex:
        got = list(ex.map(rows, [(s, 1000 + i) for s in STYLES for i in range(SEEDS)]))
    model, out, x = fit([r for _, rs in got for r in rs])
    M.PATH.write_text(json.dumps({"features": M.FEATURES, **out}, separators=(",", ":")), encoding="utf-8")
    M.load.cache_clear()
    gap = max(abs(M.probability([float(v) for v in x[i]]) - p) for i, p in enumerate(model.predict_proba(x[:300])[:, 1]))
    print(f"trained on {len(x)} unclear pairs; largest difference between scikit-learn and the exported trees: {gap:.5f}")
    from measure_accuracy import main as measure
    measure()


if __name__ == "__main__":
    main()
