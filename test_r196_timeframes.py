"""R-196 tests: the 1-hour / 4-hour timeframe study job (bar building, time-of-day volume, quarter requests, the simulation, the 5-day cap, the runner end to end,
off by default). Everything runs under main(): the runner's spawned workers re-import this file and must not re-run the tests."""
import os, sys
from datetime import date, datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, pandas as pd
import r196_timeframes as R

P = F = 0


def check(name, ok, detail=""):
    global P, F
    P += bool(ok); F += (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"   [{detail}]"), flush=True)


def synthetic_hourly(symbol="TITAN", since="2024-01-01"):
    path_csv = "/home/claude/csv_clean/q2_ohlcv.csv"
    if not os.path.exists(path_csv):
        return None
    d = pd.read_csv(path_csv)
    d = d[(d.symbol == symbol) & (d.trade_date >= since)].sort_values("trade_date")
    rng = np.random.default_rng(1); hourly = []
    w = np.array([0.25, 0.14, 0.11, 0.10, 0.11, 0.13, 0.16])
    for _, r in d.iterrows():
        o, h, l, c, v = r.adj_open, r.adj_high, r.adj_low, r.adj_close, r.volume
        path = np.concatenate([[o], np.sort(rng.uniform(l, h, 6)) if c > o else -np.sort(-rng.uniform(l, h, 6)), [c]])
        for j in range(7):
            a, bq = path[j], path[j + 1]
            ts = datetime.fromisoformat(r.trade_date) + timedelta(hours=9, minutes=15) + timedelta(hours=j)
            hourly.append((ts, a, max(a, bq, h if j == 2 else a), min(a, bq, l if j == 4 else a), bq, v * w[j]))
    return hourly


def main():
    q = list(R.quarters(date(2022, 1, 1), date(2022, 7, 15)))
    check("quarters: Jan-Mar, Apr-Jun, Jul 1-15 (one Upstox request each)", q == [(date(2022, 1, 1), date(2022, 3, 31)), (date(2022, 4, 1), date(2022, 6, 30)), (date(2022, 7, 1), date(2022, 7, 15))], str(q))
    ph = R.parse_hourly({"data": {"candles": [["2024-01-02T15:15:00+05:30", 1, 2, 0.5, 1.5, 50, 0], ["2024-01-02T09:15:00+05:30", 1, 2, 0.5, 1.5, 100, 0], ["2024-01-02T08:00:00+05:30", 1, 2, 0.5, 1.5, 9, 0]]}})
    check("parse: sorted, outside 09:15-15:30 dropped", len(ph) == 2 and ph[0][0].hour == 9 and ph[1][0].hour == 15, str(ph))
    day = [(datetime(2024, 1, 2, 9, 15) + timedelta(hours=j), 100 + j, 101 + j, 99 + j, 100.5 + j, 10.0 * (j + 1)) for j in range(7)]
    b4 = R.bars(day, "4h")
    check("4h: two bars per session - 09:15-13:15 (4 hourly bars) and 13:15-15:30 (3)", len(b4) == 2 and b4.iloc[0].volume == 10 + 20 + 30 + 40 and b4.iloc[1].volume == 50 + 60 + 70
          and b4.iloc[0].open == 100 and b4.iloc[0].close == 103.5 and b4.iloc[1].high == 107 and b4.iloc[1].low == 103, str(b4[["open", "high", "low", "close", "volume"]].values.tolist()))
    check("1h: slots 0..6 within the session", R.bars(day, "1h").slot.tolist() == list(range(7)))
    many = [(datetime(2024, 1, 1, 9, 15) + timedelta(days=dd, hours=j), 100, 101, 99, 100, 1000.0 * (3 if j == 0 else 1)) for dd in range(30) for j in range(7)]
    adj = R.tod_volume(R.bars(many, "1h"))
    check("time-of-day volume: the opening hour (3x the others every day) normalises to the same level as midday", abs(adj.iloc[-7] - adj.iloc[-4]) < 1e-6 and abs(adj.iloc[-7] - 1e6) < 1e-6, str((adj.iloc[-7], adj.iloc[-4])))
    check("time-of-day volume: point in time - the first sessions (fewer than 5 earlier same-slot bars) are blank", adj.iloc[:35].isna().all())
    hourly = synthetic_hourly()
    if hourly is None:
        print("  (skipped: no local price copy)")
    else:
        for tf in ("1h", "4h"):
            rows = R.simulate("TITAN", hourly, tf)
            check(f"simulate {tf}: runs on 3 years of hourly bars, rows well formed, never held past 5 days ({R.TF[tf]['H']} bars)",
                  len(rows) > 0 and all(len(x) == 9 and x[1] == tf and x[7] <= R.TF[tf]["H"] for x in rows), str(rows[:2]))
        import json as _j, logging as _lg

        class _Resp:
            def __init__(self, code, text): self.status_code, self.text = code, text

        def _get(url, headers):
            assert headers["Authorization"] == "Bearer secret"
            to, frm = url.rsplit("/", 2)[-2], url.rsplit("/", 2)[-1]
            cs = [[x[0].isoformat() + "+05:30", x[1], x[2], x[3], x[4], x[5], 0] for x in hourly if frm <= x[0].date().isoformat() <= to]
            return _Resp(200, _j.dumps({"data": {"candles": cs[::-1]}}))
        recs = []

        class _H(_lg.Handler):
            def emit(self, rec): recs.append(rec.getMessage())
        lg = _lg.getLogger("r196_timeframes"); lg.addHandler(_H()); lg.setLevel(_lg.INFO)
        tot = R.runner({"UPSTOX_ANALYTICS_TOKEN": "secret", "R196_SLEEP": "0", "R196_WORKERS": "2"}, get=_get, keys={"TITAN": "NSE_EQ|INE280A01028"}, syms=["TITAN", "NOKEY"], end=date(2026, 12, 16))
        ntr = sum(len(_j.loads(m.split("|", 2)[2])) for m in recs if m.startswith("R196|T|"))
        check("runner end to end (fake Upstox, 2 spawned workers): 20 quarterly requests 2022-2026, the symbol without a key skipped, every trade logged, summary returned",
              tot["requests"] == 20 and tot["ok"] == 20 and tot["no_key"] == 1 and tot["symbols"] == 1 and tot["trades"] == ntr and ntr > 0 and tot["errors"] == 0
              and any(m.startswith("R196|SUMMARY|") for m in recs), str(tot))
        check("runner: no token -> stops at once", R.runner({}, get=_get, keys={}, syms=["TITAN"])["stopped"] == "no_token")
    check("job off unless R196_TF_STUDY=on", not R.enabled({}) and R.enabled({"R196_TF_STUDY": "on"}))
    check("symbol file: today's liquid universe", 250 <= sum(1 for _ in open(R.FILE)) - 1 <= 300)
    print(f"{P} passed, {F} failed")
    sys.exit(1 if F else 0)


if __name__ == "__main__":
    main()
