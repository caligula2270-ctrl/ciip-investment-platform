#!/usr/bin/env python3
"""CIIP v4 offline integrity checks: sector gates, European registrations, 13F and alerts."""
import datetime as dt
import unittest
from automatic_research import model_for, discount_cash
from register_europe import build as europe_build
from update_13f_official import parse_table,compare_manager,build as holdings_build
from research_alerts import price_trigger,build as alerts_build

D=dt.date(2026,11,28)
def row(year):
    return {"fy_end":f"{year}-12-31","metrics":{
      "revenue":{"value":100e6*(1.09**(year-2020))},
      "operating_cash_flow":{"value":32e6},
      "capex":{"value":5e6},
      "stock_compensation":{"value":3e6}}}

class AutomaticResearchTests(unittest.TestCase):
 def test_generic_must_not_value_bank(self):
    issuer={"entity_name":"Bank","history":[row(y) for y in range(2021,2026)]}
    result=model_for("BK",issuer,{"ticker":"BK","sector_profile":"financial_specialist"},D)
    self.assertIsNone(result["model"])
    self.assertIsNone(result["value_per_share_usd"])
    self.assertFalse(result["approval"])
 def test_software_screen_does_not_approve_price(self):
    issuer={"entity_name":"Software","url":"https://data.sec.gov/test",
      "history":[row(y) for y in range(2021,2026)],
      "share_reconciliation":{"status":"manual_review"}}
    r=model_for("SW",issuer,{"ticker":"SW","sector_profile":"software_candidate"},D)
    self.assertEqual(r["status"],"INDICATIVE_RESEARCH")
    self.assertIsNone(r["value_per_share_usd"])
    self.assertEqual(len(r["model"]["scenarios"]),3)
    self.assertFalse(r["approval"])
 def test_europe_is_quote_first(self):
    r,s=europe_build({"schema":"qvr-universal-registry-v1","companies":{}},
      dt.datetime(2026,11,28,tzinfo=dt.timezone.utc))
    self.assertIn("ITX.MC",r["companies"])
    self.assertIn("SAP.DE",r["companies"])
    self.assertFalse(any(c["intrinsic_value_approved"] for c in s["candidates"]))
 def test_13f_xml_namespace_and_no_false_current_claim(self):
    xml=b'<informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable"><infoTable><nameOfIssuer>ALPHA CORP</nameOfIssuer><cusip>000000001</cusip><value>200</value><shrsOrPrnAmt><sshPrnamt>3</sshPrnamt></shrsOrPrnAmt></infoTable></informationTable>'
    self.assertEqual(parse_table(xml)[0]["reported_value_usd_thousands"],200)
    filing={"report_date":"2026-09-30","filed_date":"2026-11-14","source_url":"https://www.sec.gov/file","status":"parsed","holdings":parse_table(xml)}
    m={"manager":"Demo","status":"parsed","filings":[filing]}
    x=holdings_build([m],{"TEST":{"entity_name":"ALPHA CORP"}},D)
    self.assertEqual(x["linked_ticker_events"],1)
    self.assertFalse(x["events"][0]["is_current_position_claim"])
 def test_stale_and_fx_prices_never_alert(self):
    v={"status":"indicative_research_only","baseUSD":200}
    self.assertIsNone(price_trigger("A",v,{"price":80,"date":"2026-10-01","currency":"USD"},D,"test"))
    self.assertIsNone(price_trigger("A",v,{"price":80,"date":"2026-11-27","currency":"EUR"},D,"test"))
    self.assertEqual(price_trigger("A",v,{"price":80,"date":"2026-11-27","currency":"USD"},D,"test")["action"],"RESEARCH_NOT_TRADE")
 def test_no_buy_trades(self):
    z=alerts_build({},{"companies":{}},{"companies":{}},{"events":[]},D)
    self.assertEqual(z["alerts"],[])
    self.assertFalse(z["notifications_delivered"])
if __name__=="__main__":unittest.main()
