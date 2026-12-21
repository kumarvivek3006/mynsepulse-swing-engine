"""test_results_fin.py — R-119 item 2: the point-in-time financials parser. python3 test_results_fin.py (no network, no database)."""
from __future__ import annotations

import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import results_fin as RF

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok    {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


XML = """<?xml version="1.0"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:in-bse-fin="http://www.bseindia.com/xbrl/fin/2020-03-31/in-bse-fin" xmlns:xbrldi="http://xbrl.org/2006/xbrldi">
 <xbrli:context id="Q"><xbrli:entity><xbrli:identifier scheme="s">X</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2024-10-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>
 <xbrli:context id="Y"><xbrli:entity><xbrli:identifier scheme="s">X</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2024-04-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>
 <xbrli:context id="H"><xbrli:entity><xbrli:identifier scheme="s">X</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:startDate>2024-07-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>
 <xbrli:context id="B"><xbrli:entity><xbrli:identifier scheme="s">X</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:instant>2024-12-31</xbrli:instant></xbrli:period></xbrli:context>
 <xbrli:context id="SEG"><xbrli:entity><xbrli:identifier scheme="s">X</xbrli:identifier><xbrli:segment><xbrldi:explicitMember dimension="in:Seg">in:A</xbrldi:explicitMember></xbrli:segment></xbrli:entity><xbrli:period><xbrli:startDate>2024-10-01</xbrli:startDate><xbrli:endDate>2024-12-31</xbrli:endDate></xbrli:period></xbrli:context>
 <in-bse-fin:RevenueFromOperations contextRef="Q" unitRef="INR" decimals="-5">9000000</in-bse-fin:RevenueFromOperations>
 <in-bse-fin:RevenueFromOperations contextRef="SEG" unitRef="INR" decimals="-5">123</in-bse-fin:RevenueFromOperations>
 <in-bse-fin:RevenueFromOperations contextRef="Y" unitRef="INR" decimals="-5">27000000</in-bse-fin:RevenueFromOperations>
 <in-bse-fin:OtherIncome contextRef="Q" unitRef="INR">100000</in-bse-fin:OtherIncome>
 <in-bse-fin:FinanceCosts contextRef="Q" unitRef="INR">300000</in-bse-fin:FinanceCosts>
 <in-bse-fin:ProfitBeforeTax contextRef="Q" unitRef="INR">1500000</in-bse-fin:ProfitBeforeTax>
 <in-bse-fin:ProfitLossForPeriod contextRef="Q" unitRef="INR">1100000</in-bse-fin:ProfitLossForPeriod>
 <in-bse-fin:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations contextRef="Q" unitRef="INR">5.5</in-bse-fin:BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations>
 <in-bse-fin:DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations contextRef="Q" unitRef="INR">5.4</in-bse-fin:DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations>
 <in-bse-fin:Equity contextRef="B" unitRef="INR">50000000</in-bse-fin:Equity>
 <in-bse-fin:Assets contextRef="B" unitRef="INR">90000000</in-bse-fin:Assets>
 <in-bse-fin:BorrowingsNoncurrent contextRef="B" unitRef="INR">8000000</in-bse-fin:BorrowingsNoncurrent>
 <in-bse-fin:BorrowingsCurrent contextRef="B" unitRef="INR">2000000</in-bse-fin:BorrowingsCurrent>
 <in-bse-fin:TradeReceivablesCurrent contextRef="B" unitRef="INR">4000000</in-bse-fin:TradeReceivablesCurrent>
 <in-bse-fin:Inventories contextRef="B" unitRef="INR">3000000</in-bse-fin:Inventories>
 <in-bse-fin:CashFlowsFromUsedInOperatingActivities contextRef="H" unitRef="INR">2500000</in-bse-fin:CashFlowsFromUsedInOperatingActivities>
 <in-bse-fin:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities contextRef="H" unitRef="INR">-700000</in-bse-fin:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities>
 <in-bse-fin:SomeOtherThing contextRef="Q" unitRef="INR">1</in-bse-fin:SomeOtherThing>
</xbrli:xbrl>"""
P = (date(2024, 10, 1), date(2024, 12, 31))
r = RF.parse_fin(XML, P)["row"]
print("1. extraction")
check("quarter P&L: revenue (non-dimensional quarter, not the segment or the nine-month one), other income, finance cost, PBT, PAT", (r["revenue"], r["other_income"], r["finance_cost"], r["pbt"], r["pat"]) == (9000000, 100000, 300000, 1500000, 1100000), str(r))
check("EPS: the most inclusive basic and diluted names", (r["eps_basic"], r["eps_diluted"]) == (5.5, 5.4))
check("balance sheet: instants at the quarter end", (r["equity"], r["total_assets"], r["receivables"], r["inventories"]) == (50000000, 90000000, 4000000, 3000000))
check("borrowings: no total element -> the sum of the parts", r["borrowings"] == 10000000)
check("cash flow: the half-year context ending at the quarter end", (r["cfo"], r["capex"], r["cf_days"]) == (2500000, -700000, 183), str((r["cfo"], r["capex"], r["cf_days"])))
check("a field that is not in the file is None, never zero", r["total_expenses"] is None and r["cash"] is None and r["depreciation"] is None)
check("found count and discovery names (balance-sheet-like only)", RF.parse_fin(XML, P)["found"] == 14 and "BorrowingsCurrent" in RF.parse_fin(XML, P)["names"] and "SomeOtherThing" not in RF.parse_fin(XML, P)["names"], str(RF.parse_fin(XML, P)["found"]))
print("2. robustness")
r2 = RF.parse_fin(XML, (date(2024, 7, 1), date(2024, 9, 30)))["row"]
check("a listing period that does not match the file's quarter returns no quarter facts and no balance sheet (the file is for another quarter)", r2["pat"] is None and r2["equity"] is None)
Z = XML.replace('<xbrli:context id="Q">', '<xbrli:context id="Qx">').replace('contextRef="Q"', 'contextRef="OneD"')
check("undefined OneD resolves to the listing's quarter (the NSE shorthand)", RF.parse_fin(Z, P)["row"]["pat"] == 1100000)
try:
    RF.parse_fin("<not xml", P)
    ok = False
except ValueError:
    ok = True
check("bad XML raises ValueError", ok)
nil = XML.replace(">1100000<", ' xsi:nil="true" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><')
check("an empty fact is skipped", RF.parse_fin(nil, P)["row"]["pat"] is None)
print("3. switches")
check("XBRL_FIN defaults off; only 'on' enables", not RF.enabled({}) and not RF.enabled({"XBRL_FIN": "yes"}) and RF.enabled({"XBRL_FIN": "on"}) and RF.run_job() == {"skipped": "XBRL_FIN=off"})
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
