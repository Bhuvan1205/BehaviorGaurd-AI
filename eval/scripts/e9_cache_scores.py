"""Score a split with the frozen E9 models and cache the component scores (no labels used).
Usage: e9_cache_scores.py WORK_DIR SPLIT   (SPLIT = train | val | test)"""
import sys, os, pickle, numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util
W, SPLIT = sys.argv[1:3]
sys.argv = ["x", "none", W]  # load the class definitions without running a mode
spec = importlib.util.spec_from_file_location("e9", os.path.join(os.path.dirname(os.path.abspath(__file__)), "e9_train_eval.py"))
e9 = importlib.util.module_from_spec(spec); sys.modules["__main__"].__dict__.update({}); spec.loader.exec_module(e9)
import __main__
for c in ["IFModel", "HDBModel", "V3Model"]: setattr(__main__, c, getattr(e9, c))
models = pickle.load(open(f"{W}/e9_models.pkl", "rb"))
d = {"train": e9.tr, "val": e9.va, "test": e9.te}[SPLIT]
out = {name: m.score(d) for name, m in models.items()}
out["frozen_IF_r62"] = d.frozen_IF_r62.values
out["night_rule"] = d.night_activity_flag.values + 1e-3 * d.hour_deviation.values
out["random"] = np.random.default_rng(1).random(len(d))
np.savez(f"{W}/e9_scores_{SPLIT}.npz", **out); print(SPLIT, "cached", list(out))
