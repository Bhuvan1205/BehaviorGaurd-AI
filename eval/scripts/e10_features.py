"""E10 step 3: one row per user-day, with features from logon, USB, file, email and web logs.
Usage: e10_features.py RELEASE WINDOWS.parquet E9_SCORES.parquet LOG_PREFIX LOGON_GLOB LDAP_DIR ANSWERS_DIR OUT.parquet

No look-ahead: a day's features use that day's events and earlier days only (peer features compare with the same day of the
peer group). The score is therefore available when the day closes. No label is used here except to write the y columns.
"""
import sys, glob, csv, os, numpy as np, polars as pl
REL, WIN, SC, LOGS, LOGON, LDAP, ANS, OUT = sys.argv[1:9]
D = pl.col("hour").dt.truncate("1d").alias("day")
OFF = (pl.col("hour").dt.hour() < 7) | (pl.col("hour").dt.hour() >= 19) | (pl.col("hour").dt.weekday() >= 6)

# ---------- logon + USB: E9 windows and scores, rolled up to days
w = pl.read_parquet(WIN).with_columns(pl.col("window").cast(pl.Datetime("us")).alias("hour"))
s = pl.read_parquet(SC).with_columns(pl.col("window").cast(pl.Datetime("us")).alias("hour")).drop("window")
w = w.join(s, on=["user", "hour"], how="left").with_columns(D)
roles = w.select("user", "role_group").unique("user")
day = w.group_by("user", "day").agg(
    pl.col("if_r").max(), pl.col("v3_r").max(), pl.col("e9_unsup").max(), pl.col("e9_final").max(),
    pl.col("logon_count").sum().alias("logons"), pl.col("usb_connects").sum().alias("usb"), pl.col("new_pc_logons").sum().alias("new_pc"),
    pl.col("foreign_pc").max(), pl.col("hour_rarity").max(), pl.col("weekend_rarity").max(), pl.col("usb_rarity").max(),
    pl.col("usb_day_burst").max(), pl.col("usb_offhours").max(), pl.len().alias("n_windows"),
    pl.col("logon_count").filter(OFF).sum().alias("off_logons"), pl.col("y_obs").any())

# ---------- causal PC ownership per user, PC and day (share of that PC's logons on earlier days)
lg = pl.concat([pl.read_csv(f, columns=["date", "user", "pc", "activity"]) for f in sorted(glob.glob(LOGON))]).filter(pl.col("activity") == "Logon")
lg = lg.with_columns(pl.col("date").str.to_datetime("%m/%d/%Y %H:%M:%S").dt.truncate("1d").alias("day")).group_by("user", "pc", "day").len("n")
tot = lg.group_by("pc", "day").agg(pl.col("n").sum().alias("t")).sort("day").with_columns(
    (pl.col("t").cum_sum().over("pc", order_by="day") - pl.col("t")).alias("t_prior")).drop("t")
own = lg.sort("day").with_columns((pl.col("n").cum_sum().over("user", "pc", order_by="day") - pl.col("n")).alias("u_prior")).join(tot, on=["pc", "day"])
own = own.select("user", "pc", "day", ((pl.col("t_prior") >= 5) & (pl.col("u_prior") / pl.col("t_prior").clip(1) < 0.05)).alias("others_pc"))

# ---------- files copied to removable media
f = pl.read_parquet(f"{LOGS}_file.parquet").with_columns(pl.col("hour").cast(pl.Datetime("us"))).with_columns(D)
fh = f.group_by("user", "hour").len("files_h")
fd = f.join(own, on=["user", "pc", "day"], how="left").group_by("user", "day").agg(
    pl.len().alias("files"), pl.col("exe").sum().alias("files_exe"), OFF.sum().alias("files_off"), pl.col("others_pc").fill_null(False).sum().alias("files_others_pc"))

# ---------- email sent
L = pl.concat([pl.read_csv(x, columns=["employee_name", "user_id"]) for x in sorted(glob.glob(LDAP + "/**/*.csv", recursive=True))]).unique("user_id")
L = L.select(pl.col("user_id").alias("user"), pl.col("employee_name").str.split(" ").list.last().str.to_lowercase().alias("surname"))
e = pl.read_parquet(f"{LOGS}_email.parquet").with_columns(pl.col("hour").cast(pl.Datetime("us"))).with_columns(D).with_row_index("mid").join(L, on="user", how="left")
r = e.select("mid", "user", "day", "surname", pl.col("rcpt").str.to_lowercase().str.split(";").alias("a")).explode("a").filter(
    (pl.col("a").str.len_chars() > 3) & ~pl.col("a").str.ends_with("@dtaa.com"))
first = r.group_by("user", "a").agg(pl.col("day").min().alias("first"))
r = r.join(first, on=["user", "a"]).with_columns((pl.col("first") == pl.col("day")).alias("new_rcpt"),
    pl.col("a").str.split("@").list.first().str.contains(pl.col("surname").fill_null("~"), literal=True).alias("own_addr"))
mx = r.group_by("mid").agg(pl.len().alias("n_ext"), pl.col("new_rcpt").sum(), pl.col("own_addr").any())
e = e.join(mx, on="mid", how="left").with_columns(pl.col("n_ext", "new_rcpt").fill_null(0), pl.col("own_addr").fill_null(False)).join(own, on=["user", "pc", "day"], how="left")
X = pl.col("n_ext") > 0
ed = e.group_by("user", "day").agg(pl.len().alias("mails"), X.sum().alias("mails_ext"), pl.col("new_rcpt").sum().alias("mail_new_rcpt"),
    pl.col("n_att").filter(X).sum().alias("att_ext"), (pl.col("size").filter(X).sum() / 1e6).alias("mb_ext"),
    pl.col("size").filter(X).max().alias("max_ext_size"), (pl.col("own_addr") & (pl.col("n_att") > 0)).sum().alias("att_to_own_addr"),
    pl.col("own_addr").sum().alias("mails_own_addr"), (pl.col("others_pc").fill_null(False)).sum().alias("mails_others_pc"),
    (pl.col("others_pc").fill_null(False) & X & (pl.col("n_att") > 0)).sum().alias("att_ext_others_pc"))

# ---------- web: novelty and rarity of domains, learned only from earlier days
# (users, domains, hours and days are integers here; the tables reach 80 million rows)
wb = pl.read_parquet(f"{LOGS}_web.parquet").with_columns(pl.col("hour").floordiv(24).cast(pl.Int32).alias("day"))
UC = pl.read_parquet(f"{LOGS}_web_users.parquet"); N = UC.height
hod, wdn = pl.col("hour") % 24, (pl.col("day") + 3) % 7  # 1970-01-01 was a Thursday, so 5 and 6 are the weekend
woff = wb.filter((hod < 7) | (hod >= 19) | (wdn >= 5)).group_by("user", "day").agg(pl.col("n").sum().alias("web_off"))
ud = pl.concat([wb.filter(pl.col("user") % 8 == k).group_by("user", "day", "domain").agg(pl.col("n").sum()) for k in range(8)])
fv = ud.group_by("user", "domain").agg(pl.col("day").min().alias("first")); u0 = fv.group_by("user").agg(pl.col("first").min().alias("u0")); start = ud["day"].min()
# pop = distinct users who had visited the domain before this day
grid = fv.group_by("domain", "first").len("k").rename({"first": "day"})
days = pl.DataFrame({"day": range(start, ud["day"].max() + 1)}, schema={"day": pl.Int32})
grid = grid.select("domain").unique().join(days, how="cross").join(grid, on=["domain", "day"], how="left").with_columns(pl.col("k").fill_null(0).cast(pl.Int32)).sort("domain", "day")
grid = grid.select("domain", "day", (pl.col("k").cum_sum().over("domain") - pl.col("k")).alias("pop"))
warm = pl.col("day") >= start + 30; rare = warm & (pl.col("pop") < 0.02 * N); wds, rds = [], []
for k in range(8):
    p = ud.filter(pl.col("user") % 8 == k).join(fv, on=["user", "domain"]).join(u0, on="user").join(grid, on=["domain", "day"], how="left")
    age = pl.col("day") - pl.col("first")
    wds.append(p.group_by("user", "day").agg(pl.col("n").sum().alias("web"), pl.len().alias("web_domains"),
        ((age == 0) & (pl.col("day") - pl.col("u0") >= 30)).sum().alias("web_new_domains"),
        pl.col("n").filter((age <= 60) & (pl.col("first") > pl.col("u0") + 30)).sum().alias("web_recent_new_req"),
        pl.when(warm).then(-((pl.col("pop") + 1) / (N + 1)).log()).otherwise(0).max().alias("web_max_rarity"),
        rare.sum().alias("web_rare_domains"), pl.col("n").filter(rare).sum().alias("web_rare_req")))
    rds.append(p.filter(rare).select("user", "day", "domain"))
del ud
DAY = pl.from_epoch(pl.col("day").cast(pl.Int64) * 86400).cast(pl.Datetime("us")).alias("day")
names = lambda x: x.rename({"user": "code"}).join(UC, on="code").drop("code")
wd = names(pl.concat(wds).join(woff, on=["user", "day"], how="left")).with_columns(DAY)
rare_h = names(wb.join(pl.concat(rds), on=["user", "day", "domain"], how="semi").group_by("user", "hour").agg(pl.col("n").sum().alias("rare_n")))
rare_h = rare_h.select("user", pl.from_epoch(pl.col("hour").cast(pl.Int64) * 3600).cast(pl.Datetime("us")).alias("hour"), "rare_n"); del wb

# ---------- sequences: what happens in the 3 hours from a USB connect or an unusual-hour logon
usb_h = w.filter(pl.col("usb_connects") > 0).select("user", "hour", "hour_rarity")
def after(ev, name, src=usb_h):
    j = pl.concat([src.select("user", (pl.col("hour") + pl.duration(hours=k)).alias("hour")) for k in range(3)]).unique()
    return ev.join(j, on=["user", "hour"], how="semi").with_columns(D).group_by("user", "day").agg(pl.col(ev.columns[2]).sum().alias(name))
odd_h = w.filter((pl.col("logon_count") > 0) & (pl.col("hour_rarity") > 4)).select("user", "hour")
mail_h = e.filter(X & (pl.col("n_att") > 0)).group_by("user", "hour").len("m")
seq = [after(rare_h, "seq_usb_rareweb"), after(mail_h, "seq_usb_extmail"), after(fh, "seq_odd_files", odd_h), after(rare_h, "seq_odd_rareweb", odd_h),
       after(usb_h.select("user", "hour", pl.lit(1).alias("u")), "seq_odd_usb", odd_h)]

t = pl.concat([x.select("user", "day") for x in (day, fd, ed, wd)]).unique()
for x in [day, fd, ed, wd] + seq: t = t.join(x, on=["user", "day"], how="left")
t = t.join(roles, on="user", how="left").with_columns(pl.col("role_group").fill_null("other"), pl.col("y_obs").fill_null(False))
t = t.with_columns(pl.selectors.numeric().fill_null(0)).sort("user", "day")

# ---------- personal baselines (previous 30 active days), 7-day trends, peer comparison
BASE = ["logons", "usb", "off_logons", "files", "mails_ext", "att_ext", "mb_ext", "web", "web_domains", "web_new_domains", "web_recent_new_req", "web_off"]
ex = []
for c in BASE:
    p = pl.col(c).cast(pl.Float64); prev = p.shift(1).over("user")
    m = p.shift(1).rolling_mean(30, min_samples=5).over("user"); sd = p.shift(1).rolling_std(30, min_samples=5).over("user")
    ex.append(((p - m) / (sd + 0.5)).fill_null(0).fill_nan(0).clip(-20, 50).alias(f"{c}_self"))
    ex.append(((p - p.mean().over("role_group", "day")) / (p.std().over("role_group", "day").fill_null(0) + 0.5)).fill_nan(0).clip(-20, 50).alias(f"{c}_peer"))
for c in ["usb", "files", "web_recent_new_req", "off_logons", "att_ext"]:
    p = pl.col(c).cast(pl.Float64)
    ex.append((p.rolling_mean(7, min_samples=1).over("user") / (p.shift(7).rolling_mean(60, min_samples=1).over("user").fill_null(0) + 0.5)).clip(0, 100).alias(f"{c}_trend"))
ex += [pl.col("e9_unsup").shift(1).rolling_max(7, min_samples=1).over("user").fill_null(0).alias("prev7_max_unsup"),
       (pl.col("e9_unsup") > 0.99).cast(pl.Float64).shift(1).rolling_sum(14, min_samples=1).over("user").fill_null(0).alias("prev14_high_days"),
       pl.int_range(pl.len()).over("user").alias("history_days")]
t = t.with_columns(ex)

# ---------- labels: any malicious event of any type that day
ins = pl.read_csv(ANS + "/insiders.csv", infer_schema=False).filter(pl.col("dataset") == REL)
rows = []
for q in ins.iter_rows(named=True):
    p = [x for x in glob.glob(f"{ANS}/**/{q['details']}", recursive=True)][0]
    rows += [(int(q["scenario"]), q["details"], v[0], v[2], v[3]) for v in csv.reader(open(p, encoding="latin-1")) if len(v) >= 5]
m = pl.DataFrame(rows, schema=["scenario", "incident", "type", "date", "user"], orient="row").with_columns(pl.col("date").str.to_datetime("%m/%d/%Y %H:%M:%S").dt.truncate("1d").alias("day"))
y = m.group_by("user", "day").agg(pl.lit(True).alias("y_any"), pl.col("incident").first(), (pl.col("type") == "http").all().alias("y_web_only"))
t = t.join(y, on=["user", "day"], how="left").with_columns(pl.col("y_any", "y_web_only").fill_null(False))
t = t.join(m.group_by("user").agg(pl.col("scenario").first()), on="user", how="left").with_columns(pl.lit(REL).alias("release"))
t.write_parquet(OUT)
print(REL, "user-days", t.height, "users", t["user"].n_unique(), "| malicious days", int(t["y_any"].sum()), "of", y.height, "| with logon/USB", int(t["y_obs"].sum()),
      "| insiders", m["incident"].n_unique(), "| columns", len(t.columns))
