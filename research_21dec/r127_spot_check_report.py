"""r127_spot_check_report.py — turns the r127_spot_check scan (cases.pkl) into the review list (markdown). Deterministic: filters then evenly spaced picks by date, one case per symbol."""
import json, pickle, sys
cases = pickle.load(open(sys.argv[1], "rb"))
cov = json.load(open(sys.argv[2]))
out_path = sys.argv[3]


def pick(rows, n):
    """n cases spread evenly across the date-sorted candidates, one per symbol."""
    rows = sorted(rows, key=lambda c: (c["date"], c["symbol"]))
    if not rows:
        return []
    seen, out = set(), []
    for q in range(n * 4):
        c = rows[min(len(rows) - 1, int((q + 0.5) * len(rows) / (n * 4)))]
        if c["symbol"] in seen:
            continue
        seen.add(c["symbol"]); out.append(c)
    step = max(1, len(out) // n)
    return out[::step][:n]


F = lambda t, st: [c for c in cases if c["v2_tag"] == t and c["v2_state"] == st]
groups = [
    ("Breakout, TRIGGERED: a new 52-week high today on 2.5x volume or more, in an uptrend", pick([c for c in F("breakout", "triggered") if (c["relvol"] or 0) >= 2.5 and c["vs_sma200_pct"] > 10 and (c["pct_below_52w_high"] or 9) <= 0.5], 6)),
    ("Breakout, ACTIVE: broke out in the last 10 sessions, still within 3 % of the pivot (the live tagger shows nothing)", pick([c for c in F("breakout", "active") if c["vs_sma200_pct"] > 10 and (c["pct_below_52w_high"] or 9) <= 3 and c["live_tag"] is None], 4)),
    ("Breakout, FORMING: a tight coil within 2.5 % under the 52-week high", pick([c for c in F("breakout", "forming") if c["base40_range_pct"] <= 10 and (c["pct_below_52w_high"] or 9) <= 2.5 and c["vs_sma200_pct"] > 10], 4)),
    ("Pullback, TRIGGERED: dipped to the 20-day EMA in an uptrend and closed back over it on an up-day", pick([c for c in F("pullback", "triggered") if 40 <= c["rsi14"] <= 60 and 0 <= c["vs_ema20_pct"] <= 2 and 3 <= c["vs_sma50_pct"] <= 10], 5)),
    ("Spring, TRIGGERED: an undercut of the 60-session low that recovered, in a base, on dried-up or demand volume, not in a downtrend", pick([c for c in F("wyckoff_spring", "triggered") if c["base40_range_pct"] <= 15 and c["vs_sma200_pct"] >= -5], 4)),
    ("Pocket pivot, TRIGGERED: volume over the biggest down-day of 10 sessions, in a base or at support, over the 200-day", pick([c for c in F("pocket_pivot", "triggered") if (c["relvol"] or 0) >= 2 and c["base40_range_pct"] <= 20 and abs(c["vs_ema20_pct"]) <= 3], 4)),
    ("NEGATIVE CONTROL: the live tagger says pocket pivot, v2 rejects it (should look like noise or a downtrend)", pick([c for c in cases if c["live_tag"] == "pocket_pivot" and c["v2_tag"] is None and c["vs_sma200_pct"] < 0], 3)),
    ("NEGATIVE CONTROL: the live tagger says spring, v2 rejects it (a bounce without base / volume / trend context)", pick([c for c in cases if c["live_tag"] == "wyckoff_spring" and "wyckoff_spring" not in c["tags_all"]], 3)),
]
L = ["# R-127 spot-check list: obvious setups for a 10-15 minute review (22 Dec 2026)", "",
     "Scan: every NSE symbol in the 8-year price file, every 3rd session from 3 Jun 2024 (%d stock-days). The live tagger tagged %.1f %% of them; v2 tags %.1f %% (coverage is not accuracy)." % (cov["scanned"], 100 * cov["live"] / cov["scanned"], 100 * cov["v2"] / cov["scanned"]), "",
     "How to review: open each symbol on the date shown (the last bar of the chart) and ask 'is this the named setup?'. If the obvious cases match, the rules go on to the forward shadow as they are; if they fail, tell me which and I rework that rule. No forward returns are shown on purpose. The forward shadow, not this list, is the validation.", "",
     "Columns: close; vs 20-day EMA / 50-day / 200-day average (%); volume ratio to the 50-day average; 40-session range (% of mean); RSI(14); sessions since the 120-day high; % under the 52-week high; the live tag.", ""]
for title, rows in groups:
    L += [f"## {title}", "", "| Symbol | Date | Close | vs EMA20 | vs 50d | vs 200d | Vol x | Base40 % | RSI | Since 120d high | Under 52w high % | Live tag | v2 tags |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in rows:
        L.append(f"| {c['symbol']} | {c['date']} | {c['close']} | {c['vs_ema20_pct']} | {c['vs_sma50_pct']} | {c['vs_sma200_pct']} | {c['relvol']} | {c['base40_range_pct']} | {c['rsi14']:.0f} | {c['sessions_since_120d_high']} | {c['pct_below_52w_high']} | {c['live_tag'] or '-'} | {', '.join(f'{k}:{v}' for k, v in c['tags_all'].items()) or '-'} |")
    if not rows:
        L.append("| (no case met the filter) |")
    L.append("")
open(out_path, "w").write("\n".join(L))
print(sum(len(r) for _, r in groups), "cases")
