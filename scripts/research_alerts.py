#!/usr/bin/env python3
"""CIIP source- and date-gated opportunity watch alerts.

An alert is a DUE-DILIGENCE trigger, never a purchase suggestion.
No stale, FX-mixed, price-less or unapproved model can create a price alert.
"""
from __future__ import annotations
import datetime as dt
import json
import math
import pathlib

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/"discovery"/"alerts.json"
POLICY={"watch_discount_pct":25,"max_quote_age_days":7,
        "max_fundamental_age_days":540,"max_research_alerts":100}

def read(name,default):
    p=ROOT/name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default

def valid_num(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and v>0
def age_days(date,now):
    try:return (now-dt.date.fromisoformat(str(date)[:10])).days
    except (ValueError,TypeError):return None
def price_trigger(ticker,valuation,quote,now,origin,source=None):
    if not isinstance(valuation,dict) or not isinstance(quote,dict):return None
    price=quote.get("price")
    base=valuation.get("base")
    if base is None:base=valuation.get("baseUSD")
    unit=quote.get("currency")
    val_currency=valuation.get("currency") or valuation.get("tradingCurrency") or "USD"
    if not valid_num(price) or not valid_num(base) or unit!=val_currency:return None
    age=age_days(quote.get("date"),now)
    if age is None or age<0 or age>POLICY["max_quote_age_days"]:return None
    if valuation.get("status") not in ("indicative_research_only","preliminary","indicative"):
        return None
    discount=(1-price/base)*100
    if discount<POLICY["watch_discount_pct"]:return None
    return {"ticker":ticker,"type":"INDICATIVE_PRICE_DISCOUNT_REVIEW",
       "price":round(price,4),"indicative_base_value":round(base,4),
       "price_currency":unit,"quote_date":quote["date"],
       "indicative_discount_pct":round(discount,1),
       "source":source or quote.get("sourceUrl") or quote.get("url"),
       "model_origin":origin,"action":"RESEARCH_NOT_TRADE",
       "confidence":"LOW_UNTIL_FULL_DILUTION_AND_CASH_BRIDGE",
       "warning":"Indicative model upside is NOT verified margin of safety or approved price."}

def build(research,universal,international,holdings,asof):
    alerts=[]
    # QVR has a quote/valuation by currency for US and other covered exchanges.
    for ticker,company in universal.get("companies",{}).items():
        if company.get("purchaseApproved") is True:continue
        model=company.get("valuation")
        if not isinstance(model,dict):continue
        if company.get("researchStatus")!="indicative_research_only":continue
        if model.get("currentDilutedSharesUnverified") is not True:continue
        fy=model.get("latestFy")
        fyage=age_days(fy,asof)
        if fyage is None or not 0<=fyage<=POLICY["max_fundamental_age_days"]:continue
        q=company.get("quote",{})
        a=price_trigger(ticker,model,q,asof,"QVR_universal_SEC_10K",company.get("fundamentalSource"))
        if a:alerts.append(a)
    for ticker,company in international.get("companies",{}).items():
        v=company.get("valuation",{})
        if not isinstance(v,dict) or v.get("status")!="preliminary":continue
        q={"price":v.get("quotePrice"),"date":v.get("quoteDate"),
           "currency":v.get("tradingCurrency")}
        # Stronger condition: FX and quote must be dated within 5 days.
        fx=v.get("fx",{})
        d1,d2=age_days(q.get("date"),asof),age_days(fx.get("date"),asof)
        if d1 is None or d2 is None or abs(d1-d2)>5:continue
        a=price_trigger(ticker,v,q,asof,"QVR_international_issuer_manual",company.get("sourceUrl"))
        if a:alerts.append(a)
    for event in holdings.get("events",[]):
        if not event.get("ticker") or not event.get("source_url"):continue
        when=age_days(event.get("filing_date"),asof)
        if when is None or not 0<=when<=45:continue
        if event.get("type") not in ("NEW_POSITION","EXIT_REPORTED"):continue
        alerts.append({"ticker":event["ticker"],"type":"13F_QUARTER_END_CHANGE",
              "manager":event.get("manager"),"report_date":event.get("report_date"),
              "filing_date":event.get("filing_date"),"source":event["source_url"],
              "action":"RESEARCH_NOT_TRADE","confidence":"HISTORICAL_FILINGS",
              "warning":"13F lagged and limited disclosure. A position change is not a present recommendation."})
    # Screen priority can trigger new company research even without a verified price.
    for ticker,row in research.get("companies",{}).items():
        if row.get("status")!="INDICATIVE_RESEARCH" or not row.get("model"):continue
        if row.get("approval") is not False:continue
        if age_days(row.get("fiscal_year_end"),asof) is None:continue
        if ticker not in universal.get("companies",{}):
            alerts.append({"ticker":ticker,"type":"NEW_RESEARCH_DOSSIER",
              "action":"RESEARCH_NOT_TRADE","confidence":"SCREEN_ONLY",
              "source":row.get("source"),"warning":"Issuer financial research ready for independent notes review; no market price comparison."})
    dedup={}
    for a in alerts:
        key=(a["ticker"],a["type"],a.get("manager"))
        dedup[key]=a
    results=sorted(dedup.values(),key=lambda x:(x["type"],x["ticker"]))[:POLICY["max_research_alerts"]]
    return {"schema":"ciip-research-alerts-v1","as_of":asof.isoformat(),
       "status":"RESEARCH_NOT_TRADING","threshold_pct":POLICY["watch_discount_pct"],
       "delivery":"in_app_json_only","notifications_delivered":False,
       "count":len(results),"alerts":results,
       "warning":"No automatic purchase approvals; quoted values and DCF assumptions require independent verification."}

def main():
    now=dt.datetime.now(dt.timezone.utc).date()
    result=build(read("discovery/research.json",{}),
      read("quality-value-radar/data/universal_results.json",{}),
      read("quality-value-radar/data/international.json",{}),
      read("discovery/holdings13f.json",{}),now)
    OUT.parent.mkdir(exist_ok=True,parents=True)
    OUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("CIIP evidence-gated research alerts",result["count"])
if __name__=="__main__":main()
