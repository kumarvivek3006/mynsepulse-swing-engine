"""test_surge_smartmoney.py — R-119 item 9a/9b: delivery VALUE z-score with price context (SURGE_SM_DELVAL) and the SHP pledge parser (SHP_PLEDGE). python3 test_surge_smartmoney.py"""
from __future__ import annotations

import os
import sys
import types

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in ("SURGE_SM_DELVAL", "SHP_PLEDGE"):
    os.environ.pop(k, None)
import shp_pledge as SP
import surge_smartmoney as SM

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


check("defaults off; invalid value is off", SM.mode() == "off" and SP.enabled() is False and (os.environ.__setitem__("SURGE_SM_DELVAL", "x") or SM.mode()) == "off")
os.environ.pop("SURGE_SM_DELVAL", None)


def bars(n=200, drift=0.0, vol_boost_last=1.0, close_pos=0.8, seed=3):
    rng = np.random.default_rng(seed)
    c = 100.0 * np.exp(np.cumsum(rng.normal(drift, 0.001, n)))
    rngv = c * 0.02
    h, l = c + rngv * (1 - close_pos), c - rngv * close_pos
    v = rng.uniform(0.9e6, 1.1e6, n)
    v[-10:] *= vol_boost_last
    return types.SimpleNamespace(c=c, h=h, l=l, v=v, high52=np.maximum.accumulate(h))


b = bars()
dv = np.full(200, 40.0)
c0 = SM.delivery_value_context(dv, b, 199, 1)
check("steady delivery, steady turnover: z near 0, state none, score near 50", c0 is not None and abs(c0["z"]) < 1.5 and c0["state"] == "none" and 35 <= SM.score(c0) <= 65, str(c0))
b2 = bars(vol_boost_last=3.0)
dv_const = np.full(200, 40.0)
c1 = SM.delivery_value_context(dv_const, b2, 199, 1)
check("constant delivery % but turnover tripled: the VALUE z is clearly positive (the % z would be 0)", c1 is not None and c1["z"] > 3, str(c1))
dv_up = np.full(200, 40.0); dv_up[-10:] = 70.0
b3 = bars(drift=-0.002, vol_boost_last=2.0, close_pos=0.8)
c2 = SM.delivery_value_context(dv_up, b3, 199, 1)
check("rising value in the lower part of the range with good closes reads accumulation, score > 55", c2 is not None and c2["state"] in ("accumulation", "participation") and SM.score(c2) > 55, str(c2))
b4 = bars(drift=0.004, vol_boost_last=2.0, close_pos=0.15)
c3 = SM.delivery_value_context(dv_up, b4, 199, 1)
check("heavy value into the 52-week high with weak closes reads distribution, score < 50", c3 is not None and c3["state"] == "distribution" and SM.score(c3) < 50, str(c3))
check("too little history or no delivery returns None", SM.delivery_value_context(dv, b, 50, 1) is None and SM.delivery_value_context(None, b, 199, 1) is None and SM.score(None) is None)
dv_nan = np.full(200, np.nan)
check("all-NaN delivery returns None", SM.delivery_value_context(dv_nan, b, 199, 1) is None)
check("no look-ahead: changing bars after j does not change the context", SM.delivery_value_context(dv, b, 150, 1) == SM.delivery_value_context(dv, types.SimpleNamespace(c=np.r_[b.c[:151], b.c[151:] * 5], h=np.r_[b.h[:151], b.h[151:] * 5], l=np.r_[b.l[:151], b.l[151:] * 5], v=np.r_[b.v[:151], b.v[151:] * 5], high52=np.r_[b.high52[:151], b.high52[151:] * 5]), 150, 1))

# ---- the pledge parser
XML = lambda body: ('<?xml version="1.0"?><xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:in="http://x" xmlns:xbrldi="http://www.xbrl.org/2006/xbrldi">'
                    '<xbrli:context id="T"><xbrli:entity/><xbrli:period><xbrli:instant>2026-09-30</xbrli:instant></xbrli:period></xbrli:context>'
                    '<xbrli:context id="D1"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="d">m</xbrldi:explicitMember></xbrli:segment></xbrli:entity><xbrli:period><xbrli:instant>2026-09-30</xbrli:instant></xbrli:period></xbrli:context>'
                    + body + '</xbrli:xbrl>').encode()
p = SP.parse_pledge(XML('<in:PercentageOfSharesPledgedOrOtherwiseEncumbered contextRef="T">12.5</in:PercentageOfSharesPledgedOrOtherwiseEncumbered>'))
check("a percentage fact in the total context is read", p["pct"] == 12.5 and p["how"] == "percent_fact", str(p))
p = SP.parse_pledge(XML('<in:PercentageOfSharesPledgedOrOtherwiseEncumbered contextRef="D1">80</in:PercentageOfSharesPledgedOrOtherwiseEncumbered><in:PercentageOfSharesPledgedOrOtherwiseEncumbered contextRef="T">3.2</in:PercentageOfSharesPledgedOrOtherwiseEncumbered>'))
check("dimensional (row) contexts are ignored; the total wins", p["pct"] == 3.2, str(p))
p = SP.parse_pledge(XML('<in:NumberOfSharesPledgedOrOtherwiseEncumbered contextRef="T">250</in:NumberOfSharesPledgedOrOtherwiseEncumbered><in:NumberOfSharesHeldByPromoterAndPromoterGroup contextRef="T">1000</in:NumberOfSharesHeldByPromoterAndPromoterGroup>'))
check("without a percentage fact: pledged shares / promoter shares", p["pct"] == 25.0 and p["how"] == "shares_ratio", str(p))
p = SP.parse_pledge(XML('<in:PercentageOfSharesPledged contextRef="T">10</in:PercentageOfSharesPledged><in:PercentageOfSharesEncumbered contextRef="T">12</in:PercentageOfSharesEncumbered>'))
check("two different percentage facts are ambiguous: nothing returned (never guessed)", p["pct"] is None and p["ambiguous"], str(p))
p = SP.parse_pledge(XML('<in:PercentageOfSharesPledged contextRef="T">140</in:PercentageOfSharesPledged>'))
check("a value outside 0-100 is rejected", p["pct"] is None and p["ambiguous"], str(p))
p = SP.parse_pledge(XML('<in:SomethingElse contextRef="T">5</in:SomethingElse>'))
check("no pledge facts: None, not zero", p["pct"] is None and not p["ambiguous"] and p["names"] == [])
XML2 = lambda body: ('<?xml version="1.0"?><xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:in="http://x" xmlns:xbrldi="http://www.xbrl.org/2006/xbrldi">'
                     '<xbrli:context id="P"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="in:CategoryAxis">in:ShareholdingOfPromoterAndPromoterGroupMember</xbrldi:explicitMember></xbrli:segment></xbrli:entity><xbrli:period><xbrli:instant>2026-09-30</xbrli:instant></xbrli:period></xbrli:context>'
                     '<xbrli:context id="Q"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="in:CategoryAxis">in:PublicShareholdingMember</xbrldi:explicitMember></xbrli:segment></xbrli:entity><xbrli:period><xbrli:instant>2026-09-30</xbrli:instant></xbrli:period></xbrli:context>'
                     '<xbrli:context id="R"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="in:CategoryAxis">in:ShareholdingOfPromoterAndPromoterGroupMember</xbrldi:explicitMember><xbrldi:explicitMember dimension="in:NameAxis">in:Holder1Member</xbrldi:explicitMember></xbrli:segment></xbrli:entity><xbrli:period><xbrli:instant>2026-09-30</xbrli:instant></xbrli:period></xbrli:context>'
                     + body + '</xbrli:xbrl>').encode()
p = SP.parse_pledge(XML2('<in:PledgedSharesAsAPercentageOfTotalShares contextRef="P">51</in:PledgedSharesAsAPercentageOfTotalShares><in:PledgedSharesAsAPercentageOfTotalShares contextRef="R">90</in:PledgedSharesAsAPercentageOfTotalShares>'
                         '<in:EncumberedSharesAsAPercentageOfTotalShares contextRef="P">60</in:EncumberedSharesAsAPercentageOfTotalShares><in:PledgedSharesAsAPercentageOfTotalShares contextRef="Q">0</in:PledgedSharesAsAPercentageOfTotalShares>'))
check("R-170: pledge facts only in dimensional contexts -> the promoter-group TOTAL context (one member) is read, 'pledged' preferred over total encumbrance; the holder row and the public row are ignored",
      p["pct"] == 51.0 and p["how"] == "promoter_member" and p["facts"] == 4, str(p))
p = SP.parse_pledge(XML2('<in:NumberOfSharesPledged contextRef="P">250</in:NumberOfSharesPledged><in:NumberOfSharesHeld contextRef="P">1000</in:NumberOfSharesHeld>'))
check("R-170: promoter context without a percentage: pledged shares / the group's shares", p["pct"] == 25.0 and p["how"] == "promoter_member", str(p))
p = SP.parse_pledge(XML2('<in:SharesPledgedPercent contextRef="Q">5</in:SharesPledgedPercent>'))
check("R-170: pledge facts only for the public: no promoter context, None (never guessed), but facts counted", p["pct"] is None and p["facts"] == 1 and not p["ambiguous"], str(p))
try:
    SP.parse_pledge(b"<not xml")
    check("bad xml raises ValueError", False)
except ValueError:
    check("bad xml raises ValueError", True)
check("run_job is a no-op when SHP_PLEDGE is off; schedule adds nothing", SP.run_job() == {"skipped": "SHP_PLEDGE=off"})


class FakeSched:
    n = 0

    def add_job(self, *a, **k):
        FakeSched.n += 1


SP.schedule(FakeSched(), None, None)
check("nothing is scheduled while off", FakeSched.n == 0)
os.environ["SHP_PLEDGE"] = "on"
try:
    import apscheduler  # noqa: F401
    SP.schedule(FakeSched(), lambda: None, None)
    check("on: two slots scheduled (4:45, 5:45)", FakeSched.n == 2, str(FakeSched.n))
except ImportError:
    print("  skip  apscheduler not installed")
os.environ.pop("SHP_PLEDGE", None)

# ---- Layer 6 integration (synthetic market with delivery for one symbol)
os.environ.update({"SURGE_V3_PHASE1": "on", "SURGE_V3_LEVELS": "off", "SURGE_V3_DQ": "off"})
import e2_backtest as BT
import e2_synthmarket as SMK
import surge_data as SD
import surge_layers_a as LA

data = SMK.make_market(n_stocks=20, n_days=500, seed=5)
ctx = SD.SurgeCtx(panels=BT.build_panels(data), data=data)
sym = sorted(data.frames)[0]
b0 = ctx.bars(sym)
rng = np.random.default_rng(2)
pct = rng.uniform(35, 45, len(b0.date)); pct[-10:] = 75.0
ctx.delivery[sym] = (b0.date, pct)
i = len(ctx.panels.cal) - 1
os.environ["SURGE_SM_DELVAL"] = "off"; ctx.cache.clear(); ctx.delivery[sym] = (b0.date, pct)
l_off = LA.layer_smart_money(ctx, sym, i, "near")
os.environ["SURGE_SM_DELVAL"] = "shadow"; ctx.cache.clear(); ctx.delivery[sym] = (b0.date, pct)
l_sh = LA.layer_smart_money(ctx, sym, i, "near")
os.environ["SURGE_SM_DELVAL"] = "on"; ctx.cache.clear(); ctx.delivery[sym] = (b0.date, pct)
l_on = LA.layer_smart_money(ctx, sym, i, "near")
os.environ.pop("SURGE_SM_DELVAL", None)
check("off: no delivery_value in the layer detail", "delivery_value" not in l_off.detail)
check("shadow: detail carries delivery_value, the score is the off score", "delivery_value" in l_sh.detail and l_sh.score == l_off.score, str(l_sh.detail.get("delivery_value")))
check("on: the part deliv_val joins the parts", "deliv_val" in (l_on.detail.get("parts") or {}), str(l_on.detail.get("parts")))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
