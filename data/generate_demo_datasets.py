"""
BehaviorGuard-AI — Demo Dataset Generator
==========================================
Generates 3 CSV files for demonstrating the pipeline:

  dataset1_login_2026-06-13.csv  — Normal week  (baseline, no alerts)
  dataset2_login_2026-06-20.csv  — Anomalous week (spikes, triggers scoring)
  dataset3_emails_2026-06-20.csv — Email logs for anomalous users (triggers RAG)

Employee IDs match the seeded demo users: DEMO-1001 to DEMO-1060
Roles used for realistic pattern generation:
  - Security Analyst (DEMO-1001, 1009, ...) — shift=day, privileged
  - Software Engineer  (DEMO-1002, 1010, ...) — shift=day
  - Finance Manager    (DEMO-1003, 1011, ...) — shift=day, privileged
  - HR Specialist      (DEMO-1004, 1012, ...) — shift=day
  - Sales Executive    (DEMO-1005, 1013, ...) — shift=day, multi-device
  - IT Administrator   (DEMO-1006, 1014, ...) — shift=evening, privileged
  - Legal Counsel      (DEMO-1007, 1015, ...) — shift=evening, privileged
  - Operations Manager (DEMO-1008, 1016, ...) — shift=night

Run:  python data/generate_demo_datasets.py
"""

import csv
import uuid
import random
from datetime import date, datetime, time, timedelta

random.seed(2026)

# ── User catalog (matches seed_demo_data.py build_user_profiles logic) ─────────

ROLES = [
    "Security Analyst", "Software Engineer", "Finance Manager", "HR Specialist",
    "Sales Executive", "IT Administrator", "Legal Counsel", "Operations Manager",
]
FIRST_NAMES = [
    "Aarav", "Ishaan", "Vivaan", "Ananya", "Diya", "Meera", "Rohan", "Kabir",
    "Arjun", "Neha", "Priya", "Saanvi", "Kavya", "Rahul", "Nikhil", "Aisha",
    "Fatima", "Zoya", "Aditya", "Reyansh", "Mira", "Tara", "Kiran", "Nisha",
    "Varun", "Sneha", "Pooja", "Ritika", "Dev", "Tanvi", "Riya", "Siddharth",
    "Parth", "Anika", "Ira", "Om", "Samar", "Yash", "Aditi", "Madhav",
]
LAST_NAMES = [
    "Mehta", "Sharma", "Patel", "Iyer", "Reddy", "Kapoor", "Nair", "Khanna",
    "Bose", "Malhotra", "Joshi", "Desai", "Gupta", "Bhat", "Chawla", "Pillai",
    "Sen", "Trivedi", "Saxena", "Menon",
]
SHIFT_CYCLE = ["day", "day", "day", "day", "evening", "night"]
ANOMALY_CYCLE = [
    "normal", "normal", "normal", "normal", "normal",
    "night_spike", "burst_login", "device_spread", "weekend_admin",
]

def build_users():
    users = []
    for i in range(60):
        first = FIRST_NAMES[i % len(FIRST_NAMES)]
        last  = LAST_NAMES[(i * 3) % len(LAST_NAMES)]
        role  = ROLES[i % len(ROLES)]
        shift = SHIFT_CYCLE[i % len(SHIFT_CYCLE)]
        anomaly = "burst_login" if i == 0 else ANOMALY_CYCLE[i % len(ANOMALY_CYCLE)]
        privileged = role in {"Security Analyst", "IT Administrator", "Finance Manager", "Legal Counsel"}
        base_logons  = {"day": 2, "evening": 2, "night": 1}[shift]
        base_devices = 2 if role in {"IT Administrator", "Security Analyst"} else 1
        if role == "Sales Executive":
            base_devices = 2
        users.append({
            "employee_id":    f"DEMO-{1001 + i}",
            "full_name":      f"{first} {last}",
            "email":          f"{first.lower()}.{last.lower()}.{1001+i}@dtaa.com",
            "role":           role,
            "shift":          shift,
            "anomaly":        anomaly,
            "privileged":     privileged,
            "base_logons":    base_logons,
            "base_devices":   base_devices,
        })
    return users

USERS = build_users()

# Users whose anomaly patterns will fire in the anomalous week:
# burst_login  → DEMO-1001 (index 0), DEMO-1007 (index 6 — anomaly_cycle[6]="burst_login")
# night_spike  → DEMO-1006 (index 5 — anomaly_cycle[5]="night_spike"), DEMO-1015 (index 14 — cycle[14%9]=5)
# device_spread→ DEMO-1008 (index 7 — cycle[7]="device_spread")
# weekend_admin→ DEMO-1009 (index 8 — cycle[8]="weekend_admin") if privileged

def anchor_hour(shift):
    return {"day": 9, "evening": 15, "night": 23}[shift]

def week_dates(start_iso):
    """Returns Mon–Fri dates of the week starting on 'start_iso' (a Monday)."""
    start = date.fromisoformat(start_iso)
    return [start + timedelta(days=d) for d in range(7)]  # Mon–Sun (include weekend for weekend_admin)

# ── DATASET 1 — Normal Week (2026-06-13) ──────────────────────────────────────

def gen_normal_week(users, week_start="2026-06-13"):
    """Every user logs in normally — no spikes, no night activity."""
    rows = []
    days = week_dates(week_start)
    for u in users:
        anchor = anchor_hour(u["shift"])
        for day in days:
            weekday = day.weekday()
            is_weekend = weekday >= 5
            # Most non-privileged users don't work weekends
            if is_weekend and not u["privileged"] and random.random() < 0.85:
                continue
            # Number of login windows per day
            n_windows = 1 if u["shift"] == "night" else 2
            if is_weekend:
                n_windows = 1
            for slot in range(n_windows):
                hour = min(23, max(0, anchor + slot + random.randint(-1, 1)))
                minute = random.randint(5, 55)
                ts = datetime.combine(day, time(hour=hour, minute=minute))
                # Normal logon counts (no spikes)
                logons  = u["base_logons"] + random.randint(0, 1)
                logoffs = max(0, logons - random.randint(0, 1))
                # Normal devices
                devices = u["base_devices"]
                if u["role"] == "Sales Executive" and random.random() < 0.3:
                    devices = 2
                rows.append({
                    "user_id":      u["employee_id"],
                    "timestamp":    ts.strftime("%Y-%m-%d %H:%M:%S"),
                    "logon_count":  logons,
                    "logoff_count": logoffs,
                    "unique_pcs":   devices,
                })
    return rows


# ── DATASET 2 — Anomalous Week (2026-06-20) ───────────────────────────────────

def gen_anomalous_week(users, week_start="2026-06-20"):
    """
    Normal behavior for most users.
    Anomalous patterns for specific users:

    DEMO-1001 (burst_login)   — Monday 09:10 → +12 extra logons on 1 window
    DEMO-1006 (night_spike)   — Wednesday 23:45 → night activity, +8 logons, +3 devices
    DEMO-1007 (burst_login)   — Tuesday 10:00 → +10 extra logons
    DEMO-1008 (device_spread) — Thursday 14:00 → +5 extra devices, +4 logons
    DEMO-1015 (night_spike)   — Monday & Thursday 23:50 → night, +7 logons, +2 devices
    DEMO-1009 (weekend_admin) — Saturday 02:15 → privileged, night, +4 logons, +1 device
    """
    ANOMALOUS_OVERRIDES = {
        "DEMO-1001": [
            # burst_login: Monday 09:10 massive logon spike
            {"day_offset": 0, "hour": 9,  "minute": 10, "logons": 15, "devices": 1, "extra": True},
            {"day_offset": 0, "hour": 11, "minute": 30, "logons": 3,  "devices": 1},
            {"day_offset": 1, "hour": 9,  "minute": 15, "logons": 3,  "devices": 1},
            {"day_offset": 2, "hour": 9,  "minute": 5,  "logons": 3,  "devices": 1},
            {"day_offset": 3, "hour": 10, "minute": 20, "logons": 14, "devices": 1, "extra": True},
            {"day_offset": 4, "hour": 9,  "minute": 45, "logons": 2,  "devices": 1},
        ],
        "DEMO-1006": [
            # night_spike: normal evening windows + 1 late-night spike
            {"day_offset": 0, "hour": 15, "minute": 10, "logons": 2,  "devices": 2},
            {"day_offset": 1, "hour": 15, "minute": 30, "logons": 2,  "devices": 2},
            {"day_offset": 2, "hour": 15, "minute": 5,  "logons": 2,  "devices": 2},
            {"day_offset": 2, "hour": 23, "minute": 45, "logons": 9,  "devices": 5, "extra": True},  # spike
            {"day_offset": 3, "hour": 15, "minute": 20, "logons": 2,  "devices": 2},
            {"day_offset": 4, "hour": 15, "minute": 15, "logons": 2,  "devices": 2},
            {"day_offset": 4, "hour": 23, "minute": 50, "logons": 8,  "devices": 4, "extra": True},  # spike
        ],
        "DEMO-1007": [
            # burst_login: Tuesday spike
            {"day_offset": 0, "hour": 15, "minute": 10, "logons": 2,  "devices": 1},
            {"day_offset": 1, "hour": 10, "minute": 0,  "logons": 13, "devices": 1, "extra": True},
            {"day_offset": 2, "hour": 15, "minute": 30, "logons": 2,  "devices": 1},
            {"day_offset": 3, "hour": 15, "minute": 5,  "logons": 12, "devices": 1, "extra": True},
            {"day_offset": 4, "hour": 15, "minute": 20, "logons": 2,  "devices": 1},
        ],
        "DEMO-1008": [
            # device_spread: Thursday massive device spread
            {"day_offset": 0, "hour": 23, "minute": 10, "logons": 1,  "devices": 1},
            {"day_offset": 1, "hour": 23, "minute": 20, "logons": 1,  "devices": 1},
            {"day_offset": 2, "hour": 23, "minute": 5,  "logons": 1,  "devices": 1},
            {"day_offset": 3, "hour": 23, "minute": 30, "logons": 6,  "devices": 7, "extra": True},  # spread
            {"day_offset": 4, "hour": 23, "minute": 15, "logons": 5,  "devices": 6, "extra": True},  # spread
        ],
        "DEMO-1015": [
            # night_spike (second occurrence in the cycle)
            {"day_offset": 0, "hour": 9,  "minute": 5,  "logons": 2,  "devices": 1},
            {"day_offset": 0, "hour": 23, "minute": 50, "logons": 8,  "devices": 3, "extra": True},
            {"day_offset": 2, "hour": 9,  "minute": 15, "logons": 2,  "devices": 1},
            {"day_offset": 2, "hour": 23, "minute": 55, "logons": 7,  "devices": 3, "extra": True},
            {"day_offset": 4, "hour": 9,  "minute": 30, "logons": 2,  "devices": 1},
        ],
        "DEMO-1009": [
            # weekend_admin: privileged user active at 02:15 on Saturday
            {"day_offset": 0, "hour": 9,  "minute": 5,  "logons": 2,  "devices": 2},
            {"day_offset": 1, "hour": 9,  "minute": 20, "logons": 2,  "devices": 2},
            {"day_offset": 2, "hour": 9,  "minute": 10, "logons": 2,  "devices": 2},
            {"day_offset": 3, "hour": 9,  "minute": 15, "logons": 2,  "devices": 2},
            {"day_offset": 4, "hour": 9,  "minute": 25, "logons": 2,  "devices": 2},
            {"day_offset": 5, "hour": 2,  "minute": 15, "logons": 6,  "devices": 3, "extra": True},  # weekend night
        ],
    }

    rows = []
    start = date.fromisoformat(week_start)
    days = [start + timedelta(days=d) for d in range(7)]

    for u in users:
        emp_id = u["employee_id"]
        if emp_id in ANOMALOUS_OVERRIDES:
            for w in ANOMALOUS_OVERRIDES[emp_id]:
                day = days[w["day_offset"]]
                ts = datetime.combine(day, time(hour=w["hour"], minute=w["minute"]))
                logons  = w["logons"]
                logoffs = max(0, logons - random.randint(0, 2))
                rows.append({
                    "user_id":      emp_id,
                    "timestamp":    ts.strftime("%Y-%m-%d %H:%M:%S"),
                    "logon_count":  logons,
                    "logoff_count": logoffs,
                    "unique_pcs":   w["devices"],
                })
        else:
            # Normal behavior for everyone else
            anchor = anchor_hour(u["shift"])
            for day in days:
                weekday = day.weekday()
                is_weekend = weekday >= 5
                if is_weekend and not u["privileged"] and random.random() < 0.85:
                    continue
                n_windows = 1 if u["shift"] == "night" else 2
                if is_weekend:
                    n_windows = 1
                for slot in range(n_windows):
                    hour   = min(23, max(0, anchor + slot + random.randint(-1, 1)))
                    minute = random.randint(5, 55)
                    ts = datetime.combine(day, time(hour=hour, minute=minute))
                    logons  = u["base_logons"] + random.randint(0, 1)
                    logoffs = max(0, logons - random.randint(0, 1))
                    devices = u["base_devices"]
                    rows.append({
                        "user_id":      emp_id,
                        "timestamp":    ts.strftime("%Y-%m-%d %H:%M:%S"),
                        "logon_count":  logons,
                        "logoff_count": logoffs,
                        "unique_pcs":   devices,
                    })
    return rows


# ── DATASET 3 — Email Logs (2026-06-20 week, anomalous users) ─────────────────

SUSPICIOUS_EMAILS = [
    # DEMO-1001 (burst_login, Security Analyst)
    {
        "employee_id": "DEMO-1001",
        "emails": [
            {
                "day_offset": 0, "hour": 9, "minute": 15,
                "recipient_to": "priya.sharma@external-consulting.com",
                "subject": "Customer Database Export — Q2 Records",
                "content": "Hi Priya, as discussed, please find the Q2 customer database export attached. This includes all records from Jan to June. Please handle with care and do not share further. Regards.",
                "attachment_count": 1,
                "activity": "SEND",
                "size_bytes": 524288,
            },
            {
                # day_offset=3 = June 23, hour=10 matches the 10:00 anomalous window (logons=14)
                "day_offset": 3, "hour": 10, "minute": 25,
                "recipient_to": "backup.service@external-consulting.com",
                "subject": "Historical Data Transfer — Archive 2024-2025",
                "content": "Attached is the full historical data archive for years 2024 and 2025. The backup includes all employee records, pricing information, and supplier contracts as requested.",
                "attachment_count": 2,
                "activity": "SEND",
                "size_bytes": 2097152,
            },
            {
                # day_offset=3 = June 23, hour=10 same window — 2nd email in same burst window
                "day_offset": 3, "hour": 10, "minute": 50,
                "recipient_to": "ravi.kumar@gmail.com",
                "subject": "Source Code Repository — Latest Build",
                "content": "Ravi, sending you the latest source code snapshot from our private repository. Please keep this confidential and do not distribute. The design documents are also attached.",
                "attachment_count": 3,
                "activity": "SEND",
                "size_bytes": 8388608,
            },
        ],
    },
    # DEMO-1006 (night_spike, IT Administrator)
    {
        "employee_id": "DEMO-1006",
        "emails": [
            {
                "day_offset": 2, "hour": 23, "minute": 50,
                "recipient_to": "anon@protonmail.com",
                "subject": "System Credentials — Admin Access",
                "content": "Here are the admin credentials for the production server: Username: sysadmin Password: Secure!2026. Please update once you have access. Do not store this in any document.",
                "attachment_count": 0,
                "activity": "SEND",
                "size_bytes": 1024,
            },
            {
                "day_offset": 4, "hour": 23, "minute": 52,
                "recipient_to": "it.outsource@techventures.io",
                "subject": "Database Backup Export — Full Archive",
                "content": "As per the offboarding procedure, attached is the complete database backup including all customer records and pricing configurations. Please acknowledge receipt.",
                "attachment_count": 1,
                "activity": "SEND",
                "size_bytes": 4194304,
            },
        ],
    },
    # DEMO-1007 (burst_login, Legal Counsel)
    {
        "employee_id": "DEMO-1007",
        "emails": [
            {
                "day_offset": 1, "hour": 10, "minute": 5,
                "recipient_to": "personal@yahoo.com;competitor.research@outlook.com",
                "subject": "Confidential Contract Documents — Research Data",
                "content": "Please find attached all the confidential client contracts and associated research data. This is for the competitor analysis project. All documents are marked confidential.",
                "attachment_count": 4,
                "activity": "SEND",
                "size_bytes": 3145728,
            },
            {
                # day_offset=3 = June 23, hour=15 matches the 15:00 window (spike at 15:05, logons=12)
                "day_offset": 3, "hour": 15, "minute": 10,
                "recipient_to": "raj.verma@external-legal.com",
                "subject": "Intellectual Property Transfer — Design Documents",
                "content": "Hi Raj, as per our discussion, I am transferring all intellectual property design documents and source specifications to your secure repository. Please confirm receipt and initiate the transfer process.",
                "attachment_count": 2,
                "activity": "SEND",
                "size_bytes": 1572864,
            },
        ],
    },
    # DEMO-1009 (weekend_admin, Security Analyst — privileged)
    {
        "employee_id": "DEMO-1009",
        "emails": [
            {
                "day_offset": 5, "hour": 2, "minute": 20,  # Saturday 02:20
                "recipient_to": "arjun.nair@personal.com",
                "subject": "Confidential — Pricing and Supplier Records",
                "content": "Arjun, transferring the complete supplier contract database and pricing records as discussed. This includes all current and historical supplier agreements. Handle this as confidential.",
                "attachment_count": 2,
                "activity": "SEND",
                "size_bytes": 2621440,
            },
        ],
    },
]

def gen_email_dataset(week_start="2026-06-20"):
    """
    Generate email_events CSV for anomalous users during/around their anomalous windows.
    Columns: id, employee_id, email_date, recipient_to, subject, content, created_at,
             attachment_count, pc, sender_email, activity, size_bytes
    """
    # Build sender email map
    sender_map = {u["employee_id"]: u["email"] for u in USERS}

    rows = []
    start = date.fromisoformat(week_start)

    for entry in SUSPICIOUS_EMAILS:
        emp_id = entry["employee_id"]
        user = next(u for u in USERS if u["employee_id"] == emp_id)
        sender_email = sender_map[emp_id]
        pc_name = f"PC-{emp_id}-01"

        for mail in entry["emails"]:
            day = start + timedelta(days=mail["day_offset"])
            ts = datetime.combine(day, time(hour=mail["hour"], minute=mail["minute"]))
            ts_str = ts.strftime("%Y-%m-%d %H:%M:%S")
            rows.append({
                "id":               str(uuid.uuid4()),
                "employee_id":      emp_id,
                "email_date":       ts_str,
                "recipient_to":     mail["recipient_to"],
                "subject":          mail["subject"],
                "content":          mail["content"],
                "created_at":       ts_str,
                "attachment_count": mail["attachment_count"],
                "pc":               pc_name,
                "sender_email":     sender_email,
                "activity":         mail.get("activity", "SEND"),
                "size_bytes":       mail.get("size_bytes", 1024),
            })

    # Add some normal internal emails to balance the dataset
    NORMAL_EMAILS = [
        ("DEMO-1002", "Meeting notes — Sprint Review", "Hi team, here are the notes from today's sprint review meeting. Action items are listed at the bottom. Please confirm availability for next week's session."),
        ("DEMO-1003", "Q2 Budget Approval", "The Q2 budget report has been finalized. Please review and approve by end of day. No sensitive data is attached."),
        ("DEMO-1004", "HR Policy Update — Leave Management", "Dear team, this is a reminder about the updated leave management policy effective July 1. Please read through the attached document."),
        ("DEMO-1010", "Team Sync — Technical Discussion", "Hey all, syncing on the backend refactor. Attaching the architecture doc for review. Nothing confidential."),
        ("DEMO-1020", "Client Call Summary", "Attached is the summary from today's client call. Please review and share feedback. Internal distribution only."),
    ]
    for emp_id, subject, content in NORMAL_EMAILS:
        user = next((u for u in USERS if u["employee_id"] == emp_id), None)
        if not user:
            continue
        # Normal business hours
        day = start + timedelta(days=random.randint(0, 4))
        ts = datetime.combine(day, time(hour=random.randint(9, 16), minute=random.randint(10, 50)))
        ts_str = ts.strftime("%Y-%m-%d %H:%M:%S")
        rows.append({
            "id":               str(uuid.uuid4()),
            "employee_id":      emp_id,
            "email_date":       ts_str,
            "recipient_to":     f"team-internal@dtaa.com",
            "subject":          subject,
            "content":          content,
            "created_at":       ts_str,
            "attachment_count": 0,
            "pc":               f"PC-{emp_id}-01",
            "sender_email":     sender_map.get(emp_id, f"{emp_id.lower()}@dtaa.com"),
            "activity":         "SEND",
            "size_bytes":       random.randint(2048, 20480),
        })

    return rows


# ── Write CSVs ────────────────────────────────────────────────────────────────

import os

OUT_DIR = os.path.dirname(os.path.abspath(__file__))

LOG_COLS   = ["user_id", "timestamp", "logon_count", "logoff_count", "unique_pcs"]
EMAIL_COLS = ["id", "employee_id", "email_date", "recipient_to", "subject", "content",
              "created_at", "attachment_count", "pc", "sender_email", "activity", "size_bytes"]


def write_csv(rows, filename, fieldnames):
    path = os.path.join(OUT_DIR, filename)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"[OK] Written {len(rows)} rows -> {path}")


if __name__ == "__main__":
    print("Generating BehaviorGuard-AI demo datasets...")
    print()

    d1 = gen_normal_week(USERS, "2026-06-13")
    write_csv(d1, "dataset1_login_2026-06-13.csv", LOG_COLS)

    d2 = gen_anomalous_week(USERS, "2026-06-20")
    write_csv(d2, "dataset2_login_2026-06-20.csv", LOG_COLS)

    d3 = gen_email_dataset("2026-06-20")
    write_csv(d3, "dataset3_emails_2026-06-20.csv", EMAIL_COLS)

    print()
    print("Done! Upload instructions:")
    print("  1. POST /pipeline/upload-log   ?batch_date=2026-06-13  ->  dataset1_login_2026-06-13.csv")
    print("  2. POST /pipeline/upload-log   ?batch_date=2026-06-20  ->  dataset2_login_2026-06-20.csv")
    print("  3. POST /pipeline/upload-emails                        ->  dataset3_emails_2026-06-20.csv")
    print()
    print("Alert logic: needs 3 anomalous batch_dates in 60 days.")
    print("  The seed data already has anomalies in March 2026.")
    print("  These 2 new batches bring the total to 3 -> alerts WILL fire for flagged users.")
