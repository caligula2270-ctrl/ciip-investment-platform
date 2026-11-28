#!/usr/bin/env python3
"""CIIP international coverage registry: European issuer discovery with safe routing.

European tickers enter the existing QVR universal quote/identity engine.
No IFRS number or FCFE is invented. ESEF documents require jurisdiction-
specific audited parsing and manual comparability controls.
"""
from __future__ import annotations
import datetime as dt
import json
import pathlib

ROOT=pathlib.Path(__file__).resolve().parents[1]
REG=ROOT/"quality-value-radar"/"data"/"universal_registry.json"
OUTPUT=ROOT/"discovery"/"europe.json"
EUROPE={
 "SAP.DE":{"issuer":"SAP SE","market":"XETRA","country":"Germany","reporting_framework":"IFRS","model_route":"software_ifrs"},
 "ASML.AS":{"issuer":"ASML Holding NV","market":"Euronext Amsterdam","country":"Netherlands","reporting_framework":"IFRS","model_route":"industrial_ifrs"},
 "MC.PA":{"issuer":"LVMH Moet Hennessy Louis Vuitton SE","market":"Euronext Paris","country":"France","reporting_framework":"IFRS","model_route":"consumer_ifrs"},
 "OR.PA":{"issuer":"L'Oreal SA","market":"Euronext Paris","country":"France","reporting_framework":"IFRS","model_route":"consumer_ifrs"},
 "AIR.PA":{"issuer":"Airbus SE","market":"Euronext Paris","country":"Netherlands","reporting_framework":"IFRS","model_route":"industrial_ifrs"},
 "ITX.MC":{"issuer":"Industria de Diseno Textil SA","market":"BME Spain","country":"Spain","reporting_framework":"IFRS","model_route":"retail_ifrs"},
 "IBE.MC":{"issuer":"Iberdrola SA","market":"BME Spain","country":"Spain","reporting_framework":"IFRS","model_route":"utility_ifrs"},
 "SAN.MC":{"issuer":"Banco Santander SA","market":"BME Spain","country":"Spain","reporting_framework":"IFRS","model_route":"bank_ifrs"},
 "BBVA.MC":{"issuer":"Banco Bilbao Vizcaya Argentaria SA","market":"BME Spain","country":"Spain","reporting_framework":"IFRS","model_route":"bank_ifrs"},
 "RMS.PA":{"issuer":"Hermes International","market":"Euronext Paris","country":"France","reporting_framework":"IFRS","model_route":"consumer_ifrs"},
 "NOVO-B.CO":{"issuer":"Novo Nordisk A/S","market":"Nasdaq Copenhagen","country":"Denmark","reporting_framework":"IFRS","model_route":"pharma_ifrs"},
 "NESN.SW":{"issuer":"Nestle SA","market":"SIX Swiss Exchange","country":"Switzerland","reporting_framework":"IFRS","model_route":"consumer_ifrs"},
 "ROG.SW":{"issuer":"Roche Holding AG","market":"SIX Swiss Exchange","country":"Switzerland","reporting_framework":"IFRS","model_route":"pharma_ifrs"},
 "AZN.L":{"issuer":"AstraZeneca PLC","market":"London Stock Exchange","country":"United Kingdom","reporting_framework":"IFRS","model_route":"pharma_ifrs"},
 "REL.L":{"issuer":"RELX PLC","market":"London Stock Exchange","country":"United Kingdom","reporting_framework":"IFRS","model_route":"software_ifrs"}
}
def read(p,default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default

def build(existing,now):
    if existing.get("schema")!="qvr-universal-registry-v1":
        raise ValueError("Unsupported QVR registry")
    reg=json.loads(json.dumps(existing))
    rows=[]
    for ticker,info in EUROPE.items():
        prev=reg["companies"].get(ticker,{})
        reg["companies"][ticker]={**prev,
          "name":prev.get("name") or info["issuer"],
          "country":info["country"],"market":info["market"],
          "researchStatus":"market_quote_only_until_ifrs_evidence",
          "reportingFramework":info["reporting_framework"],
          "firstAddedAt":prev.get("firstAddedAt",now.isoformat())}
        rows.append({"ticker":ticker,**info,"quote_status":"awaiting_market_refresh",
          "fundamental_status":"IFRS_AND_CAPITAL_UNVERIFIED",
          "intrinsic_value_approved":False,"document_required":"audited annual report + XBRL/ESEF + share-class and FX bridge"})
    output={"schema":"ciip-europe-universe-v1","as_of":now.isoformat(),
       "candidates":rows,"covered_markets":sorted({v["market"] for v in EUROPE.values()}),
       "status":"REGISTERED_QUOTE_FIRST","warning":"European issuers are not assumed to be US-GAAP SEC filers; no invented IFRS FCF or target prices."}
    return reg,output

def main():
    now=dt.datetime.now(dt.timezone.utc)
    reg,europe=build(read(REG,{"schema":"qvr-universal-registry-v1","companies":{}}),now)
    REG.parent.mkdir(exist_ok=True,parents=True)
    OUTPUT.parent.mkdir(exist_ok=True,parents=True)
    REG.write_text(json.dumps(reg,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    OUTPUT.write_text(json.dumps(europe,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print("European universe registered:",len(europe["candidates"]))
if __name__=="__main__":main()
