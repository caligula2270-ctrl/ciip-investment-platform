#!/usr/bin/env python3
"""CIIP v4: automatically progress discovered US issuers to sector-aware research.

Research screens only: never approve an intrinsic value, never create a trade.
Uses SEC 10-K observations and separately tagged analyst stress assumptions.
Existing five issuer DCF files are not changed.
"""
from __future__ import annotations
import datetime as dt
import json
import math
import pathlib
import statistics

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/"discovery"/"research.json"
SUPPORTED={"software","software_candidate","capital_intensive","industrial_specialist",
           "manufacturing_specialist","cyclical_semis","cloud_capex","standard"}
UNSUPPORTED={"financial_specialist","insurance_specialist","real_estate_specialist",
             "financial_data","payment_network","mixed_operations","insurer","real_estate",
             "energy","foreign_special","unclassified","pharma_specialist"}
SCENARIO_POLICY={
 "software":{"bear":(-.025,.13,.02),"base":(0,.115,.025),"bull":(.025,.105,.025)},
 "industrial":{"bear":(-.04,.14,.015),"base":(0,.125,.02),"bull":(.02,.115,.025)}
}

def load(rel,default=None):
    f=ROOT/rel
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else default

def number(v):
    return float(v) if isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) else None

def metric(row,key):
    obj=row.get("metrics",{}).get(key)
    return number(obj.get("value")) if isinstance(obj,dict) else None

def discount_cash(cash,g1,g2,rate,terminal):
    if not cash>0 or not rate>terminal+.01:return None
    flows=[]; f=cash; pv=0
    for y in range(1,11):
        f*=1+(g1 if y<=5 else g2)
        flows.append(f)
        pv+=f/(1+rate)**y
    tv=f*(1+terminal)/(rate-terminal)/(1+rate)**10
    return {"aggregate_usd":round(pv+tv,2),"terminal_weight_pct":round(tv/(pv+tv)*100,2)}

def model_for(t,issuer,r,asof):
    sector=(r.get("sector_profile") or issuer.get("sector_control",{}).get("profile") or "unclassified")
    answer={"ticker":t,"name":r.get("name") or issuer.get("entity_name"),
      "sector":sector,"source":issuer.get("url"),
      "fiscal_year_end":None,"status":"SPECIALIST_REVIEW","approval":False,
      "scenario_approved":False,"quality_score":r.get("quality_score_screen"),
      "model":None,"issues":[],"value_per_share_usd":None,
      "entry_price_usd":None,"market_gap_pct":None,"inputs":{}}
    if sector not in SUPPORTED:
        answer["issues"].append("Sector-specific valuation requires a validated model; no generic DCF")
        return answer
    history=issuer.get("history",[])
    if len(history)<5:
        answer["status"]="INCOMPLETE_HISTORY"
        answer["issues"].append("Five comparable fiscal years required for sector screen")
        return answer
    last=history[-5:]
    cashes=[metric(z,"operating_cash_flow") for z in last]
    capex=[metric(z,"capex") for z in last]
    revenues=[metric(z,"revenue") for z in last]
    sbcs=[metric(z,"stock_compensation") for z in last]
    if any(v is None or v<0 for v in capex) or any(v is None or v<=0 for v in cashes+revenues):
        answer["status"]="INCOMPLETE_HISTORY"
        answer["issues"].append("Missing or unusable SEC 10-K CFO, revenue or capital expenditure")
        return answer
    try:
        ends=[dt.date.fromisoformat(x["fy_end"]) for x in last]
    except (ValueError,TypeError):
        answer["status"]="INCOMPLETE_HISTORY";answer["issues"].append("Fiscal dates invalid");return answer
    if any(not 300<=(b-a).days<=430 for a,b in zip(ends,ends[1:])) or (asof-ends[-1]).days>520:
        answer["status"]="STALE_OR_NONCOMPARABLE"
        answer["issues"].append("Inconsistent historical periods or latest fiscal year stale")
        return answer
    family="software" if sector in ("software","software_candidate") else "industrial"
    if family=="software" and any(v is None or v<0 for v in sbcs):
        answer["status"]="INCOMPLETE_HISTORY"
        answer["issues"].append("Software SBC expense not available for five-year normalization")
        return answer
    raw_fcf=[c-k for c,k in zip(cashes,capex)]
    economics=[fcf-(sbc if family=="software" else 0) for fcf,sbc in zip(raw_fcf,sbcs)]
    if not all(v>0 for v in economics):
        answer["status"]="CYCLE_OR_LOSS_REVIEW"
        answer["issues"].append("At least one year has negative owner cash proxy; positive cash trajectory not assumed")
        return answer
    three=statistics.median(economics[-3:])
    five=statistics.median(economics)
    base_cash=min(three,five)
    if family=="industrial":
        # Explicit cyclicality stress, not replacement maintenance CAPEX.
        elevated=statistics.median(cashes[-5:])-max(capex)
        base_cash=min(base_cash,elevated)
        answer["issues"].append("Peak-capex adjustment is a stress, NOT verified maintenance CAPEX")
    else:
        answer["issues"].append("SBC counted as economic cash cost; share awards must NOT also be counted as extra cash")
    answer["issues"].append("Capitalized software, leases, acquisitions and full working-capital bridge not independently reviewed")
    if base_cash<=0:
        answer["status"]="CYCLE_OR_LOSS_REVIEW"
        return answer
    yrs=(ends[-1]-ends[0]).days/365.25
    g_raw=(revenues[-1]/revenues[0])**(1/yrs)-1
    growth=min(.12,max(-.025,g_raw*.55))
    cases={}
    for name,(offset,required,term) in SCENARIO_POLICY[family].items():
        g=min(.15,max(-.06,growth+offset))
        g2=min(.05,max(-.02,g*.45))
        result=discount_cash(base_cash,g,g2,required,term)
        cases[name]={"analyst_growth_1_5_pct":round(g*100,2),
                     "analyst_growth_6_10_pct":round(g2*100,2),
                     "analyst_required_return_pct":round(required*100,2),
                     "analyst_terminal_pct":round(term*100,2),**result}
    answer["status"]="INDICATIVE_RESEARCH"
    answer["model"]={"method":"10-year indicative equity cash proxy DCF; not certified FCFE",
        "model_family":family,"cash_base_usd":round(base_cash,2),
        "revenue_cagr_5y_pct":round(g_raw*100,2),
        "fcf_raw_5y_usd":[round(x,2) for x in raw_fcf],
        "economic_owner_proxy_5y_usd":[round(x,2) for x in economics],
        "scenarios":cases,
        "denominator_source":"NONE","denominator_certified":False}
    answer["fiscal_year_end"]=last[-1]["fy_end"]
    # Per-share model requires even provisional contemporaneous share consistency.
    shares=issuer.get("share_reconciliation",{})
    den=number(shares.get("provisional_diluted_shares"))
    if den and den>0 and shares.get("status")=="provisional_reconciled" and not shares.get("complex_multiclass"):
        if cases["base"]["aggregate_usd"]>0:
            answer["model"]["provisional_share_count"]=den
            answer["model"]["denominator_source"]="SEC quarterly EPS weighted shares, NOT current shares"
            answer["value_per_share_usd"]=round(cases["base"]["aggregate_usd"]/den,2)
            answer["model"]["per_share_sensitivity"]={
                name:round(data["aggregate_usd"]/den,2) for name,data in cases.items()}
            answer["issues"].append("Diluted shares are quarterly weighted averages, not current fully diluted shares")
    else:
        answer["issues"].append("Current share count not provisionally reconciled; block per-share model")
    # Explicitly no approval even if all screen checks pass.
    return answer

def run(radar,sec,prior,asof):
    inputs=sec.get("companies",{})
    earlier=prior.get("companies",{})
    results={}
    for r in radar.get("companies",[]):
        ticker=r.get("ticker")
        if not ticker or not ticker.isascii():continue
        issuer=inputs.get(ticker)
        if issuer:
            results[ticker]=model_for(ticker,issuer,r,asof)
        elif ticker in earlier:
            old=dict(earlier[ticker])
            old["status"]="NOT_REFRESHED"
            old["approval"]=False
            old["issues"]=list(old.get("issues",[]))+["No new SEC issuer facts in current scan"]
            results[ticker]=old
    return {"schema":"ciip-auto-research-v1","as_of":asof.isoformat(),
       "status":"RESEARCH_ONLY_NO_APPROVED_TRADE",
       "companies":results,"count":len(results),
       "five_deep_models_unchanged":True,
       "methodology":"Five fiscal 10-K years; industry-specific owner-cash stress and transparent scenario assumptions; unclassified or financial sectors blocked. Values indicative and never approved."}

def main():
    radar=load("discovery/radar.json",{})
    sec=load("fundamentals-auto.json",{})
    prior=load("discovery/research.json",{})
    out=run(radar,sec,prior,dt.datetime.now(dt.timezone.utc).date())
    OUT.parent.mkdir(exist_ok=True,parents=True)
    OUT.write_text(json.dumps(out,ensure_ascii=False,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print("Automatic research",out["count"],"models",sum(bool(x["model"]) for x in out["companies"].values()))
if __name__=="__main__":main()
