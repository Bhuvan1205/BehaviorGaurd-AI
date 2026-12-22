"""Make a synthetic raw event file for the 60 seeded demo users: 80 days of routine logons, USB use, web, mail and file copies.
Two people misbehave:
  DEMO-1007  one night: logs on to three colleagues' PCs, copies files to a USB drive and visits a file-sharing site.
  DEMO-1024  in the last week, in normal hours: visits job sites, copies many files to USB and mails large attachments to a competitor.
Usage: python tools/generate_demo_raw_events.py data/demo_raw_events.csv"""
import sys

import numpy as np
import pandas as pd

EMPLOYEES = [f"DEMO-{1001 + i}" for i in range(60)]
DAYS = pd.date_range("2026-09-01", periods=80, freq="D")
SITES = [f"{n}.example.com" for n in ("intranet", "news", "search", "maps", "wiki", "mail", "travel", "weather", "video", "shop",
                                      "forum", "docs", "music", "sports", "bank", "recipes", "photos", "code", "learn", "health")]


def at(day, **kw):
    return day + pd.Timedelta(**kw)


def routine_logons(rng):
    rows = []
    for i, user in enumerate(EMPLOYEES):
        pc = f"PC-{1000 + i}"
        for day in DAYS:
            if day.weekday() >= 5:
                continue
            start = at(day, hours=8 + i % 3, minutes=int(rng.integers(0, 50)))
            rows.append((user, start, pc, "Logon"))
            if i % 4 == 0 and rng.random() < 0.3:
                rows.append((user, at(start, minutes=int(rng.integers(30, 200))), pc, "Connect"))
                rows.append((user, at(start, minutes=int(rng.integers(201, 300))), pc, "Disconnect"))
            rows.append((user, at(start, hours=8, minutes=int(rng.integers(0, 50))), pc, "Logoff"))
    return rows


def night_episode():
    """DEMO-1007: three colleagues' PCs and a USB drive in one night. Returns (rows, start of the night)."""
    night = at(DAYS[-3], hours=1)
    rows = []
    for k, pc in enumerate(["PC-1031", "PC-1042", "PC-1050"]):
        t = at(night, minutes=15 * k)
        rows.append((EMPLOYEES[6], t, pc, "Logon"))
        for j in range(4):
            rows.append((EMPLOYEES[6], at(t, minutes=2 + 3 * j), pc, "Connect"))
            rows.append((EMPLOYEES[6], at(t, minutes=3 + 3 * j), pc, "Disconnect"))
        rows.append((EMPLOYEES[6], at(t, minutes=14), pc, "Logoff"))
    return rows, night


def other_sources(rng, logons, night):
    """Web, mail and file events. Tuples: user, time, pc, activity, url, to, size, attachments, filename."""
    rows = []

    def web(user, t, pc, site):
        rows.append((user, t, pc, "WWW Visit", f"http://{site}/page{int(rng.integers(1, 99))}", None, None, None, None))

    def copy(user, t, pc, name):
        rows.append((user, t, pc, "File Copy", None, None, None, None, name))

    for user, start, pc, activity in logons:
        if activity == "Connect":
            for k in range(int(rng.integers(1, 4))):
                copy(user, at(start, minutes=1 + k), pc, f"report_{int(rng.integers(100, 999))}.pdf")
        if activity != "Logon":
            continue
        i = EMPLOYEES.index(user)
        for _ in range(int(rng.integers(3, 8))):  # everyone has a few favourite sites
            web(user, at(start, minutes=int(rng.integers(1, 480))), pc, SITES[(i + int(rng.integers(0, 6))) % len(SITES)])
        for _ in range(int(rng.integers(0, 4))):
            to = f"user{int(rng.integers(1, 60))}@behaviorguard.demo" if rng.random() < 0.7 else f"client{(i + int(rng.integers(0, 3))) % 12}@partner.example.org"
            rows.append((user, at(start, minutes=int(rng.integers(1, 480))), pc, "Email Send", None, to, int(rng.integers(8_000, 60_000)), int(rng.random() < 0.2), None))

    for k, pc in enumerate(["PC-1031", "PC-1042", "PC-1050"]):
        for j in range(6):
            copy(EMPLOYEES[6], at(night, minutes=15 * k + 3 + j), pc, f"project_{k}{j}.zip")
    for m in (50, 55, 58):
        web(EMPLOYEES[6], at(night, minutes=m), "PC-1050", "anonymous-file-drop.example.net")

    for day in [d for d in DAYS if d.weekday() < 5][-5:]:
        user, pc = EMPLOYEES[23], "PC-1023"
        for m in range(12):
            web(user, at(day, hours=11, minutes=5 * m), pc, ["job-board.example.net", "competitor-careers.example.net"][m % 2])
        rows.append((user, at(day, hours=14), pc, "Connect", None, None, None, None, None))
        for k in range(35):
            copy(user, at(day, hours=14, minutes=2 + k), pc, f"client_list_{k}.xlsx")
        for k in range(4):
            rows.append((user, at(day, hours=15, minutes=k), pc, "Email Send", None, "jobs@competitor-careers.example.net", 4_000_000, 3, None))
        rows.append((user, at(day, hours=14, minutes=50), pc, "Disconnect", None, None, None, None, None))
    return rows


def main(path):
    routine = routine_logons(np.random.default_rng(7))
    episode, night = night_episode()
    cols = ["user", "date", "pc", "activity"]
    extra = pd.DataFrame(other_sources(np.random.default_rng(8), routine, night),
                         columns=cols + ["url", "to", "size", "attachments", "filename"])
    df = pd.concat([pd.DataFrame(routine + episode, columns=cols), extra], ignore_index=True).sort_values("date", kind="stable")
    df[["size", "attachments"]] = df[["size", "attachments"]].astype("Int64")
    df["date"] = df["date"].dt.strftime("%m/%d/%Y %H:%M:%S")
    df.to_csv(path, index=False)
    print(len(df), "events; night episode by", EMPLOYEES[6], "at", night, "; daytime leak by", EMPLOYEES[23], "in the last five working days")


if __name__ == "__main__":
    main(sys.argv[1])
