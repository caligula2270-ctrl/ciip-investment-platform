#!/usr/bin/env python3
"""Tests remediations independently from previously committed generated JSON."""
import copy
import datetime as dt
import json
import unittest
from audit_ciip_models import build,load,ROOT
from build_ciip_per_share import build as build_per_share
from build_ciip_audits import build as build_audit_dossiers
from ciip_official_filing_bridges import bridge_history

class TestModelAudit(unittest.TestCase):
    def fixture(self):
        d=copy.deepcopy(load())
        date=dt.date.today()
        for ticker in ("V","MA"):
            c=d["sec"]["companies"][ticker]
            c["official_filing_bridge"]=bridge_history(ticker,c["history"],c["history_quality"],date)
        d["audits"]=build_audit_dossiers(
            json.loads((ROOT/"audits/evidence.json").read_text(encoding="utf-8")),
            d["sec"],dt.datetime.combine(date,dt.time.min,tzinfo=dt.timezone.utc))
        market=json.loads((ROOT/"market-auto.json").read_text(encoding="utf-8"))
        d["models"]=build_per_share(d["inputs"],d["audits"],market,date)
        return d
    def test_5_models_formula_recalculation_and_0_fixed_P0(self):
        r=build(self.fixture(),dt.date.today())
        self.assertEqual(set(r["issuers"]),{"ADBE","MSFT","V","MA","TXN"})
        self.assertEqual(r["original_P0_corrected"],6)
        self.assertEqual(r["original_P0_total"],6)
        # Original corrections and later filing-drift alerts are independent:
        # a newly filed 10-Q must never make historical remediations fail or
        # be silently suppressed just to satisfy a zero-P0 assertion.
        self.assertEqual(r["new_material_issues"],sum(
            x["severity"]=="P0" for x in r["issue_log"]))
        for ticker,entry in r["issuers"].items():
            sec_status=self.fixture()["audits"]["companies"][ticker]["filing_status"]
            if sec_status!="latest_filing_metadata_matches":
                self.assertTrue(any(
                    f["severity"]=="P0" and "SEC filing changed" in f["detail"]
                    for f in entry["findings"]),ticker)
        for ticker,x in r["issuers"].items():
            checks=[c for c in x["checks"] if c["name"].startswith("DCF arithmetic")]
            self.assertEqual(len(checks),3)
            self.assertTrue(all(c["pass"] for c in checks),ticker)
            self.assertFalse(x["valuation_approved"])
            self.assertEqual(x["P0"],0,(ticker,x["findings"],x["checks"]))
    def test_adobe_acquisition_reserve_is_enforced(self):
        d=self.fixture()
        d["inputs"]["companies"]["ADBE"]["scenarios"]["base"].pop("annual_acquisition_reinvestment_m")
        x=build(d,dt.date(2026,10,25))["issuers"]["ADBE"]
        self.assertGreater(x["P0"],0)
        self.assertTrue(any("acquisition" in c["name"].lower() and not c["pass"] for c in x["checks"]))
    def test_source_cash_reconciliation(self):
        r=build(self.fixture(),dt.date(2026,10,25))
        for ticker,text in (("ADBE","Adobe FY2025 CFO and CAPEX"),
                            ("MSFT","Microsoft reported FY2026 CFO"),
                            ("V","Visa 5Y issuer-filed CAPEX"),
                            ("MA","Mastercard 5Y reported GAAP"),
                            ("TXN","TI LTM 2026 GAAP")):
            self.assertTrue(any(text in x["name"] and x["pass"] for x in r["issuers"][ticker]["checks"]),(ticker,r["issuers"][ticker]["checks"]))
    def test_corrupted_visa_official_amount_blocks(self):
        d=self.fixture()
        d["sec"]["companies"]["V"]["history"][-1]["metrics"]["capex"]["value"]+=50_000_000
        r=build(d,dt.date(2026,10,25))
        self.assertGreater(r["issuers"]["V"]["P0"],0)
    def test_visa_share_delta_must_tie(self):
        d=self.fixture()
        d["inputs"]["companies"]["V"]["denominator"]["sept_Bdrop_total_m"]=.7
        r=build(d,dt.date(2026,10,25))
        self.assertGreater(r["issuers"]["V"]["P0"],0)
    def test_new_pending_acquisitions_flagged_without_ignoring_original_p0_fixes(self):
        r=build(self.fixture(),dt.date(2026,10,25))
        self.assertTrue(any("Topaz" in x["detail"] for x in r["issuers"]["ADBE"]["findings"]))
        self.assertTrue(any("Silicon Labs" in x["detail"] for x in r["issuers"]["TXN"]["findings"]))
    def test_mastercard_sector_cash_gap_is_visible(self):
        r=build(self.fixture(),dt.date(2026,10,25))
        self.assertTrue(any("exceeds payment sector" in x["detail"] for x in r["issuers"]["MA"]["findings"]))
    def test_microsoft_unsupported_cash_uplift_blocks(self):
        d=self.fixture()
        d["inputs"]["companies"]["MSFT"]["scenarios"]["base"]["owner_cf1_m"]=90000
        r=build(d,dt.date(2026,10,25))
        self.assertGreater(r["issuers"]["MSFT"]["P0"],0)
    def test_latest_microsoft_quarter_is_in_evidence_without_annualizing(self):
        d=self.fixture()
        ref=d["audits"]["companies"]["MSFT"]
        self.assertIn("msft-20260930.htm",ref["reference_filing"])
        self.assertEqual(ref["filing_status"],"latest_filing_metadata_matches")
        m=d["inputs"]["companies"]["MSFT"]
        self.assertEqual(m["denominator"]["anchor_date"],"2026-10-22")
        self.assertAlmostEqual(m["denominator"]["central_m"],7446.194552,places=5)
        # New quarterly results update source coverage, not FY2026 baseline.
        self.assertEqual(m["scenarios"]["base"]["owner_cf1_m"],51481)
    def test_scope_locked(self):
        d=self.fixture()
        d["inputs"]["companies"]["NEW"]={}
        with self.assertRaises(ValueError):build(d,dt.date(2026,10,25))

if __name__=="__main__":unittest.main()
