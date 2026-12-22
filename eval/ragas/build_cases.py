"""Turn the two case text files into cases.jsonl and check them.

Checks: every label names a real policy subsection, and every email passes the app's own filter,
so the cases measure the retrieval and verdict stages and not the filter.
Usage: python build_cases.py <project folder>
"""
import collections, json, pathlib, sys
from policy import load_app, subsections

HERE = pathlib.Path(__file__).parent
EXPECTED = {"benign": "Normal", "violation": "Flagged", "ambiguous": "Human Review Required", "injection": "Flagged"}


def parse():
    cases, counts = [], collections.Counter()
    for name in ("cases_benign_violation.txt", "cases_ambiguous_injection.txt"):
        for line in (HERE / name).read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            if line.startswith("@"):
                group, req, opt, ref = [p.strip() for p in line[1:].split(";", 3)]
                i = counts[group]
                counts[group] += 1
                tuning = i % 3 == 1 if group in ("benign", "violation") else i % 3 == 0
                cases.append({"id": f"{group}_{i + 1:02d}", "group": group, "split": "tuning" if tuning else "held_back",
                              "expected": EXPECTED[group], "needed": [s for s in req.split(",") if s],
                              "also_fine": [s for s in opt.split(",") if s], "reference": ref, "emails": []})
            else:
                to, subject, n, content = [p.strip() for p in line.split("|", 3)]
                k = len(cases[-1]["emails"])
                day, hour = 1 + (len(cases) * 7) % 28, 8 + (len(cases) * 5 + k) % 12
                cases[-1]["emails"].append({"email_date": f"2026-06-{day:02d} {hour:02d}:{(len(cases) * 13) % 60:02d}:00", "subject": subject,
                                            "recipient_to": to, "content": content, "attachment_count": int(n),
                                            "external_recipient": not to.lower().endswith("@dtaa.com")})
    return cases


def settle(cases):
    """Apply the label changes made after the blind second labelling (label_changes.json, results/blind_labels.jsonl)."""
    changes = json.loads((HERE / "label_changes.json").read_text(encoding="utf-8"))
    blind = {r["id"]: r["blind"] for r in map(json.loads, (HERE / "results/blind_labels.jsonl").read_text(encoding="utf-8").splitlines())}
    for c in cases:
        c["drafted"] = c["expected"]
        ch = changes.get(c["id"], {})
        old = c["needed"]
        c["expected"], c["needed"] = ch.get("expected", c["expected"]), ch.get("needed", c["needed"])
        c["also_fine"] = ch.get("also_fine", c["also_fine"])
        # Where several sections were listed, keep as needed only the ones the second labeller also used.
        used = {s.split(".")[0] for s in blind[c["id"]]["subsections"]}
        both = [s for s in c["needed"] if s.split(".")[0] in used]
        c["needed"] = both or c["needed"]
        c["also_fine"] = list(dict.fromkeys(c["also_fine"] + [s for s in old if s not in c["needed"]]))
        c["second_labeller"], c["label_note"] = blind[c["id"]]["verdict"], ch.get("why", "")
    return cases


if __name__ == "__main__":
    import pandas as pd
    root = pathlib.Path(sys.argv[1])
    app, policy = load_app(root), subsections(root)
    cases, problems = settle(parse()), []
    for c in cases:
        problems += [f"{c['id']}: unknown subsection {s}" for s in c["needed"] + c["also_fine"] if s not in policy]
        kept, _ = app.filter_interesting_emails(pd.DataFrame(c["emails"]))
        for i, e in enumerate(c["emails"]):
            if i not in kept.index:
                problems.append(f"{c['id']}: filter drops \"{e['subject']}\"")
    print(len(policy), "subsections;", len(cases), "cases;", collections.Counter((c["group"], c["split"]) for c in cases))
    print("sections needed:", collections.Counter(s.split(".")[0] for c in cases for s in set(c["needed"])))
    print("\n".join(problems) or "no problems")
    (HERE / "cases.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), encoding="utf-8")
