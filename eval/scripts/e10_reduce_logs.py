"""E10 step 2: shrink the large CERT web / email / file logs to compact per-user-hour tables.
Usage: e10_reduce_logs.py RAW_DIR OUT_PREFIX
RAW_DIR holds http.csv.zst, email.csv.zst, file.csv.zst (the CERT files without the id and content columns).
The free-text page / mail / file content is never read, so the features cannot key on scripted words.
"""
import sys, pyarrow as pa, pyarrow.csv as pc, polars as pl
RAW, OUT = sys.argv[1:3]

def batches(name, cols):
    f = pa.input_stream(f"{RAW}/{name}.csv.zst", compression="zstd")
    r = pc.open_csv(f, read_options=pc.ReadOptions(block_size=1 << 26),
                    convert_options=pc.ConvertOptions(column_types={c: pa.string() for c in cols + ["date"]}))
    for b in r: yield pl.from_arrow(pa.Table.from_batches([b]))
HOUR = pl.col("date").str.to_datetime("%m/%d/%Y %H:%M:%S").dt.truncate("1h").alias("hour")

# web: requests per user, hour and domain. Users and domains are stored as small integers to keep memory low.
codes = {"user": {}, "domain": {}}
def encode(d, c):
    m = codes[c]
    for v in d[c].unique().to_list(): m.setdefault(v, len(m))
    return pl.col(c).replace_strict(m, return_dtype=pl.UInt16)
KEY = ["user", "hour", "domain"]; parts, buf = [], []
for b in batches("http", ["user", "pc", "url", "activity"]):
    g = b.select("user", HOUR.dt.epoch("s").floordiv(3600).cast(pl.Int32).alias("hour"), pl.col("url").str.extract(r"^https?://([^/]+)", 1).fill_null("").alias("domain")).group_by(KEY).agg(pl.len().cast(pl.UInt16).alias("n"))
    buf.append(g.with_columns(encode(g, "user"), encode(g, "domain")))
    if len(buf) >= 16: parts.append(pl.concat(buf).group_by(KEY).agg(pl.col("n").sum().cast(pl.UInt16))); buf = []
w = pl.concat(parts + buf); del parts, buf
w = pl.concat([w.filter(pl.col("user") % 8 == k).group_by(KEY).agg(pl.col("n").sum().cast(pl.UInt32)) for k in range(8)])
w.write_parquet(f"{OUT}_web.parquet"); print("web rows", w.height, "requests", w["n"].sum(), "domains", len(codes["domain"]), flush=True); del w
for c, m in codes.items(): pl.DataFrame({c: list(m), "code": list(m.values())}, schema_overrides={"code": pl.UInt16}).write_parquet(f"{OUT}_web_{c}s.parquet")

# email: one row per sent message (r5+ also logs received mail, which is dropped)
ps = []
for b in batches("email", ["user", "pc", "to", "cc", "bcc", "from", "attachments", "activity"]):
    if "activity" in b.columns: b = b.filter(pl.col("activity") == "Send")
    att = pl.col("attachments").fill_null("")
    ps.append(b.select("user", "pc", HOUR, "from", pl.col("size").cast(pl.Float64),
        pl.concat_str([pl.col("to").fill_null(""), pl.col("cc").fill_null(""), pl.col("bcc").fill_null("")], separator=";").alias("rcpt"),
        pl.when(att.str.contains(r"^\d+$")).then(att.str.to_integer(strict=False)).when(att == "").then(0)
          .otherwise(att.str.count_matches(";", literal=True) + 1).cast(pl.Int32).alias("n_att")))
e = pl.concat(ps); e.write_parquet(f"{OUT}_email.parquet"); print("sent mails", e.height, flush=True); del e, ps

# files: copies to removable media only (all that r4.x logs; r5+ also logs local opens, which are dropped for comparability)
ps = []
for b in batches("file", ["user", "pc", "filename", "activity", "to_removable_media", "from_removable_media"]):
    if "to_removable_media" in b.columns: b = b.filter(pl.col("to_removable_media").str.to_lowercase() == "true")
    ps.append(b.select("user", "pc", HOUR, pl.col("filename").str.to_lowercase().str.ends_with(".exe").alias("exe")))
f = pl.concat(ps); f.write_parquet(f"{OUT}_file.parquet"); print("files to removable media", f.height, flush=True)
