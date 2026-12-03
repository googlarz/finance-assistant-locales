"""
Tests for Canadian (ca) locale: tax calculations, filing deadlines, CPP/EI, and claims.
"""
import sys
import os
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ca"))

from context import LocaleContext, ChildInfo
import ca as locale_ca
from ca.tax_rules import get_tax_year_rules, normalize_province, SUPPORTED_YEARS
from ca.tax_calculator import calculate_tax
from ca.social_contributions import calculate_social_contributions
from ca.tax_dates import get_filing_deadlines
from ca.claim_rules import generate_ca_claims


# ── Tax calculation tests ───────────────────────────────────────────────────

def test_single_employed_ontario_60k_2024():
    """Verify $60,000 gross in Ontario for 2024 (including Line 22215 enhanced CPP deduction)."""
    ctx = LocaleContext(tax_year=2024, employment_type="employed", annual_gross=60000.0, region="ON")
    res = calculate_tax(ctx)

    assert res["gross"] == 60000.0
    assert res["breakdown"]["cpp_enhanced_deduction"] == pytest.approx(565.0, abs=0.05)
    assert res["taxable_income"] == pytest.approx(59435.0, abs=0.05)
    assert res["federal_tax"] == pytest.approx(5971.88, abs=2)
    assert res["provincial_tax"] == pytest.approx(3111.33, abs=2)
    assert res["tax"] == pytest.approx(9083.21, abs=2)
    assert res["cpp_employee"] == pytest.approx(3361.75, abs=0.05)
    assert res["ei_employee"] == pytest.approx(996.0, abs=0.05)
    assert res["net"] < res["gross"]
    assert res["effective_rate"] == pytest.approx(res["tax"] / res["gross"], abs=0.001)


def test_province_awareness_all_13_jurisdictions():
    """Every Canadian province and territory must calculate tax without errors."""
    provinces = ["AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"]
    for prov in provinces:
        ctx = LocaleContext(tax_year=2024, employment_type="employed", annual_gross=75000.0, region=prov)
        res = calculate_tax(ctx)
        assert res["province"] == prov
        assert res["tax"] > 0
        assert res["net"] < res["gross"]
        assert 0 < res["effective_rate"] < 0.50
        assert 0 < res["marginal_rate"] < 0.60


def test_quebec_abatement_applies_to_qc_only():
    """Quebec residents receive the 16.5% federal tax abatement."""
    ctx_qc = LocaleContext(tax_year=2024, employment_type="employed", annual_gross=70000.0, region="QC")
    res_qc = calculate_tax(ctx_qc)

    ctx_on = LocaleContext(tax_year=2024, employment_type="employed", annual_gross=70000.0, region="ON")
    res_on = calculate_tax(ctx_on)

    assert res_qc["breakdown"]["federal_abatement"] > 0
    assert res_on["breakdown"]["federal_abatement"] == 0.0
    # Net federal tax for QC should be lower than ON due to abatement
    assert res_qc["federal_tax"] < res_on["federal_tax"]


def test_ontario_surtax_and_health_premium():
    """High earners in Ontario pay provincial surtax and Ontario Health Premium."""
    ctx = LocaleContext(tax_year=2024, employment_type="employed", annual_gross=120000.0, region="ON")
    res = calculate_tax(ctx)

    assert res["breakdown"]["ontario_surtax"] > 0
    assert res["breakdown"]["ontario_health_premium"] == 750.0  # $750 for $72k-$200k bracket


def test_bc_tax_reduction():
    """Modest income earners in BC receive the BC Tax Reduction."""
    ctx_modest = LocaleContext(tax_year=2024, employment_type="employed", annual_gross=24000.0, region="BC")
    res_modest = calculate_tax(ctx_modest)

    assert res_modest["breakdown"]["provincial_tax_reduction"] > 0


def test_year_2025_federal_rate_reduction():
    """2025 lowest federal rate is 14.5% compared to 15.0% in 2024."""
    ctx_2024 = LocaleContext(tax_year=2024, employment_type="employed", annual_gross=50000.0, region="AB")
    res_2024 = calculate_tax(ctx_2024)

    ctx_2025 = LocaleContext(tax_year=2025, employment_type="employed", annual_gross=50000.0, region="AB")
    res_2025 = calculate_tax(ctx_2025)

    # Federal tax should be lower in 2025 for identical gross income
    assert res_2025["federal_tax"] < res_2024["federal_tax"]


def test_year_2026_lowest_rate_14_percent():
    """2026 lowest federal rate is 14.0%."""
    ctx_2026 = LocaleContext(tax_year=2026, employment_type="employed", annual_gross=50000.0, region="AB")
    res_2026 = calculate_tax(ctx_2026)

    ctx_2025 = LocaleContext(tax_year=2025, employment_type="employed", annual_gross=50000.0, region="AB")
    res_2025 = calculate_tax(ctx_2025)

    assert res_2026["federal_tax"] < res_2025["federal_tax"]


# ── Social contributions tests ──────────────────────────────────────────────

def test_social_contributions_cpp_and_ei():
    """Check standard CPP and EI contribution caps."""
    soc_2024 = calculate_social_contributions(80000.0, 2024, province="ON")
    assert soc_2024["cpp_employee"] == 3867.50
    assert soc_2024["cpp2_employee"] == 188.00
    assert soc_2024["ei_employee"] == 1049.12
    assert soc_2024["total_employee"] == pytest.approx(3867.50 + 188.00 + 1049.12, abs=0.01)


def test_social_contributions_self_employed_double_cpp():
    """Self-employed individuals pay both employee and employer portions of CPP."""
    soc_se = calculate_social_contributions(50000.0, 2024, province="ON", self_employed=True)
    soc_ee = calculate_social_contributions(50000.0, 2024, province="ON", self_employed=False)

    assert soc_se["cpp_employee"] == pytest.approx(soc_ee["cpp_employee"] * 2, abs=0.05)
    assert soc_se["ei_employee"] == 0.0  # Optional for SE filers


# ── Filing deadlines tests ──────────────────────────────────────────────────

def test_filing_deadlines_present():
    """Ensure standard deadlines for individuals, self-employed, and RRSP are returned."""
    deadlines = get_filing_deadlines(2024)
    assert len(deadlines) >= 3

    types = {d["type"] for d in deadlines}
    assert "standard_individual" in types
    assert "self_employed_filing" in types
    assert "rrsp_contribution" in types

    for d in deadlines:
        assert "label" in d and d["label"]
        assert "deadline" in d and len(d["deadline"]) == 10
        assert "notes" in d and d["notes"]


# ── Claims tests ────────────────────────────────────────────────────────────

def test_claims_discovery_employed_profile():
    """Generate tax claims for an employed individual."""
    ctx = LocaleContext(
        tax_year=2024,
        employment_type="employed",
        annual_gross=65000.0,
        region="ON",
        children=[ChildInfo(birth_year=2018, childcare=True, childcare_annual_cost=6000.0)],
        union_dues=1200.0,
    )
    claims = generate_ca_claims(ctx)
    claim_ids = {c["id"] for c in claims}

    assert "federal_basic_personal_amount" in claim_ids
    assert "on_basic_personal_amount" in claim_ids
    assert "canada_employment_amount" in claim_ids
    assert "child_care_expenses" in claim_ids
    assert "union_professional_dues" in claim_ids

    # Check status of discovered claims
    for c in claims:
        assert c["status"] in ("ready", "needs_input", "needs_evidence", "detected")
        assert c["confidence"] in ("Definitive", "Likely", "Debatable")


# ── Locale interface tests ──────────────────────────────────────────────────

def test_ca_metadata():
    assert locale_ca.LOCALE_CODE == "ca"
    assert locale_ca.LOCALE_NAME == "Canada"
    assert locale_ca.SUPPORTED_YEARS == [2024, 2025, 2026]
    assert locale_ca.CURRENCY == "CAD"


# ── QA regression tests (CRA statutory accuracy) ────────────────────────────

def test_2026_rrsp_dollar_limit():
    """2026 CRA RRSP annual dollar limit must be $33,810 (not $33,140)."""
    rules_2026 = get_tax_year_rules(2026)
    assert rules_2026["rrsp_dollar_limit"] == 33810.0

    # High earner RRSP opportunity claim should cap at $33,810 in 2026
    ctx = LocaleContext(tax_year=2026, employment_type="employed", annual_gross=250000.0, region="ON")
    claims = generate_ca_claims(ctx)
    rrsp_claim = next(c for c in claims if c["id"] == "rrsp_deduction_opportunity")
    assert rrsp_claim["amount_estimate"] == 33810.0


def test_2026_nl_basic_personal_amount():
    """2026 NL statutory Basic Personal Amount is $13,094 (not the July prorated $15,000)."""
    rules_2026 = get_tax_year_rules(2026)
    assert rules_2026["provinces"]["NL"]["bpa"] == 13094.0


def test_2026_quebec_indexation_parameters():
    """2026 Revenu Quebec uses 2.05% indexation: BPA $18,952 and brackets $54,345 / $108,680 / $132,245."""
    qc_2026 = get_tax_year_rules(2026)["provinces"]["QC"]
    assert qc_2026["bpa"] == 18952.0
    assert [b["to"] for b in qc_2026["brackets"]] == [54345.0, 108680.0, 132245.0, None]


@pytest.mark.parametrize("year,expected_dtc", [(2024, 9872.0), (2025, 10138.0), (2026, 10341.0)])
def test_disability_tax_credit_claim_amount(year, expected_dtc):
    """Disability Tax Credit (Line 31600) must return statutory federal disability amount."""
    ctx = LocaleContext(
        tax_year=year,
        employment_type="employed",
        annual_gross=65000.0,
        region="ON",
        disability_grade=50,
    )
    claims = generate_ca_claims(ctx)
    dtc = next(c for c in claims if c["id"] == "disability_tax_credit")
    assert dtc["amount_estimate"] == expected_dtc
    assert dtc["status"] == "needs_evidence"


def test_disability_grade_none_does_not_raise():
    """Passing disability_grade=None must not raise TypeError."""
    ctx = LocaleContext(tax_year=2024, employment_type="employed", annual_gross=65000.0, region="ON")
    ctx.disability_grade = None
    claims = generate_ca_claims(ctx)
    assert all(c["id"] != "disability_tax_credit" for c in claims)


def test_enhanced_cpp_and_cpp2_deduction_reduces_taxable_income():
    """Enhanced CPP (1%) and CPP2 (4%) must be deducted from taxable income (Line 22215)."""
    # At $75,000 in 2024: enhanced CPP = 650, CPP2 = 188 -> total Line 22215 deduction = 838
    ctx = LocaleContext(tax_year=2024, employment_type="employed", annual_gross=75000.0, region="BC")
    res = calculate_tax(ctx)
    assert res["breakdown"]["cpp_enhanced_deduction"] == pytest.approx(838.0, abs=0.05)
    assert res["taxable_income"] == pytest.approx(74162.0, abs=0.05)


def test_quebec_social_contributions_ei_summary_uses_qc_rate():
    """Quebec EI summary block should reflect the reduced QC EI rate and cap."""
    soc_qc = calculate_social_contributions(70000.0, 2024, province="QC")
    assert soc_qc["ei"]["employee_share"] == 0.0132
    assert soc_qc["ei"]["annual_max"] == 834.24
    assert soc_qc["ei"]["amount"] == 834.24
    assert soc_qc["qpip_employee"] == pytest.approx(345.80, abs=0.01)


def test_quebec_tp1_worker_deduction_and_bpa_credit():
    """Quebec provincial tax applies TP-1 Line 201 worker deduction and Line 350 BPA credit."""
    ctx = LocaleContext(tax_year=2024, employment_type="employed", annual_gross=70000.0, region="QC")
    res = calculate_tax(ctx)
    # 70,000 - 710 (Line 248) - 1,380 (Line 201) = 67,910 QC taxable
    # 51,780*14% + 16,130*19% - 18,056*14% = 10,313.90 - 2,527.84 = 7,786.06
    assert res["federal_tax"] == pytest.approx(6561.06, abs=1.0)
    assert res["provincial_tax"] == pytest.approx(7786.06, abs=1.0)


def test_fhsa_deduction_applied_in_calculator():
    """FHSA contributions (Line 20805) reduce taxable income up to the $8,000 annual cap."""
    ctx_base = LocaleContext(tax_year=2026, employment_type="employed", annual_gross=80000.0, region="ON")
    ctx_fhsa = LocaleContext(
        tax_year=2026,
        employment_type="employed",
        annual_gross=80000.0,
        region="ON",
        extra={"fhsa_contribution": 10000.0},  # capped at $8,000
    )
    res_base = calculate_tax(ctx_base)
    res_fhsa = calculate_tax(ctx_fhsa)
    assert res_base["taxable_income"] - res_fhsa["taxable_income"] == pytest.approx(8000.0, abs=0.01)
    assert res_fhsa["tax"] < res_base["tax"]


def test_effective_rate_uses_total_income_with_side_income():
    """Effective rate must divide total tax by total_income (gross + side_income), not gross alone."""
    ctx = LocaleContext(tax_year=2024, employment_type="employed", annual_gross=50000.0, side_income=50000.0, region="ON")
    res = calculate_tax(ctx)
    assert res["effective_rate"] == pytest.approx(res["tax"] / 100000.0, abs=0.0005)


def test_manitoba_2025_bpa_phaseout_and_yukon_bpa_taper():
    """Manitoba 2025+ phases out BPA from $200k to $400k; Yukon mirrors federal BPA taper."""
    ctx_mb_low = LocaleContext(tax_year=2025, employment_type="employed", annual_gross=100000.0, region="MB")
    ctx_mb_high = LocaleContext(tax_year=2025, employment_type="employed", annual_gross=450000.0, region="MB")
    res_mb_low = calculate_tax(ctx_mb_low)
    res_mb_high = calculate_tax(ctx_mb_high)
    # Above $400k, MB BPA is 0, so provincial NRTC only covers base CPP + EI
    assert res_mb_high["breakdown"]["provincial_nrtc"] < res_mb_low["breakdown"]["provincial_nrtc"]

    ctx_yt_low = LocaleContext(tax_year=2025, employment_type="employed", annual_gross=100000.0, region="YT")
    ctx_yt_high = LocaleContext(tax_year=2025, employment_type="employed", annual_gross=300000.0, region="YT")
    res_yt_low = calculate_tax(ctx_yt_low)
    res_yt_high = calculate_tax(ctx_yt_high)
    assert res_yt_high["breakdown"]["provincial_nrtc"] < res_yt_low["breakdown"]["provincial_nrtc"]


def test_provenance_matches_tax_and_social_rules():
    """Programmatically verify every structured value in ca/provenance.json matches code."""
    import json
    from ca.tax_rules import TAX_YEAR_RULES
    from ca.social_contributions import CPP_EI_RULES

    prov_path = os.path.join(os.path.dirname(__file__), "..", "ca", "provenance.json")
    with open(prov_path, encoding="utf-8") as f:
        prov = json.load(f)

    rules = prov["rules"]

    # Federal brackets & bottom rate
    for year in SUPPORTED_YEARS:
        entry = rules[f"federal_brackets_{year}"]
        brackets = TAX_YEAR_RULES[year]["federal_brackets"]
        assert [b["to"] for b in brackets[:-1]] == entry["value"]
        assert brackets[0]["rate"] == entry["bottom_rate"]

    # Federal scalar rules
    for year in SUPPORTED_YEARS:
        y = str(year)
        r = TAX_YEAR_RULES[year]
        assert r["federal_bpa_max"] == rules["federal_bpa"]["values"][y]["max"]
        assert r["federal_bpa_min"] == rules["federal_bpa"]["values"][y]["min"]
        assert r["canada_employment_amount_max"] == rules["canada_employment_amount"]["values"][y]
        assert r["disability_amount"] == rules["disability_amount_line_31600"]["values"][y]
        assert r["rrsp_dollar_limit"] == rules["rrsp_dollar_limit"]["values"][y]
        assert r["tfsa_limit"] == rules["tfsa_limit"]["values"][y]
        assert r["fhsa_limit"] == rules["fhsa_limit"]["values"][y]

    # Social contributions
    for year in SUPPORTED_YEARS:
        y = str(year)
        s = CPP_EI_RULES[year]
        cpp_p = rules["cpp_and_cpp2"]["values"][y]
        assert s["cpp_ympe"] == cpp_p["ympe"]
        assert s["cpp2_yampe"] == cpp_p["yampe"]
        assert s["cpp_employee_rate"] == cpp_p["rate"]
        assert s["cpp_max_contribution"] == cpp_p["max"]
        assert s["cpp2_max_contribution"] == cpp_p["cpp2_max"]

        qpp_p = rules["qpp_and_qpp2"]["values"][y]
        assert s["qpp_employee_rate"] == qpp_p["rate"]
        assert s["qpp_max_contribution"] == qpp_p["max"]
        assert s["qpp2_max_contribution"] == qpp_p["qpp2_max"]

        ei_p = rules["ei_premiums"]["values"][y]
        assert s["ei_max_insurable"] == ei_p["max_insurable"]
        assert s["ei_employee_rate"] == ei_p["rate"]
        assert s["ei_max_employee_premium"] == ei_p["max"]
        assert s["ei_qc_employee_rate"] == ei_p["qc_rate"]
        assert s["ei_qc_max_employee_premium"] == ei_p["qc_max"]

        qpip_p = rules["qpip_premiums"]["values"][y]
        assert s["qpip_max_insurable"] == qpip_p["max_insurable"]
        assert s["qpip_employee_rate"] == qpip_p["rate"]
        assert s["qpip_max_employee_premium"] == qpip_p["max"]

    # All 13 provinces and territories
    for prov_code in ["AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"]:
        prov_entry = rules[f"province_{prov_code.lower()}"]["values"]
        for year in SUPPORTED_YEARS:
            y = str(year)
            p = TAX_YEAR_RULES[year]["provinces"][prov_code]
            expected = prov_entry[y]
            assert p["bpa"] == expected["bpa"], f"{prov_code} {year} BPA mismatch"
            assert [b["to"] for b in p["brackets"][:-1]] == expected["brackets_to"], f"{prov_code} {year} brackets mismatch"
            assert [b["rate"] for b in p["brackets"]] == expected["rates"], f"{prov_code} {year} rates mismatch"
            if prov_code == "ON":
                assert p["surtax"]["threshold_1"] == expected["surtax_t1"]
                assert p["surtax"]["threshold_2"] == expected["surtax_t2"]
                assert p["tax_reduction"]["basic"] == expected["tax_reduction_basic"]
            elif prov_code == "BC":
                assert p["tax_reduction"]["max_reduction"] == expected["tax_reduction_max"]
                assert p["tax_reduction"]["phase_out_start"] == expected["tax_reduction_start"]
            elif prov_code == "QC":
                assert p["worker_deduction_max"] == expected["worker_deduction_max"]
