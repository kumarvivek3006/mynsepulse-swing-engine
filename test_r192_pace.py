"""R-192 tests: the base breakout volume-pace fill (watchlist_flow.bb_pace_fill) and the one-off 15-minute validation job (r192_pace_replay.walk / load / run)."""
import os, sys
from datetime import date, datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["SURGE_SETUP_FIX"] = "SW_BASE_BREAKOUT"
import surge_l12 as L12
import r192_pace_replay as RP
from surge_setup_v2 import watchlist_flow as WF
IST = timezone(timedelta(hours=5, minutes=30))
P = F = 0
def check(name, ok, detail=""):
    global P, F
    P += bool(ok); F += (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"   [{detail}]"))
at = lambda h, m: datetime(2026, 12, 28, h, m, tzinfo=IST)
print("bb_pace_fill")
fr = L12.day_fraction(at(11, 15))
check("price under the buy-stop: no fill", WF.bb_pace_fill(99.0, 100.0, 1e6, 1e5, at(11, 15))[0] is None)
check("price over the chase limit: no fill", WF.bb_pace_fill(103.5, 100.0, 1e6, 1e5, at(11, 15)) == (None, "above_chase_limit"))
check("before 10 % of a day's volume is due: too early", WF.bb_pace_fill(100.5, 100.0, 1e6, 1e5, at(9, 20))[1] == "too_early_for_volume_read")
check("pace below 1.4x: waits, reason names the pace", WF.bb_pace_fill(100.5, 100.0, 1.3 * 1e5 * fr, 1e5, at(11, 15))[1].startswith("volume_pace_1.30x"), str(WF.bb_pace_fill(100.5, 100.0, 1.3 * 1e5 * fr, 1e5, at(11, 15))))
check("pace at 1.5x with the price in range: fill at the price", WF.bb_pace_fill(100.5, 100.0, 1.5 * 1e5 * fr, 1e5, at(11, 15)) == (100.5, "volume_pace"))
check("no average volume stored: no fill (never guessed)", WF.bb_pace_fill(100.5, 100.0, 1e6, None, at(11, 15))[1] == "volume_unavailable")
print("validation walk")
frac_at = lambda mnt: L12.day_fraction(datetime(2000, 1, 3, mnt // 60, mnt % 60))
txt = "sid,symbol,signal_date,day,n,entry,stop,day_high,day_volume,avg50\n1,X,2024-01-01,2024-01-02,1,100,95,102,2000,1000\n1,X,2024-01-01,2024-01-03,2,100,95,102,5000,1000\n"
sig = RP.load(txt)[1]
t = [555 + 15 * i for i in range(25)]
def sess(h_at=None, c_at=None, vol_each=80.0, scale=1.0, o0=99.0):
    h = [99.5 * scale] * 25; c = [99.0 * scale] * 25
    if h_at is not None:
        for i in range(h_at, 25): h[i] = 102 * scale
    if c_at is not None:
        for i in range(c_at, 25): c[i] = 101 * scale
    return {"t": t, "o": [o0 * scale] + [99.0 * scale] * 24, "h": h, "l": [98.0 * scale] * 25, "c": c, "v": [vol_each] * 25}
r = RP.walk(sig, {date(2024, 1, 2): sess(h_at=4, c_at=4, vol_each=80.0), date(2024, 1, 3): sess(h_at=2, c_at=2, vol_each=200.0)}, 1.4, L12.MIN_FRAC, frac_at)
check("day 1 crosses at bar 4 on a flat 2x-volume day: pace 400 / (1000 x the 10:30 fraction) >= 1.4 -> fill at that bar's close (101, minute 630)",
      r["result"] == "fill" and r["n"] == 1 and r["min"] == 630 and r["price"] == 101.0 and r["pace"] >= 1.4, str(r))
check("plain fill = the first bar whose high reaches the buy-stop (day 1, bar 4)", r.get("plain_n") == 1 and r.get("plain_min") == t[4] and abs(r.get("plain_price") - 100.0) < 1e-6, str(r))
sig2 = RP.load(txt.replace("2024-01-02,1,100,95,102,2000", "2024-01-02,1,100,95,99.5,2000"))[1]      # a day that never reaches the buy-stop (its high 99.5)
r2 = RP.walk(sig2, {date(2024, 1, 2): sess(), date(2024, 1, 3): sess(h_at=2, c_at=2, vol_each=200.0)}, 1.4, L12.MIN_FRAC, frac_at)
check("no cross on day 1; day 2 crosses on 5x volume: fill on day 2 at the bar close, pace >= 1.4", r2["result"] == "fill" and r2["n"] == 2 and r2["price"] == 101.0 and r2["pace"] >= 1.4, str(r2))
r3 = RP.walk(sig2, {date(2024, 1, 2): sess(scale=2.0), date(2024, 1, 3): sess(h_at=2, c_at=2, vol_each=200.0, scale=2.0)}, 1.4, L12.MIN_FRAC, frac_at)
check("Upstox prices at 2x (unadjusted): the price factor rescales; the fill is reported in the adjusted scale", r3["result"] == "fill" and r3["price"] == 101.0 and abs(r3["pf"] - 2.0) < 1e-9, str(r3))
r4 = RP.walk(sig, {date(2024, 1, 2): sess(o0=103.5)}, 1.4, L12.MIN_FRAC, frac_at)
check("first open above the buy-stop x 1.03: no entry", r4["result"] == "gap_over_3pct", str(r4))
r5 = RP.walk(sig, {}, 1.4, L12.MIN_FRAC, frac_at)
check("no 15-minute data: not triggered, the missing days listed", r5["result"] == "not_triggered" and r5["missing_days"] == [1, 2], str(r5))
class Conn:
    class Cur:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, *a): pass
        def fetchall(self): return [("X", "NSE_EQ|INE000X01010")]
    def cursor(self): return Conn.Cur()
class Resp:
    def __init__(self, code, text): self.status_code, self.text = code, text
import json
def get(url, headers):
    assert "Bearer secret" == headers["Authorization"]
    candles = []
    for d, vol in ((date(2024, 1, 2), 80), (date(2024, 1, 3), 200)):
        for i, m in enumerate(t):
            hi, cl = (102.0, 101.0) if (d.day == 3 and i >= 2) else (99.5, 99.0)
            candles.append([f"{d.isoformat()}T{m // 60:02d}:{m % 60:02d}:00+05:30", 99.0, hi, 98.0, cl, vol, 0])
    return Resp(200, json.dumps({"data": {"candles": candles[::-1]}}))
tot = RP.run(Conn(), text=txt.replace("2024-01-02,1,100,95,102,2000", "2024-01-02,1,100,95,99.5,2000"), get=get, env={"UPSTOX_ANALYTICS_TOKEN": "secret", "MIN15_SLEEP": "0"}, sleep=lambda s: None)
check("run: one (symbol, month) request, the signal filled, nothing stored (the fake connection has no writes)", tot["requests"] == 1 and tot["fill"] == 1 and tot["signals"] == 1, str(tot))
check("run: no token -> stops at once, no request", RP.run(Conn(), text=txt, get=get, env={}, sleep=lambda s: None)["stopped"] == "no_token")
check("job off unless R192_PACE_REPLAY=on", not RP.enabled({}) and RP.enabled({"R192_PACE_REPLAY": "on"}))
check("the shipped signal file loads: 622 signals", len(RP.load(open(RP.FILE).read())) == 622)
print(f"{P} passed, {F} failed")
sys.exit(1 if F else 0)
