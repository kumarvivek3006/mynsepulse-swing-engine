import json, re, sys
from datetime import date
sys.path.insert(0, "/home/claude/mynsepulse-swing-engine")
import corp_announcements as CA
raw = json.load(open(sys.argv[1]))["result"]
arr = json.loads(re.search(r"\[\{\"json_agg\":(.*)\}\]", raw, re.S).group(1))
by = {}
for sym, t, sub, body in arr:
    by.setdefault(sym, []).append((t, sub, body))
d = date(2026, 12, 24)
res = {s: CA.assess(v, d) for s, v in by.items()}
blocks = {s: r for s, r in res.items() if r["block"]}
print("symbols", len(res), "blocked", len(blocks))
for s, r in sorted(blocks.items()):
    print("BLOCK", s, r["block"], "|", r["block_text"])
tilted = [(s, r["tilt"], r["why"]) for s, r in res.items() if r["tilt"]]
print("tilted", len(tilted))
for x in sorted(tilted, key=lambda x: x[1])[:8] + sorted(tilted, key=lambda x: x[1])[-6:]:
    print("TILT", x)
