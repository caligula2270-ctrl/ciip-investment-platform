#!/usr/bin/env python3
"""CIIP 13F monitor: official SEC filer 13F-HR information tables.
Only attribute an issuer ticker on exact, unique issuer title match.
Unmatched CUSIPs remain unresolved; filings never establish current positions.
"""
from __future__ import annotations
import datetime as dt
import gzip
import json
import os
import pathlib
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/"discovery"/"holdings13f.json"
# SEC manager identifiers require separate review. No claim that all 22
# sources from data.json are 13F filers or share a single filing CIK.
MANAGERS={
 "Berkshire Hathaway":"0001067983",
 "Pershing Square":"0001336528",
 "Baupost Group":"0001061768",
 "Appaloosa Management":"0001656456",
 "Akre Capital Management":"0001112520",
 "Markel Group":"0001096343",
 "Duquesne Family Office":"0001536411"
}
FORMS={"13F-HR","13F-HR/A"}
AGENT=os.environ.get("SEC_USER_AGENT","")
def get(url):
    if not AGENT or "@" not in AGENT:raise RuntimeError("SEC_USER_AGENT required")
    req=urllib.request.Request(url,headers={"User-Agent":AGENT,"Accept":"application/json, application/xml, text/xml","Accept-Encoding":"gzip"})
    with urllib.request.urlopen(req,timeout=24) as r:
        if int(r.headers.get("Content-Length",0))>18_000_000:raise ValueError("13F filing exceeds safe limit")
        b=r.read(18_000_001)
        if len(b)>18_000_000:raise ValueError("13F filing exceeds safe limit")
        if r.headers.get("Content-Encoding","")=="gzip" or b[:2]==b"\x1f\x8b":b=gzip.decompress(b)
    return b

def json_get(url):return json.loads(get(url).decode("utf-8-sig"))
def canonical(name):
    t=re.sub(r"[^A-Z0-9 ]"," ",str(name).upper())
    return re.sub(r"\b(INCORPORATED|INC|CORPORATION|CORP|COMPANY|CO|PLC|THE|LTD|CL|CLASS|COM|NEW)\b","",t).split()
def unique_name_index(sec_companies):
    by_name={}
    for ticker,obj in sec_companies.items():
        name=" ".join(canonical(obj.get("entity_name",ticker)))
        if name:by_name.setdefault(name,set()).add(ticker)
    return {name:next(iter(ts)) for name,ts in by_name.items() if len(ts)==1}

def xml_name(tag):return tag.rsplit("}",1)[-1].lower()
def xml_text(element,name):
    for e in element.iter():
        if xml_name(e.tag)==name.lower():
            return (e.text or "").strip()
    return ""
def parse_table(xml):
    # xml.etree doesn't resolve network entities and handles default namespaces.
    root=ET.fromstring(xml)
    rows=[]
    for node in root.iter():
        if xml_name(node.tag)!="infotable":continue
        cusip=xml_text(node,"cusip").upper()
        issuer=xml_text(node,"nameOfIssuer")
        value=xml_text(node,"value")
        shares=xml_text(node,"sshPrnamt")
        put_call=xml_text(node,"putCall")
        if not re.fullmatch(r"[A-Z0-9]{9}",cusip) or not issuer:continue
        try:value_usd_thousands=int(value)
        except (ValueError,TypeError):continue
        if value_usd_thousands<0:continue
        rows.append({"issuer":issuer,"cusip":cusip,
              "reported_value_raw":value_usd_thousands,
              "value_unit":"USD or USD_thousands unresolved; SEC changed guidance in 2023",
              "reported_shares_or_principal":shares,
              "put_call":put_call or None})
    return rows

def select_filing(submissions):
    rec=submissions.get("filings",{}).get("recent",{})
    arrays={k:rec.get(k,[]) for k in ("form","accessionNumber","primaryDocument","reportDate","filingDate")}
    n=min(map(len,arrays.values()),default=0)
    filings=[]
    for i in range(n):
        if arrays["form"][i] not in FORMS:continue
        report=arrays["reportDate"][i]
        filed=arrays["filingDate"][i]
        try:dt.date.fromisoformat(report);dt.date.fromisoformat(filed)
        except (ValueError,TypeError):continue
        filings.append({"form":arrays["form"][i],"accession":arrays["accessionNumber"][i],
               "primary_document":arrays["primaryDocument"][i],
               "report_date":report,"filed_date":filed})
    ordered=sorted(filings,key=lambda x:(x["report_date"],x["filed_date"],x["form"]=="13F-HR/A"),reverse=True)
    by_quarter={}
    for filing in ordered:
        by_quarter.setdefault(filing["report_date"],filing)
    return list(by_quarter.values())[:2]

def document_candidates(directory):
    files=directory.get("directory",{}).get("item",[])
    xmls=[f["name"] for f in files if f.get("name","").lower().endswith(".xml")
          and not f["name"].lower().endswith((".xsd",".xsl"))
          and f["name"].lower() not in ("primary_doc.xml","filingsummary.xml")]
    return sorted(xmls,key=lambda x:(not any(k in x.lower() for k in ("info","table","holding")),x))

def manager_filing(name,cik):
    obj=json_get(f"https://data.sec.gov/submissions/CIK{cik}.json")
    selected=select_filing(obj)
    if not selected:return {"manager":name,"cik":cik,"status":"no_recent_13f","filings":[]}
    files=[]
    for filing in selected:
        accession=filing["accession"].replace("-","")
        base=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession}/"
        directory=json_get(base+"index.json")
        info_rows=None;source=None
        for filename in document_candidates(directory):
            try:
                content=get(base+urllib.parse.quote(filename))
                data=parse_table(content)
                if data:
                    info_rows=data;source=base+filename;break
            except (ValueError,ET.ParseError,UnicodeDecodeError,urllib.error.HTTPError):
                continue
        files.append(dict(filing,source_url=source,holdings=info_rows or [],
                          status="parsed" if info_rows else "information_table_unavailable"))
        time.sleep(.15)
    return {"manager":name,"cik":cik,"status":"parsed" if any(f["status"]=="parsed" for f in files) else "unavailable",
            "filings":files}

def compare_manager(rec,index):
    filings=rec.get("filings",[])
    current=next((x for x in filings if x["status"]=="parsed"),None)
    former=next((x for x in filings if current and x["status"]=="parsed" and x["report_date"]<current["report_date"]),None)
    # A true change signal requires TWO COMPLETE distinct quarters.
    def positions(filing):
        d={}
        for h in filing.get("holdings",[]):
            key=(h["cusip"],h.get("put_call") or "")
            if key not in d:d[key]=dict(h)
            else:d[key]["reported_value_raw"]+=h["reported_value_usd_thousands"]
        return d
    if not current:return []
    latest=positions(current);prior=positions(former) if former else {}
    output=[]
    for key,h in latest.items():
        prev=prior.get(key)
        name=" ".join(canonical(h["issuer"]))
        ticker=index.get(name)
        kind=("NEW_POSITION" if former and prev is None else
              "INCREASED_REPORTED_VALUE" if former and prev and h["reported_value_usd_thousands"]>prev["reported_value_usd_thousands"] else
              "DECREASED_REPORTED_VALUE" if former and prev and h["reported_value_usd_thousands"]<prev["reported_value_usd_thousands"] else
              "REPORTED_HOLDING")
        output.append({"ticker":ticker,"match_method":"unique_issuer_name_only" if ticker else "unresolved_cusip",
           "issuer":h["issuer"],"cusip":h["cusip"],"type":kind,
           "manager":rec["manager"],"reported_position_value_usd_thousands":h["reported_value_usd_thousands"],
           "prior_position_value_usd_thousands":prev["reported_value_usd_thousands"] if prev else None,
           "report_date":current["report_date"],"filing_date":current["filed_date"],
           "source_url":current["source_url"],"is_current_position_claim":False,
           "share_volume_verified":False,
           "warning":"13F quarter-end holdings are lagged. Raw value units may differ before/after 2023 and are not compared as trades."})
    if former:
        for key,h in prior.items():
            if key not in latest:
                output.append({"ticker":index.get(" ".join(canonical(h["issuer"]))),
                     "issuer":h["issuer"],"cusip":h["cusip"],"type":"EXIT_REPORTED",
                     "manager":rec["manager"],"report_date":current["report_date"],
                     "filing_date":current["filed_date"],"source_url":current["source_url"],
                     "is_current_position_claim":False,"share_volume_verified":False})
    return output

def build(records,issuer_names,date):
    ix=unique_name_index(issuer_names)
    events=[e for r in records for e in compare_manager(r,ix)]
    return {"schema":"ciip-13f-verified-snapshot-v1","generated_at":date.isoformat(),
       "managers_checked":len(records),"parsed_managers":sum(x["status"]=="parsed" for x in records),
       "records":records,"events":events,"linked_ticker_events":sum(bool(x.get("ticker")) for x in events),
       "limitations":["13F holdings are lagged and omit cash, derivatives and many non-US assets",
                      "Only unique exact issuer-name matching; unlinked CUSIP must not be guessed",
                      "13F market-value increases are not evidence of purchases",
                      "Raw 13F value field units are not normalized when ambiguous; no price-size comparisons",
                      "No purchase action is automatically approved"]}

def main():
    sec=json.loads((ROOT/"fundamentals-auto.json").read_text(encoding="utf-8"))
    recs=[]
    for name,cik in MANAGERS.items():
        try:recs.append(manager_filing(name,cik))
        except Exception as e:recs.append({"manager":name,"cik":cik,"status":"fetch_failed",
                                            "error":str(e)[:150],"filings":[]})
        time.sleep(.4)
    out=build(recs,sec.get("companies",{}),dt.datetime.now(dt.timezone.utc).date())
    OUT.parent.mkdir(exist_ok=True,parents=True)
    OUT.write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("SEC 13F managers",out["parsed_managers"],"/",out["managers_checked"],
          "mapped events",out["linked_ticker_events"])
if __name__=="__main__":main()
