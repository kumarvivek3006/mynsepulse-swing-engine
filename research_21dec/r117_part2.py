"""r117_part2.py — R-117 Part 2 analysis: the complete-stack replay vs matched random, vs the incomplete stack on the SAME report days, per half and per year. Research only. python3 -I r117_part2.py COMPLETE.pkl... --- INCOMPLETE.pkl..."""
import sys
import numpy as np
from collections import Counter
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine/research_21dec")
import r117_common as C


def block(title, rows, P):
    P(f"\n### {title}\n")
    P("| cut | spread vs matched random (mean, 95% CI, n) | trade R mean | control R mean |\n|---|---|---|---|")
    def line(lab, z):
        if not z:
            P(f"| {lab} | n=0 | | |"); return
        P(f"| {lab} | {C.cell(z)} | {np.mean([x['R'] for x in z]):+.3f} | {np.mean([x['ctrl'] for x in z]):+.3f} |")
    line("all", rows)
    for hf, lab in (("sel", "selection half (to 2023-06-30)"), ("conf", "confirmation half (from 2023-08-01)")):
        line(lab, [x for x in rows if C.half(x["day"]) == hf])
    for y in sorted({x["day"][:4] for x in rows}):
        line(f"year {y}", [x for x in rows if x["day"][:4] == y])


def main(a, b):
    out = []
    P = out.append
    cm, ic = C.load(a), C.load(b)
    for r in cm + ic:
        r["_nat"] = not r.get("d1_converted")
    P("# R-117 Part 2 — complete-stack replay (PHASE1 on) vs incomplete stack (PHASE1 off), same report days\n")
    P(f"complete: {len(cm)} surfaced rows, {len({r['day'] for r in cm})} report days ({cm[0]['day']}..{cm[-1]['day']}); incomplete (the D1-third g0 replay): {len(ic)} rows, {len({r['day'] for r in ic})} days.\n")
    sc = [r for r in cm if r["layers"].get("price_action") is not None]
    P(f"complete rows carrying a scored L10 / L11: {sum(1 for r in cm if r['layers'].get('price_action') is not None)} / {sum(1 for r in cm if r['layers'].get('entry_refinement') is not None)} of {len(cm)}; "
      f"incomplete: {sum(1 for r in ic if r['layers'].get('price_action') is not None) if 'layers' in ic[0] else 0}. Coverage median complete {np.median([r['cov'] for r in cm if r.get('cov')]):.0f}%.\n")
    common = {d for d in {r['day'] for r in cm}} & {d for d in {r['day'] for r in ic}}
    P(f"report days common to both: {len(common)}.\n")
    P("## 1. v2 plan (the live geometry), all surfaced rows")
    block("COMPLETE stack", C.trade_rows([r for r in cm if r['day'] in common]), P)
    block("INCOMPLETE stack (L10/L11 not built), same days", C.trade_rows([r for r in ic if r['day'] in common]), P)
    P("\n## 2. v2 plan, NATURAL rows only (no D1 conversion)")
    block("COMPLETE", C.trade_rows([r for r in cm if r['_nat'] and r['day'] in common]), P)
    block("INCOMPLETE", C.trade_rows([r for r in ic if r['_nat'] and r['day'] in common]), P)
    P("\n## 3. v3 plan (stop minus K ATR; tag levels), COMPLETE stack, desk split")
    v3 = C.trade_rows(cm, "v3")
    block("v3 plan all desks", v3, P)
    for desk in ("trend", "core", "event"):
        z = [x for x in v3 if ((x['rec'].get('v3') or {}).get('desk') == desk)]
        P(f"\n- desk {desk}: {C.cell(z)}")
    P("\n## 4. Conviction ranking inside the complete stack (thirds within day x horizon, all surfaced rows; v2 plan)")
    t3 = C.thirds(cm)
    for i, r in enumerate(cm):
        r["_third"] = t3.get(i)
    P("| third | spread vs random | selection half | confirmation half |\n|---|---|---|---|")
    mono = {}
    for th, lab in ((1, "top"), (2, "middle"), (3, "bottom")):
        z = C.trade_rows([r for r in cm if r.get("_third") == th])
        mono[th] = np.mean([x["spread"] for x in z]) if z else None
        P(f"| {lab} | {C.cell(z)} | {C.cell([x for x in z if C.half(x['day']) == 'sel'])} | {C.cell([x for x in z if C.half(x['day']) == 'conf'])} |")
    P(f"\nmonotonic (top > middle > bottom): {all(v is not None for v in mono.values()) and mono[1] > mono[2] > mono[3]}  (means {', '.join(f'{k}:{v:+.3f}' for k, v in mono.items() if v is not None)})")
    P("\n## 5. Cuts and fragility flags (v2 plan, complete stack)")
    P("| cut | spread vs random |\n|---|---|")
    base = C.trade_rows(cm)
    for lab, f in (("near horizon", lambda x: x["h"] == "near"), ("medium horizon", lambda x: x["h"] == "medium"),
                   ("liquid tier (turnover >= Rs 10 Cr)", lambda x: (x["rec"].get("liq_cr") or 0) >= 10), ("thin tier (< Rs 10 Cr)", lambda x: (x["rec"].get("liq_cr") or 0) < 10),
                   ("2019-2021 (survivor bias largest)", lambda x: x["day"] < "2022-01-01"), ("2022 onward", lambda x: x["day"] >= "2022-01-01"),
                   ("ready rows", lambda x: x["rec"].get("status") == "ready"), ("watchlist rows", lambda x: x["rec"].get("status") == "watchlist"),
                   ("tier A", lambda x: x["rec"].get("tier") == "A"), ("tier B", lambda x: x["rec"].get("tier") == "B")):
        P(f"| {lab} | {C.cell([x for x in base if f(x)])} |")
    print("\n".join(out))


if __name__ == "__main__":
    k = sys.argv.index("---")
    main(sys.argv[1:k], sys.argv[k + 1:])
