"""
RESULTS XBRL -> QUARTERLY EPS (owner's order of 17 Dec 2026 22:07 IST, second paste: the seasonal random-walk SUE pipeline, R-100).

NSE lists every quarterly financial-results filing with a link to its XBRL file (`/api/corporates-financial-results`, fields incl. symbol, period, relatingTo, fromDate, toDate, consolidated, cumulative,
audited, filingDate, broadCastDate, seqNumber, xbrl). This module (1) lists the filings in 31-day windows into `results_filings`, (2) fetches the XBRL of one filing per (symbol, quarter end) - the
CONSOLIDATED one when it exists, else the standalone one - and (3) stores the basic / diluted EPS of QUARTER-length contexts (the quarter and its year-earlier comparative) in `results_eps` (profit, revenue and longer periods are not stored: 500 MB database). It interprets nothing: the SUE is computed
from these facts in SQL (the EPS of the quarter and, from the SAME filing, the comparative of the same quarter a year earlier, so a split between the two years cannot corrupt the difference).

Politeness / safety: one request at a time, XBRL_SLEEP (default 0.4 s) between requests, at most XBRL_MAX_REQUESTS (default 2500) XBRL files per run, a run stops after 8 consecutive 403 / 429 / network
errors (logged, retried next slot). No credential of any kind. Reads nothing from the live report; writes only its two tables (self-creating, RLS on).
Run: once ~10 minutes after start and daily 21:45, 22:45, 23:45, 00:45, 01:45, 02:45 IST (XBRL_SLOTS to change; each run resumes where the last stopped). XBRL_FETCH=off disables.
Logs: XBRL|LIST (per run), XBRL|DISCOVERY (the first XBRL files: element names and context counts, no values), XBRL|SUMMARY, XBRL|ERROR.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

log = logging.getLogger("xbrl")
ARC = "https://nsearchives.nseindia.com"
_lock = threading.Lock()

DDL = ["""create table if not exists results_windows (win_start date primary key, win_end date not null, seen int not null default 0, listed_at timestamptz not null default now())""",
       """create table if not exists results_filings (
            symbol text not null, seq_number text not null, period_from date, period_to date, relating_to text, financial_year text, consolidated boolean, cumulative text, audited text,
            filing_date date, broadcast_date text, xbrl_url text, isin text, ind_as text, fetch_status text, fetched_at timestamptz, listed_at timestamptz not null default now(),
            primary key (symbol, seq_number))""",
       "alter table results_windows enable row level security",
       "create index if not exists results_filings_q on results_filings (symbol, period_to)",
       """create table if not exists results_eps (
            symbol text not null, seq_number text not null, fact text not null, ctx_from date not null, ctx_to date not null, value numeric,
            primary key (symbol, seq_number, fact, ctx_from, ctx_to))""",
       "alter table results_filings enable row level security", "alter table results_eps enable row level security"]

PARSER_VERSION = "3"                                                                     # 1 = contexts by id only; 2 = OneD/FourD dated by prefix; 3 = + the listing's quarter when the file defines no context, one basic fact per quarter
SUE_VIEW = """create or replace view sue_quarterly as
with fil as (                                                                      -- one filing per (symbol, quarter end): consolidated first, then the earliest filed
  select distinct on (f.symbol, f.period_to) f.symbol, f.seq_number, f.period_to, f.filing_date, f.broadcast_date, f.consolidated
  from results_filings f where f.fetch_status = 'ok' order by f.symbol, f.period_to, f.consolidated desc nulls last, f.filing_date),
cur as (select fil.*, e.value as eps from fil join results_eps e on e.symbol = fil.symbol and e.seq_number = fil.seq_number and e.ctx_to = fil.period_to and e.ctx_to - e.ctx_from between 80 and 100),
cl as (select cur.*,                                                                -- the five previous quarters of the same symbol, by position (a window, not a join: linear in the rows)
  lag(period_to, 1) over x as pt1, lag(eps, 1) over x as e1, lag(period_to, 2) over x as pt2, lag(eps, 2) over x as e2, lag(period_to, 3) over x as pt3, lag(eps, 3) over x as e3,
  lag(period_to, 4) over x as pt4, lag(eps, 4) over x as e4, lag(period_to, 5) over x as pt5, lag(eps, 5) over x as e5
  from cur window x as (partition by symbol order by period_to)),
pp as (select cl.*,                                                                 -- the LATEST earlier quarter that ended 350-380 days before this one (quarters are at least 89 days apart, so it is within 5 positions)
  case when pt1 between period_to - 380 and period_to - 350 then e1 when pt2 between period_to - 380 and period_to - 350 then e2 when pt3 between period_to - 380 and period_to - 350 then e3
       when pt4 between period_to - 380 and period_to - 350 then e4 when pt5 between period_to - 380 and period_to - 350 then e5 end as eps_older from cl),
j as (
  select c.symbol, c.seq_number, c.period_to, c.filing_date, c.broadcast_date, c.consolidated, c.eps, ec.value as eps_same_filing, c.eps_older as eps_older_filing,
         coalesce(ec.value, c.eps_older) as eps_prev, case when ec.value is not null then 'same_filing' when c.eps_older is not null then 'filing_4q_earlier' end as prev_src
  from pp c
  left join lateral (select value from results_eps e2 where e2.symbol = c.symbol and e2.seq_number = c.seq_number and e2.ctx_to between c.period_to - 380 and c.period_to - 350 and e2.ctx_to - e2.ctx_from between 80 and 100 limit 1) ec on true),
s as (select j.*, eps - eps_prev as surprise from j),
w as (select s.*, stddev_samp(surprise) over (partition by symbol order by period_to rows between 4 preceding and 1 preceding) as std4,
             count(surprise) over (partition by symbol order by period_to rows between 4 preceding and 1 preceding) as n_prior,
             lag(period_to, 4) over (partition by symbol order by period_to) as q_minus4 from s)
select symbol, period_to as quarter_end, filing_date, broadcast_date, consolidated, eps, eps_prev, prev_src, surprise, std4, n_prior,
       case when n_prior = 4 and q_minus4 between period_to - 400 and period_to - 340 and std4 is not null and std4 > 0 and surprise is not null then surprise / std4 end as sue,
       case when surprise is null then 'no_prev_eps' when n_prior < 4 or q_minus4 is null or q_minus4 not between period_to - 400 and period_to - 340 then 'history_short' when std4 is null or std4 = 0 then 'std_zero' else 'ok' end as sue_flag
from w"""
KEEP = re.compile(r"(EarningsLossPerShare|EarningsPerShare|^ProfitLossForPeriod$|^ProfitLoss$|^ProfitLossFromContinuingOperations$|^RevenueFromOperations$|^Income$|^OtherIncome$|^ProfitBeforeTax$|^ProfitLossBeforeTax$)")


def enabled(env=None) -> bool:
    return ((os.environ if env is None else env).get("XBRL_FETCH", "on") or "on").strip().lower() != "off"


def ensure_schema(conn) -> None:
    with conn.cursor() as cur:
        for s in DDL:
            cur.execute(s)
        cur.execute(SUE_VIEW)
    conn.commit()


def _d(raw) -> date | None:
    s = str(raw or "").strip()
    for fmt, n in (("%Y-%m-%d", 10), ("%d-%b-%Y", 11), ("%d-%m-%Y", 10)):
        try:
            return datetime.strptime(s[:n], fmt).date()
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------------------------- 1. the filing list
def parse_list(payload) -> tuple[list[dict], int, list]:
    """(filings, records seen, first record's keys). A record without a symbol, a period end or a sequence number is counted in `seen` only."""
    rows = payload if isinstance(payload, list) else (payload.get("data") if isinstance(payload, dict) else None) or []
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        sym = str(r.get("symbol") or "").strip().upper()
        pt = _d(r.get("toDate"))
        seq = str(r.get("seqNumber") or "").strip() or (str(r.get("xbrl") or "").strip()[-60:])
        if not (sym and pt and seq):
            continue
        cons = str(r.get("consolidated") or "").strip().lower()
        out.append({"symbol": sym, "seq": seq, "period_from": _d(r.get("fromDate")), "period_to": pt, "relating_to": str(r.get("relatingTo") or "")[:20], "fy": str(r.get("financialYear") or "")[:20],
                    "consolidated": cons.startswith("consolidated"), "cumulative": str(r.get("cumulative") or "")[:30], "audited": str(r.get("audited") or "")[:30], "filing_date": _d(r.get("filingDate")),
                    "broadcast": str(r.get("broadCastDate") or "")[:30], "xbrl": str(r.get("xbrl") or "").strip(), "isin": str(r.get("isin") or "")[:20], "ind_as": str(r.get("indAs") or "")[:10]})
    return out, len(rows), sorted(rows[0].keys()) if rows and isinstance(rows[0], dict) else []


def write_list(conn, filings: list[dict]) -> dict:
    with conn.cursor() as cur:
        cur.execute("select symbol from symbols")
        known = {r[0] for r in cur.fetchall()}
        w = unk = 0
        for f in filings:
            if f["symbol"] not in known:
                unk += 1                                                            # counted, and STORED: delisted and small names are the survivor-free part (fetched after the current universe)
            cur.execute("""insert into results_filings (symbol, seq_number, period_from, period_to, relating_to, financial_year, consolidated, cumulative, audited, filing_date, broadcast_date, xbrl_url, isin, ind_as)
                           values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (symbol, seq_number) do nothing""",
                        (f["symbol"], f["seq"], f["period_from"], f["period_to"], f["relating_to"], f["fy"], f["consolidated"], f["cumulative"], f["audited"], f["filing_date"], f["broadcast"], f["xbrl"], f["isin"], f["ind_as"]))
            w += cur.rowcount
    conn.commit()
    return {"written": w, "unknown_symbol": unk}


def list_filings(conn, nse, start: date, end: date, sleep: float = 1.0, max_seconds: float | None = None, recent_days: int = 75) -> dict:
    """List the 31-day windows from `start` to `end`. A window already in `results_windows` is skipped unless it ends within `recent_days` of `end` (late filings and restatements), so a restart or a time-boxed
    run resumes where the last one stopped. `max_seconds` bounds one run's listing so the XBRL fetch phase is reached; the rest is listed in the next run."""
    tot = {"windows": 0, "skipped_done": 0, "seen": 0, "parsed": 0, "written": 0, "unknown_symbol": 0, "failed": 0, "time_boxed": 0}
    t0 = time.time()
    with conn.cursor() as cur:
        cur.execute("select win_start from results_windows")
        done = {r[0] for r in cur.fetchall()}
    cur_d = start
    while cur_d <= end:
        w_end = min(cur_d + timedelta(days=30), end)
        nxt = w_end + timedelta(days=1)
        if cur_d in done and w_end < end - timedelta(days=recent_days):
            tot["skipped_done"] += 1
            cur_d = nxt
            continue
        if max_seconds is not None and time.time() - t0 > max_seconds:
            tot["time_boxed"] = 1
            break
        tot["windows"] += 1
        try:
            payload = nse._get_json("/api/corporates-financial-results", {"index": "equities", "period": "Quarterly", "from_date": cur_d.strftime("%d-%m-%Y"), "to_date": w_end.strftime("%d-%m-%Y")})
            fl, seen, keys = parse_list(payload)
            tot["seen"] += seen
            if seen and not fl:
                log.error("XBRL|ERROR %s..%s: %d records, none usable; field names of the first record: %s", cur_d, w_end, seen, keys)
                tot["failed"] += 1
            else:
                tot["parsed"] += len(fl)
                w = write_list(conn, fl)
                tot["written"] += w["written"]
                tot["unknown_symbol"] += w["unknown_symbol"]
                with conn.cursor() as cur:
                    cur.execute("insert into results_windows (win_start, win_end, seen) values (%s,%s,%s) on conflict (win_start) do update set win_end = excluded.win_end, seen = excluded.seen, listed_at = now()", (cur_d, w_end, seen))
                conn.commit()
        except Exception as exc:                                                    # noqa: BLE001
            log.error("XBRL|ERROR list %s..%s: %s", cur_d, w_end, type(exc).__name__)
            tot["failed"] += 1
            try:
                conn.rollback()
            except Exception:                                                       # noqa: BLE001
                pass
        cur_d = nxt
        time.sleep(sleep)
    log.info("XBRL|LIST %s", ";".join(f"{k}={v}" for k, v in tot.items()))
    return tot


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag.rsplit(":", 1)[-1]


def prefix_period(ref: str, raw_ctx: dict):
    """The (start, end) shared by the defined duration contexts whose id starts with the reference's prefix ('OneD' -> 'One...'); the most common pair wins; None if there is none."""
    pre = ref[:-1] if ref.endswith("D") else ref
    if not pre:
        return None
    from collections import Counter
    c = Counter((v[0], v[1]) for k, v in raw_ctx.items() if k and k != ref and k.startswith(pre) and len(k) > len(pre) and k[len(pre)].isupper() and v[0] is not None and v[1] is not None)
    return c.most_common(1)[0][0] if c else None


def parse_xbrl(data: bytes | str, period: tuple | None = None) -> dict:
    """{'facts': [(name, ctx_from, ctx_to, value)], 'names': sorted element names with a contextRef (for the discovery log), 'contexts': n}. Only NON-dimensional DURATION contexts count (a segment figure is
    not the company's EPS); an element that is nil, empty or not a number is skipped. Raises ValueError on XML that does not parse."""
    try:
        root = ET.fromstring(data if isinstance(data, bytes) else data.encode("utf-8"))
    except ET.ParseError as exc:
        raise ValueError(f"xml: {exc}") from exc
    ctx: dict[str, tuple[date, date] | None] = {}
    raw_ctx: dict[str, tuple] = {}
    ctx_el: dict = {}
    ctx_samples: list = []
    names: set[str] = set()
    for el in root.iter():
        if _local(el.tag) != "context":
            continue
        cid = el.get("id")
        ctx_el.setdefault(cid, el)
        sd = ed = None
        dim = False
        dims: list = []
        for ch in el.iter():
            ln = _local(ch.tag)
            if ln in ("explicitMember", "typedMember"):
                dim = True
                dims.append(f"{(ch.get('dimension') or '').rsplit(':', 1)[-1]}={(ch.text or '').strip().rsplit(':', 1)[-1]}")
            elif ln.lower() == "startdate":
                sd = _d((ch.text or "").strip())
            elif ln.lower() == "enddate":
                ed = _d((ch.text or "").strip())
        if sd is None or ed is None or not ctx_samples:
            txt = ET.tostring(el, encoding="unicode")
            if sd is None or ed is None:                                            # the tag names were not the expected ones: take the first two ISO dates found anywhere in the context
                iso = re.findall(r"\d{4}-\d{2}-\d{2}", txt)
                if len(iso) >= 2:
                    sd, ed = _d(iso[0]), _d(iso[1])
            if len(ctx_samples) < 2 and (sd is None or ed is None or not ctx_samples):
                ctx_samples.append(re.sub(r"\s+", " ", txt)[:320])
        ctx[cid] = None if (dim or sd is None or ed is None) else (sd, ed)
        raw_ctx[cid] = (sd, ed, dims)
    facts = []
    eps_raw: list = []
    eps_probe: list = []
    for el in root.iter():
        ref = el.get("contextRef")
        if ref is None:
            continue
        name = _local(el.tag)
        names.add(name)
        if "PerShare" in name and not eps_probe:                                  # discovery: the exact context element of the first EPS fact, and whether the parser knows its id
            el_c = ctx_el.get(ref)
            eps_probe.append({"ref": ref, "in_raw_ctx": ref in raw_ctx, "ctx_ids_total": len(ctx_el), "text": re.sub(r"\s+", " ", ET.tostring(el_c, encoding="unicode"))[:420] if el_c is not None else None})
        if "PerShare" in name and len(eps_raw) < 14:                                # discovery only: how the EPS facts are placed (period and dimensions), values included (public company figures)
            rc = raw_ctx.get(ref) or (None, None, [])
            eps_raw.append((name[:48], ref[:18], str(rc[0]), str(rc[1]), rc[2][:3], (el.text or "").strip()[:12]))
        if not KEEP.search(name):
            continue
        if ref not in ctx:                                                          # NSE files reference OneD / FourD without defining them: take the period from the file's own defined duration contexts that share the prefix
            per = prefix_period(ref, raw_ctx)                                        # (OneOperatingExpenses01D ... -> 'One'); a ref whose prefix has no dated context is skipped, never guessed
            if per is None and ref == "OneD" and period and period[0] and period[1] and 80 <= (period[1] - period[0]).days <= 100:
                per = (period[0], period[1])                                         # some files (Feb 2021 ones) define NO context at all: OneD is the filing's own quarter (the listing's fromDate..toDate); FourD stays undated and is skipped
            if per is None:
                continue
            ctx[ref] = per
        if ctx.get(ref) is None:
            continue
        txt = (el.text or "").strip().replace(",", "")
        if not txt or el.get("{http://www.w3.org/2001/XMLSchema-instance}nil") == "true":
            continue
        try:
            v = float(txt)
        except ValueError:
            continue
        sd, ed = ctx[ref]
        facts.append((name, sd, ed, v))
    refs: dict = {}
    for el in root.iter():
        r_ = el.get("contextRef")
        nm = _local(el.tag)
        if r_ is not None and nm.startswith("Basic") and "PerShare" in nm and (el.text or "").strip():
            refs.setdefault(nm.replace("EarningsLossPerShare", "ELPS").replace("EarningsPerShare", "EPS")[:44], {})[r_[:14]] = (el.text or "").strip()[:10]
    eps_probe.append({"basic_eps_by_ref": refs})
    raw = data if isinstance(data, bytes) else data.encode("utf-8")
    ix = raw.find(b'id="OneD"')
    if ix < 0:
        ix = raw.find(b"id='OneD'")
    eps_probe.append({"id_OneD_at": ix, "around": re.sub(r"\s+", " ", raw[max(0, ix - 120):ix + 420].decode("utf-8", "replace")) if ix >= 0 else None,
                      "tags": sorted({_local(e.tag) for e in root.iter()} & {"context", "period", "startDate", "endDate", "instant", "entity", "scenario"}), "root": _local(root.tag), "n_elements": sum(1 for _ in root.iter())})
    return {"facts": facts, "names": sorted(names), "contexts": len(ctx), "eps_raw": eps_raw, "ctx_samples": ctx_samples, "ctx_ids": sorted(k for k in raw_ctx if k)[:8], "eps_probe": eps_probe}


def url_of(x: str) -> str | None:
    """The archive URL of a filing. Only NSE hosts are fetched (the value comes from an API response, so it is data, not an instruction); a `.nseindia.in` host is read from the `.nseindia.com` archive first
    (the host the 17 Dec probe proved reachable) and `alt_url` gives the original as a fallback."""
    from urllib.parse import urlparse
    x = (x or "").strip()
    if not x or x in ("-", "NA", "null"):
        return None
    if x.startswith("http"):
        host = (urlparse(x).hostname or "").lower()
        if not (host.endswith(".nseindia.com") or host.endswith(".nseindia.in")):
            return None
        return x.replace(".nseindia.in", ".nseindia.com", 1) if host.endswith(".nseindia.in") else x
    return ARC + (x if x.startswith("/") else "/" + x)


def alt_url(raw: str) -> str | None:
    x = (raw or "").strip()
    return x if x.startswith("http") and ".nseindia.in" in x.split("/")[2].lower() else None


# ---------------------------------------------------------------------------------------------- 3. the fetch loop
PENDING = """select f.symbol, f.seq_number, f.xbrl_url, f.period_from, f.period_to from results_filings f
             where f.fetch_status is null and f.xbrl_url is not null and f.xbrl_url not in ('', '-')
               and (f.consolidated or not exists (select 1 from results_filings c where c.symbol = f.symbol and c.period_to = f.period_to and c.consolidated and c.xbrl_url is not null and c.xbrl_url not in ('', '-')))
             order by (exists (select 1 from symbols k where k.symbol = f.symbol)) desc, f.consolidated desc, f.period_to desc, f.symbol limit %s"""


SLIM_NAMES = ("BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", "BasicEarningsPerShareAfterExtraordinaryItems", "BasicEarningsLossPerShareFromContinuingOperations", "BasicEarningsPerShareBeforeExtraordinaryItems")   # preference order


def slim(facts: list) -> list:
    """What the SUE needs and no more (the free database plan holds 500 MB): ONE basic EPS per quarter-length context (80-100 days), the most inclusive name first (SLIM_NAMES order); diluted, the year,
    half-year and nine-month figures, profit and revenue are not stored. Stored per context: the quarter, and the year-earlier comparative whenever the file dates it."""
    best: dict = {}
    for f in facts:
        if f[0] in SLIM_NAMES and 80 <= (f[2] - f[1]).days <= 100:
            k = (f[1], f[2])
            if k not in best or SLIM_NAMES.index(f[0]) < SLIM_NAMES.index(best[k][0]):
                best[k] = f
    return list(best.values())


def compact_eps(conn) -> int:
    """One-time clean-up of rows stored before the one-fact-per-quarter rule: keep the preferred name per (filing, quarter), delete the rest. Idempotent."""
    with conn.cursor() as cur:
        cur.execute("""delete from results_eps where ctid in (
                         select ctid from (select ctid, fact, row_number() over (partition by symbol, seq_number, ctx_from, ctx_to order by coalesce(array_position(%s::text[], fact), 99)) rn from results_eps) t
                         where rn > 1 or fact <> all(%s::text[]))""", (list(SLIM_NAMES), list(SLIM_NAMES)))
        n = cur.rowcount
    conn.commit()
    return n


def record_db_size(conn) -> dict:
    """The database size once per day (latest value of the day wins) with the five biggest tables, in `db_size_log`; warns at XBRL_WARN_DB_MB (425) and raises DBSIZE|ALERT at 450 MB (the free plan holds 500)."""
    with conn.cursor() as cur:
        cur.execute("create table if not exists db_size_log (day date primary key, mb numeric not null, top jsonb, eps_rows bigint, filings bigint, bhav_rows bigint, recorded_at timestamptz not null default now())")
        cur.execute("alter table db_size_log enable row level security")
        cur.execute("select pg_database_size(current_database()) / 1048576.0")
        mb = float(cur.fetchone()[0])
        cur.execute("""select jsonb_object_agg(relname, mb) from (select c.relname, round((pg_total_relation_size(c.oid) / 1048576.0)::numeric, 1) mb from pg_class c join pg_namespace n on n.oid = c.relnamespace
                       where c.relkind = 'r' and n.nspname = current_schema() order by 2 desc limit 5) t""")
        top = cur.fetchone()[0]
        cnt = []
        for t in ("results_eps", "results_filings", "bhav_px"):
            try:
                cur.execute(f"select count(*) from {t}")
                cnt.append(cur.fetchone()[0])
            except Exception:                                                       # noqa: BLE001
                conn.rollback(); cnt.append(None)
        cur.execute("""insert into db_size_log (day, mb, top, eps_rows, filings, bhav_rows) values ((now() at time zone 'Asia/Kolkata')::date, %s, %s::jsonb, %s, %s, %s)
                       on conflict (day) do update set mb = excluded.mb, top = excluded.top, eps_rows = excluded.eps_rows, filings = excluded.filings, bhav_rows = excluded.bhav_rows, recorded_at = now()""",
                    (round(mb, 1), json.dumps(top or {}), cnt[0], cnt[1], cnt[2]))
    conn.commit()
    warn, alert = float(os.environ.get("XBRL_WARN_DB_MB", "425") or 0), float(os.environ.get("XBRL_ALERT_DB_MB", "450") or 0)
    lvl = "ALERT" if alert and mb >= alert else ("WARN" if warn and mb >= warn else "OK")
    (log.error if lvl == "ALERT" else log.warning if lvl == "WARN" else log.info)("DBSIZE|%s %.0f MB of the 500 MB free plan; top=%s", lvl, mb, top)
    return {"mb": round(mb, 1), "level": lvl}


def store_facts(conn, symbol: str, seq: str, facts: list) -> int:
    n = 0
    with conn.cursor() as cur:
        for name, sd, ed, v in facts:
            cur.execute("insert into results_eps (symbol, seq_number, fact, ctx_from, ctx_to, value) values (%s,%s,%s,%s,%s,%s) on conflict do nothing", (symbol, seq, name, sd, ed, v))
            n += cur.rowcount
    return n


def mark(conn, symbol: str, seq: str, status: str) -> None:
    with conn.cursor() as cur:
        cur.execute("update results_filings set fetch_status=%s, fetched_at=now() where symbol=%s and seq_number=%s", (status, symbol, seq))
    conn.commit()


class _Gate:
    """One shared request-spacing gate for every fetch worker: request STARTS are at least `gap` seconds apart (XBRL_MAX_RPS caps the combined rate, whatever the worker count)."""

    def __init__(self, gap: float):
        self.gap, self.lock, self.next = max(0.0, gap), threading.Lock(), 0.0

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next)
            self.next = t + self.gap
        if t > now:
            time.sleep(t - now)


def _fetch_one(item, session, gate, ctl, sleep):
    """One filing, in a worker thread: the HTTP fetch and the in-memory parse ONLY (no database access). Returns (symbol, seq, status, facts); a status of retry / throttled / skipped means 'leave it pending'."""
    sym, seq, raw, pfrom, pto = item
    if ctl["stop"].is_set():
        return sym, seq, "skipped", None
    url = url_of(raw)
    if url is None:
        return sym, seq, "no_url", None
    try:
        gate.wait()
        r = session.get(url, timeout=30)
        if r.status_code == 404 and alt_url(raw):
            gate.wait()
            r = session.get(alt_url(raw), timeout=30)
    except Exception as exc:                                                        # noqa: BLE001
        with ctl["lock"]:
            ctl["bad"] += 1
            bad = ctl["bad"]
        log.error("XBRL|ERROR fetch %s %s: %s", sym, seq, type(exc).__name__)
        if bad >= 8:
            ctl["why"] = "8 consecutive network errors"
            ctl["stop"].set()
        time.sleep(sleep)
        return sym, seq, "retry", None
    if r.status_code in (403, 429):
        with ctl["lock"]:
            ctl["bad"] += 1
            bad = ctl["bad"]
        if bad >= 8:
            ctl["why"] = f"8 consecutive {r.status_code}"
            ctl["stop"].set()
        time.sleep(max(sleep, 2.0) * min(bad, 5))
        return sym, seq, "throttled", None
    with ctl["lock"]:
        ctl["bad"] = 0
    if r.status_code == 404:
        return sym, seq, "http_404", None
    if r.status_code != 200:
        return sym, seq, f"http_{r.status_code}", None
    try:
        p = parse_xbrl(r.content, (pfrom, pto))
    except ValueError:
        return sym, seq, "bad_xml", None
    facts = slim(p["facts"])
    if not [f for f in facts if "PerShare" in f[0]]:
        return sym, seq, "no_eps", None
    time.sleep(sleep)
    return sym, seq, "ok", facts


def _db_mb(conn) -> float:
    with conn.cursor() as cur:
        cur.execute("select pg_database_size(current_database()) / 1048576.0")
        v = float(cur.fetchone()[0])
    conn.commit()
    return v


def _fetch_parallel(conn, session, todo: list, workers: int, workers_rest: int, sleep: float, st: dict) -> list:
    """Owner-approved (18 Dec 2026): 2-3 parallel fetch workers, universe first. Workers fetch and parse; THIS thread does every database write. Conditions: the combined request rate stays under XBRL_MAX_RPS (default 2.0 a second);
    the 533-name universe is fetched before the other symbols (the queue order of PENDING; `workers_rest` workers for the rest); the database size is read every chunk, and above XBRL_PARALLEL_MAX_DB_MB (440) the run drops to
    the single sequential worker (and XBRL_MAX_DB_MB 450 stops fetching altogether). Returns the items still to do sequentially (empty unless the size pause fired)."""
    try:
        gap = 1.0 / max(0.1, float(os.environ.get("XBRL_MAX_RPS", "2.0") or 2.0))
    except ValueError:
        gap = 0.5
    pause_mb = float(os.environ.get("XBRL_PARALLEL_MAX_DB_MB", "440") or 0)
    with conn.cursor() as cur:
        cur.execute("select symbol from symbols")
        uni = {r[0] for r in cur.fetchall()}
    conn.commit()
    gate = _Gate(gap)
    ctl = {"stop": threading.Event(), "lock": threading.Lock(), "bad": 0, "why": None}
    chunk, i, n_uni = 120, 0, sum(1 for t in todo if t[0] in uni)
    log.info("XBRL|PARALLEL start: %d to do (%d in the universe), workers %d (universe) / %d (rest), at most %.1f requests a second", len(todo), n_uni, workers, workers_rest, 1.0 / gap if gap else 0)
    while i < len(todo):
        w = workers if i < n_uni else workers_rest
        part = todo[i:i + chunk] if i >= n_uni or i + chunk <= n_uni else todo[i:n_uni]
        if w <= 1:
            return todo[i:]                                                         # the rest runs through the sequential loop at its normal rate
        if pause_mb and _db_mb(conn) > pause_mb:
            log.error("XBRL|PARALLEL|PAUSED database over XBRL_PARALLEL_MAX_DB_MB=%.0f: the remaining %d filings run at the normal single-worker rate", pause_mb, len(todo) - i)
            st["parallel_paused"] = True
            return todo[i:]
        with ThreadPoolExecutor(max_workers=w) as ex:
            results = list(ex.map(lambda it: _fetch_one(it, session, gate, ctl, sleep), part))
        for sym, seq, status, facts in results:
            if status in ("retry", "throttled", "skipped"):
                continue
            if status == "ok":
                st["facts"] += store_facts(conn, sym, seq, facts)
                st["ok"] += 1
            elif status == "no_eps":
                st["no_eps"] += 1
            elif status == "bad_xml":
                st["bad_xml"] += 1
            elif status.startswith("http_"):
                st["http_other"] += 1
            mark(conn, sym, seq, status)
        i += len(part)
        if ctl["stop"].is_set():
            st["stopped"] = ctl["why"] or "stopped"
            return []
    return []


def fetch_pending(conn, session, max_requests: int | None = None, sleep: float | None = None, workers: int | None = None) -> dict:
    max_requests = int(os.environ.get("XBRL_MAX_REQUESTS", "2500")) if max_requests is None else max_requests
    sleep = float(os.environ.get("XBRL_SLEEP", "0.4")) if sleep is None else sleep
    with conn.cursor() as cur:
        cur.execute(PENDING, (max_requests,))
        todo = cur.fetchall()
    st = {"todo": len(todo), "ok": 0, "no_eps": 0, "http_other": 0, "bad_xml": 0, "facts": 0, "stopped": None}
    workers = int(os.environ.get("XBRL_WORKERS", "3") or 1) if workers is None else workers
    if workers > 1 and todo:
        rest = int(os.environ.get("XBRL_WORKERS_REST", str(workers)) or workers)
        todo = _fetch_parallel(conn, session, todo, min(workers, 4), min(rest, 4), sleep, st)
    streak = 0
    shown = 0
    for sym, seq, raw, pfrom, pto in todo:
        url = url_of(raw)
        if url is None:
            mark(conn, sym, seq, "no_url")
            continue
        try:
            r = session.get(url, timeout=30)
            if r.status_code == 404 and alt_url(raw):                               # the .com archive does not hold it: try the host the API named
                r = session.get(alt_url(raw), timeout=30)
        except Exception as exc:                                                    # noqa: BLE001
            streak += 1
            log.error("XBRL|ERROR fetch %s %s: %s", sym, seq, type(exc).__name__)
            if streak >= 8:
                st["stopped"] = "8 consecutive network errors"
                break
            time.sleep(sleep)
            continue
        if r.status_code in (403, 429):
            streak += 1
            if streak >= 8:
                st["stopped"] = f"8 consecutive {r.status_code}"
                break
            time.sleep(max(sleep, 2.0) * streak)
            continue
        streak = 0
        if r.status_code == 404:
            mark(conn, sym, seq, "http_404")
            st["http_other"] += 1
        elif r.status_code != 200:
            mark(conn, sym, seq, f"http_{r.status_code}")
            st["http_other"] += 1
        else:
            try:
                p = parse_xbrl(r.content, (pfrom, pto))
            except ValueError:
                mark(conn, sym, seq, "bad_xml")
                st["bad_xml"] += 1
                if st["bad_xml"] <= 3:
                    log.error("XBRL|ERROR bad xml %s %s (first bytes: %r)", sym, seq, r.content[:60])
            else:
                if shown < 6 or (not p["facts"] and shown < 14):                    # discovery: what the first files contain, and the first files from which nothing was kept
                    shown += 1
                    log.info("XBRL|DISCOVERY %s %s url=%s bytes=%d contexts=%d facts_kept=%d eps_facts=%s", sym, seq, url[:90], len(r.content), p["contexts"], len(p["facts"]), p["eps_raw"][:10])
                    log.info("XBRL|DISCOVERY|PROBE %s %s %s", sym, seq, p["eps_probe"])
                    if p["ctx_samples"]:
                        log.info("XBRL|DISCOVERY|CTX %s %s ids=%s sample=%s", sym, seq, p["ctx_ids"], p["ctx_samples"])
                p["facts"] = slim(p["facts"])
                eps = [f for f in p["facts"] if "PerShare" in f[0]]
                if not eps:
                    mark(conn, sym, seq, "no_eps")
                    st["no_eps"] += 1
                else:
                    st["facts"] += store_facts(conn, sym, seq, p["facts"])
                    mark(conn, sym, seq, "ok")
                    st["ok"] += 1
        time.sleep(sleep)
    conn.commit()
    log.info("XBRL|SUMMARY %s", ";".join(f"{k}={v}" for k, v in st.items()))
    return st


def coverage(conn) -> dict:
    with conn.cursor() as cur:
        cur.execute("select count(*), count(*) filter (where fetch_status='ok'), count(*) filter (where fetch_status is null), count(distinct symbol) filter (where fetch_status='ok') from results_filings")
        a = cur.fetchone()
    return {"filings": a[0], "parsed_ok": a[1], "pending": a[2], "symbols_ok": a[3]}


def sue_coverage(conn) -> dict:
    """The SUE coverage gate. Owner order R-115 (21 Dec 2026, item 1, option (a)): the denominator is the SUE-ELIGIBLE symbol-quarters, i.e. quarters that can carry a SUE at all (the symbol has at least eight
    quarter-length periods up to and including that quarter: current EPS, the EPS four quarters earlier, and four earlier surprises for the standard deviation). Interim gate 50 %, final 80 %, taken on the LOWER of
    the all-symbol and the current-universe percentage; the old listed-quarter percentages stay in the line as `pct_all_listed` / `pct_universe_listed`. `listing_complete` is true when the listing ledger spans
    XBRL_BACK_FROM..today. `listing_thin` is true when fewer than 1,500 filings in the last 365 days were listed (a normal year holds about 14,000): the listing source then returns almost nothing for recent
    windows (seen 21 Dec: nothing usable after about 20 Apr 2025) and recent quarters cannot carry a SUE however long the fetch runs."""
    with conn.cursor() as cur:
        cur.execute("""with q as (select distinct symbol, period_to from results_filings where period_to - period_from between 80 and 100),
                            r as (select symbol, period_to, row_number() over (partition by symbol order by period_to) rn from q)
                       select count(*), count(*) filter (where k.symbol is not null), count(*) filter (where r.rn >= 9), count(*) filter (where r.rn >= 9 and k.symbol is not null)
                       from r left join symbols k on k.symbol = r.symbol""")
        n_all, n_uni, e_all, e_uni = cur.fetchone()
        cur.execute("select count(*), count(*) filter (where sue_flag = 'ok'), count(*) filter (where eps is not null) from sue_quarterly")
        n_q, n_sue, n_eps = cur.fetchone()
        cur.execute("""select count(*) filter (where k.symbol is not null) from sue_quarterly s left join symbols k on k.symbol = s.symbol where s.sue_flag = 'ok'""")
        n_sue_uni = cur.fetchone()[0]
        cur.execute("select min(win_start), max(win_end), count(*) from results_windows")
        w0, w1, nw = cur.fetchone()
        cur.execute("select max(filing_date), count(*) filter (where filing_date >= current_date - 365) from results_filings")
        last_filing, n_recent = cur.fetchone()
    back = _d(os.environ.get("XBRL_BACK_FROM", "2018-01-01"))
    complete = bool(w0 and w1 and w0 <= back + timedelta(days=31) and w1 >= date.today() - timedelta(days=31))
    thin = bool((n_recent or 0) < 1500)
    pct_all_l = round(100.0 * n_sue / n_all, 1) if n_all else 0.0
    pct_uni_l = round(100.0 * n_sue_uni / n_uni, 1) if n_uni else 0.0
    pct_all = round(100.0 * n_sue / e_all, 1) if e_all else 0.0
    pct_uni = round(100.0 * n_sue_uni / e_uni, 1) if e_uni else 0.0
    gate = None if not complete else ("final_80" if min(pct_all, pct_uni) >= 80 else "interim_50" if min(pct_all, pct_uni) >= 50 else "below_50")
    out = {"gate_basis": "sue_eligible_quarters", "eligible_symbol_quarters": e_all, "eligible_universe": e_uni, "listed_symbol_quarters": n_all, "listed_universe": n_uni, "with_eps": n_eps,
           "with_sue": n_sue, "with_sue_universe": n_sue_uni, "pct_all": pct_all, "pct_universe": pct_uni, "pct_all_listed": pct_all_l, "pct_universe_listed": pct_uni_l,
           "listing_complete": complete, "listing_span": f"{w0}..{w1}", "latest_filing": str(last_filing), "filings_last_365d": n_recent, "listing_thin": thin, "gate": gate}
    if thin:
        log.error("SUE|LISTING_THIN only %s filings listed in the last 365 days (latest filing %s): the NSE results listing returns almost nothing for recent windows; recent quarters cannot carry a SUE", n_recent, last_filing)
    log.info("SUE|COVERAGE %s", json.dumps(out, default=str, separators=(",", ":")))
    return out


def run_job() -> dict:
    if not enabled():
        return {"skipped": "XBRL_FETCH=off"}
    if not _lock.acquire(blocking=False):
        return {"skipped": "already running"}
    try:
        import ingest
        from nse_client import NSEClient
        conn = ingest.connect()
        try:
            ensure_schema(conn)
            n_c = compact_eps(conn)
            if n_c:
                log.info("XBRL|COMPACT %d surplus EPS rows deleted (one basic fact per quarter is kept)", n_c)
            record_db_size(conn)
            cap_mb = float(os.environ.get("XBRL_MAX_DB_MB", "450") or 0)
            with conn.cursor() as cur:
                cur.execute("select pg_database_size(current_database()) / 1048576.0")
                size_mb = float(cur.fetchone()[0])
            if cap_mb > 0 and size_mb > cap_mb:
                log.error("XBRL|ERROR storage guard: database %.0f MB is over XBRL_MAX_DB_MB=%.0f (the free plan holds 500 MB); nothing fetched", size_mb, cap_mb)
                return {"stopped": "storage guard", "db_mb": round(size_mb)}
            with conn.cursor() as cur:                                              # a parser change re-queues the filings the OLD parser could not read (marked no_eps)
                cur.execute("create table if not exists results_meta (k text primary key, v text)")
                cur.execute("alter table results_meta enable row level security")
                cur.execute("select v from results_meta where k = 'parser_version'")
                got = cur.fetchone()
                if not got or got[0] != PARSER_VERSION:
                    cur.execute("update results_filings set fetch_status = null where fetch_status = 'no_eps'")
                    log.info("XBRL|RESET parser version %s: %d no_eps filings queued again", PARSER_VERSION, cur.rowcount)
                    cur.execute("insert into results_meta (k, v) values ('parser_version', %s) on conflict (k) do update set v = excluded.v", (PARSER_VERSION,))
                conn.commit()
            with conn.cursor() as cur:                                              # nothing has ever parsed: the 'no_eps' marks come from a parser that did not work yet, so they are retried
                cur.execute("select exists (select 1 from results_eps limit 1)")
                if not cur.fetchone()[0]:
                    cur.execute("update results_filings set fetch_status = null where fetch_status = 'no_eps'")
                    if cur.rowcount:
                        log.info("XBRL|RESET %d filings marked no_eps while no EPS fact had ever been stored are queued again", cur.rowcount)
                conn.commit()
            cli = NSEClient()
            start = _d(os.environ.get("XBRL_BACK_FROM", "2018-01-01"))
            import results_integrated as RI                                         # known issue 62: with XBRL_INTEGRATED=on the old lister stops at 2025-03-26 and the Integrated Filing lister takes over (off / probe: unchanged)
            integ = RI.mode() == "on"
            list_filings(conn, cli, start, (date(2025, 3, 26) if integ else date.today()), max_seconds=float(os.environ.get("XBRL_LIST_SECONDS", "300") or 300))
            if integ:
                RI.list_filings_integrated(conn, cli, _d(os.environ.get("XBRL_INTEGRATED_FROM", "2025-03-27")) or date(2025, 3, 27), date.today(), max_seconds=float(os.environ.get("XBRL_LIST_SECONDS", "300") or 300))
            fetch_pending(conn, cli.session)
            c = coverage(conn)
            log.info("XBRL|COVERAGE %s", ";".join(f"{k}={v}" for k, v in c.items()))
            try:
                c["sue"] = sue_coverage(conn)
            except Exception as exc:                                                # noqa: BLE001
                conn.rollback()
                log.error("XBRL|ERROR sue coverage: %s: %s", type(exc).__name__, str(exc)[:160])
            return c
        finally:
            conn.close()
    finally:
        _lock.release()


def schedule(scheduler, guarded, ist) -> None:
    if not enabled():
        log.info("results_xbrl not scheduled (XBRL_FETCH=off)")
        return
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.date import DateTrigger
    scheduler.add_job(guarded, DateTrigger(run_date=datetime.now(ist) + timedelta(minutes=10), timezone=ist), args=["results_xbrl", run_job], id="results_xbrl_once", replace_existing=True, misfire_grace_time=600)
    slots = [s.strip() for s in os.environ.get("XBRL_SLOTS", "21:45,22:45,23:45,0:45,1:45,2:45").split(",") if s.strip()]
    for s in slots:
        h, m = s.split(":")
        scheduler.add_job(guarded, CronTrigger(hour=int(h), minute=int(m), timezone=ist), args=["results_xbrl", run_job], id=f"results_xbrl_{h}_{m}", replace_existing=True, misfire_grace_time=600)
    log.info("Scheduled results_xbrl (XBRL_FETCH=on): once at start + daily %s IST", ", ".join(slots))
