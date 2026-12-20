"""Rebuild e9_release.joblib from its parts and check its sha256 against metadata.json.
Usage: python reassemble.py   (run inside this folder)"""
import glob, hashlib, json
data = b"".join(open(p, "rb").read() for p in sorted(glob.glob("e9_release.joblib.part*")))
want = json.load(open("metadata.json"))["sha256"]
assert hashlib.sha256(data).hexdigest() == want, "checksum mismatch"
open("e9_release.joblib", "wb").write(data); print("ok, sha256 matches")
