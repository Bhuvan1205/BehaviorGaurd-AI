"""Load the email pipeline as it was before the revised prompt, without its database, and split the policy into subsections.

The app itself now runs R4. original_email_pipeline.py keeps the old prompts so that R0 to R3 can still be run."""
import importlib.util, pathlib, re, sys, types


def load_app(root):  # root is unused, kept so callers read the same
    for m in ("app", "app.api"):
        sys.modules.setdefault(m, types.ModuleType(m))
    db = types.ModuleType("app.api.db")
    db.get_cursor = None
    sys.modules["app.api.db"] = db
    spec = importlib.util.spec_from_file_location("email_pipeline", pathlib.Path(__file__).parent / "original_email_pipeline.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def policy_path(root):
    return str(pathlib.Path(root) / "data/dtaa_security_privacy_policy.md")


def section_titles(root):
    """{"3": "Acceptable Use of Corporate Email", ...}"""
    return dict(re.findall(r"^##\s+(\d+)\.\s+(.*?)\s*$", pathlib.Path(policy_path(root)).read_text(encoding="utf-8"), re.M))


def subsections(root):
    """{"3.2": (title, text), ...}; sections with no subsections keep their own number."""
    out, sec, key = {}, None, None
    for line in pathlib.Path(policy_path(root)).read_text(encoding="utf-8").splitlines():
        if m := re.match(r"^##\s+(\d+)\.\s+(.*)$", line):
            sec, key = m[1], None
            if sec in ("1", "11"):
                key = sec
                out[key] = [m[2], []]
        elif m := re.match(r"^###\s+(?:(\d+\.\d+)|Level (\d))\s+(.*)$", line):
            if sec:
                key = m[1] or f"{sec}.L{m[2]}"
                out[key] = [m[3].lstrip("— "), []]
        elif key and line.strip() not in ("", "---"):
            out[key][1].append(line.strip())
    return {k: (t, "\n".join(b)) for k, (t, b) in out.items()}
