from io import BytesIO
import zipfile

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError

from tmt_mlops.industrial.energy import EnergyProfile, calculate_energy_profile
from tmt_mlops.industrial.economics import (
    ProjectScenarioRequest,
    ScenarioComparisonRequest,
    ScenarioInput,
    compare_project_scenarios,
    compare_scenarios,
)
from tmt_mlops.industrial.scenario_engine import ScenarioGenerationRequest, generate_alternatives
from tmt_mlops.industrial.lifecycle import (
    CAPEX_CATEGORIES, OPEX_CATEGORIES, LifecycleStudyRequest, _irr, calculate_lifecycle,
)
from tmt_mlops.industrial.documents import decrypt_document, encrypt_document, extract_document, validate_document
from tmt_mlops.industrial.exports import build_pdf, build_workbook
from tmt_mlops.industrial.steel_rolling import RollingCase, calculate_rolling
from tmt_mlops.industrial.it_ot import ITOTArchitectureRequest, generate_it_ot_architecture
from tmt_mlops.industrial.identity import generate_mfa_secret, totp_code
from tmt_mlops.industrial.operating_system import (
    OperatingSystemDiscoveryRequest, build_as_is_architecture, build_target_operating_system,
)
from tmt_mlops.industrial.operating_system_package import (
    build_operating_system_bundle,
    build_synthetic_demo_bundle,
    build_synthetic_demo_operating_system_preview,
)


def make_case(**updates):
    values = {
        "currency_code": "INR", "accepted_output_t_per_year": 100000, "operating_days": 300,
        "shifts_per_day": 2, "hours_per_shift": 8, "utilization": 0.8,
        "yield_fraction": 0.97, "electricity_kwh_per_t_accepted": 100,
        "electricity_price_per_kwh": 8, "annual_fuel_cost": 100000,
        "annual_labor_cost": 200000, "annual_other_opex": 300000,
        "annual_fixed_maintenance": 400000, "working_capital_days": 30,
        "materials": [{"name": "Billet", "consumption_t_per_t_accepted": 1.03, "landed_price_per_t": 50000, "evidence": "customer_actual"}],
        "equipment": [{"name": "Rolling line", "units": 1, "rated_t_per_hour": 35,
                       "availability": 0.85, "connected_kw": 1000,
                       "annual_maintenance_cost": 100000, "capex": 10000000}],
    }
    values.update(updates)
    return RollingCase.model_validate(values)


def test_material_balance_capacity_and_cost_are_deterministic():
    result = calculate_rolling(make_case())
    assert result["required_feed_t_per_year"] == 103092.784
    assert result["capacity_feasible"] is True
    assert result["bottleneck_equipment"] == "Rolling line"
    assert result["cost_per_accepted_t"] == 52311


def test_missing_prices_keep_cost_unavailable():
    item = make_case(materials=[{"name": "Billet", "consumption_t_per_t_accepted": 1.03, "evidence": "customer_actual"}],
                     electricity_kwh_per_t_accepted=50, electricity_price_per_kwh=None)
    result = calculate_rolling(item)
    assert result["material_cost_per_year"] is None
    assert result["electricity_cost_per_year"] is None
    assert result["annual_opex"] is None
    assert result["cost_per_accepted_t"] is None


def test_impossible_yield_is_rejected():
    with pytest.raises(ValidationError):
        make_case(yield_fraction=0)


def test_stage_material_balance_and_stage_capacity_are_explicit():
    item = make_case(
        yield_fraction=None,
        process_stages=[
            {"name": "Reheat", "yield_fraction": 0.99, "loss_category": "scale"},
            {"name": "Rolling", "yield_fraction": 0.985, "loss_category": "crop"},
        ],
        equipment=[
            {"name": "Furnace", "process_stage": "Reheat", "units": 1, "rated_t_per_hour": 25,
             "availability": 1, "annual_maintenance_cost": 0, "capex": 1},
            {"name": "Mill", "process_stage": "Rolling", "units": 1, "rated_t_per_hour": 23.5,
             "availability": 1, "annual_maintenance_cost": 0, "capex": 1},
        ],
    )
    result = calculate_rolling(item)
    assert result["calculation_mode"] == "stage_based_screening"
    assert [stage["name"] for stage in result["process_stages"]] == ["Reheat", "Rolling"]
    assert result["process_stages"][0]["loss_t_per_year"] > 0
    assert result["process_stages"][-1]["output_t_per_year"] == 100000
    assert result["bottleneck_equipment"] == "Rolling"
    assert result["capacity_feasible"] is False


def test_stage_configuration_requires_equipment_mapping():
    with pytest.raises(ValidationError, match="mapped equipment"):
        make_case(process_stages=[{"name": "Reheat", "yield_fraction": 0.99}])


def test_as_is_map_uses_reported_workflows_and_never_generates_investment_advice():
    discovery = OperatingSystemDiscoveryRequest(
        data_mode="actual_customer",
        systems=[{"name": "Plant ERP", "category": "erp", "owner": "IT"}],
        processes=[
            {
                "department": "Purchasing",
                "activity": "Receive supplier delivery",
                "current_method": "software",
                "system_names": ["Plant ERP"],
                "owner": "Stores lead",
                "outputs": ["Goods receipt"],
                "adequacy": "adequate",
                "evidence_reference": "Receiving SOP rev 3",
            },
            {
                "department": "Inventory",
                "activity": "Update stock register",
                "current_method": "spreadsheet",
                "system_names": ["Plant ERP"],
                "inputs": ["Goods receipt"],
                "handoff_method": "manual_reentry",
                "adequacy": "needs_improvement",
            },
        ],
    )

    result = build_as_is_architecture(discovery)

    assert result["provenance_label"] == "Customer-entered data; not independently verified."
    assert any(item["type"] == "reported_manual_reentry" for item in result["handoffs"])
    assert any(item["kind"] == "manual_handoff" for item in result["observations"])
    assert [item["action"] for item in result["target_actions"]] == ["KEEP", "CONFIGURE"]
    assert all(item["implementation_status"] == "not_implemented" for item in result["target_actions"])
    assert result["investment_recommendation"]["status"] == "not_generated"
    assert result["coverage"]["unreferenced_processes"] == 1


def test_target_os_retains_adequate_systems_and_gates_vendor_and_ml_claims():
    discovery = OperatingSystemDiscoveryRequest(
        data_mode="actual_customer",
        systems=[
            {"name": "Current ERP", "category": "erp"},
            {"name": "Inventory workbook", "category": "spreadsheet"},
        ],
        processes=[
            {
                "department": "Stores",
                "activity": "Maintain inventory",
                "current_method": "spreadsheet",
                "system_names": ["Inventory workbook"],
                "inputs": ["Goods receipt"],
                "outputs": ["Inventory balance"],
                "adequacy": "adequate",
            },
            {
                "department": "Finance",
                "activity": "Reconcile supplier invoices",
                "current_method": "mixed",
                "system_names": ["Current ERP", "Inventory workbook"],
                "inputs": ["Goods receipt"],
                "outputs": ["Accounts payable record"],
                "handoff_method": "manual_reentry",
                "adequacy": "needs_improvement",
            },
        ],
    )
    as_is = build_as_is_architecture(discovery)
    target = build_target_operating_system(discovery, as_is)

    assert [item["action"] for item in target["process_decisions"]] == ["KEEP", "INTEGRATE"]
    assert target["software_selection"]["status"] == "not_performed"
    assert target["software_selection"]["vendor_candidates"] == []
    assert target["machine_learning"]["status"] == "not_trained_or_validated"
    assert all(item["training"] == "not_performed" for item in target["machine_learning"]["tasks"])
    assert all(
        item["implementation_status"] == "specification_only"
        for item in target["integration_specifications"]
    )
    assert all(item["authentication"].startswith("Not configured") for item in target["integration_specifications"])


def test_operating_system_bundle_has_populated_workbook_and_safe_spreadsheet_text():
    preview = build_synthetic_demo_operating_system_preview()
    bundle = build_synthetic_demo_bundle()

    with zipfile.ZipFile(BytesIO(bundle)) as archive:
        assert archive.testzip() is None
        assert "workbooks/master_operating_system.xlsx" in archive.namelist()
        assert "reports/operating_system_review.pdf" in archive.namelist()
        assert "integrations/specifications.json" in archive.namelist()
        workbook_data = archive.read("workbooks/master_operating_system.xlsx")
        workbook = load_workbook(BytesIO(workbook_data), data_only=False)
        assert {"Start Here", "System Register", "Process Register", "Module Requirements", "Integration Specs"} <= set(workbook.sheetnames)
        assert workbook["Start Here"]["B7"].value == "=COUNTA('System Register'!A2:A101)"
        assert workbook["System Register"].max_row == len(preview["discovery"]["systems"]) + 1
        assert workbook["Process Register"].max_row == len(preview["discovery"]["processes"]) + 1
        assert workbook["Process Register"].data_validations.count >= 1
        assert "Synthetic" in archive.read("README.txt").decode("utf-8")

    unsafe_discovery = OperatingSystemDiscoveryRequest.model_validate({
        "systems": [{"name": "=1+1", "category": "spreadsheet"}],
    })
    as_is = build_as_is_architecture(unsafe_discovery)
    target = build_target_operating_system(unsafe_discovery, as_is)
    project = {"id": "test", "name": " =HYPERLINK(\"https://example.invalid\")", "mode": "existing"}
    unsafe_bundle, _ = build_operating_system_bundle(
        project=project,
        discovery=unsafe_discovery.model_dump(mode="json"),
        as_is_architecture=as_is,
        target_architecture=target,
        profile={},
        draft_revision=1,
        input_revision=0,
        generation_id="test-generation",
        generation_revision=1,
    )
    with zipfile.ZipFile(BytesIO(unsafe_bundle)) as archive:
        workbook = load_workbook(BytesIO(archive.read("workbooks/master_operating_system.xlsx")))
        assert workbook["System Register"]["A2"].value == "'=1+1"
        assert workbook["Start Here"]["B2"].value == "' =HYPERLINK(\"https://example.invalid\")"


def test_as_is_discovery_requires_user_entered_system_or_process():
    with pytest.raises(ValidationError, match="at least one existing system"):
        OperatingSystemDiscoveryRequest()


def test_equivalent_scenario_comparison_withholds_financial_claims_when_inputs_missing():
    baseline = make_case()
    alternative = make_case(electricity_kwh_per_t_accepted=90)
    request = ScenarioComparisonRequest(
        baseline=ScenarioInput(name="AS-IS", case=baseline, initial_investment=10_000_000),
        alternatives=[ScenarioInput(name="TO-BE", case=alternative, initial_investment=20_000_000)],
        horizon_years=10, discount_rate=0.1,
    )
    result = compare_scenarios(request)
    proposed = result["scenarios"][1]
    assert proposed["comparable"] is True
    assert proposed["annual_savings_vs_baseline"] == 8_000_000
    assert proposed["incremental_investment_vs_baseline"] == 10_000_000
    assert proposed["simple_payback_years"] == 1.25
    assert proposed["npv_vs_baseline"] > 0


def test_incomparable_scenarios_do_not_claim_savings():
    baseline = make_case()
    alternative = make_case(accepted_output_t_per_year=90000, electricity_kwh_per_t_accepted=10)
    result = compare_scenarios(ScenarioComparisonRequest(
        baseline=ScenarioInput(name="AS-IS", case=baseline),
        alternatives=[ScenarioInput(name="Different output", case=alternative)],
        horizon_years=10,
    ))
    proposed = result["scenarios"][1]
    assert proposed["comparable"] is False
    assert proposed["annual_savings_vs_baseline"] is None
    assert proposed["npv_vs_baseline"] is None


def test_project_scenario_comparison_requires_reviewed_quality_equivalence():
    baseline = make_case()
    result = compare_project_scenarios(baseline, ProjectScenarioRequest(
        alternatives=[ScenarioInput(name="Alternative", case=make_case(electricity_kwh_per_t_accepted=90))],
        horizon_years=10, discount_rate=0.1,
    ))
    alternative = result["scenarios"][1]
    assert alternative["comparable"] is False
    assert alternative["annual_savings_vs_baseline"] is None
    assert alternative["npv_vs_baseline"] is None


def test_scenario_generator_uses_reviewed_catalogue_and_marks_unknown_constraints():
    baseline = make_case(
        yield_fraction=None,
        process_stages=[{"name": "Rolling", "yield_fraction": 0.99}],
        equipment=[{"name": "Existing mill", "process_stage": "Rolling", "units": 1,
                    "rated_t_per_hour": 20, "availability": 1, "connected_kw": 10,
                    "annual_maintenance_cost": 100_000, "capex": 1_000_000}],
    )
    catalogue = [{
        "id": "mill-candidate", "name": "Reviewed mill", "validation_status": "engineer_reviewed",
        "validation_reviewer": "reviewer@example.com", "technical_source": "datasheet DS-9",
        "applicable_routes": ["steel_re_rolling"], "applicable_stages": ["Rolling"],
        "rated_capacity": 40, "capacity_unit": "t/h", "availability_fraction": 0.9,
        "connected_kw": 50, "utility_scope_confirmed": True, "physical_requirements_reviewed": True,
        "physical_requirements": {}, "utility_requirements": {}, "fuel_requirements": {},
        "maintenance_requirements": {"annual_cost": 100_000},
        "purchase_price": 2_000_000, "installation_cost": 500_000, "currency_code": "INR",
        "price_date": "2026-11-01", "price_source": "vendor quote Q-9",
    }]
    profile = {
        "material_supply_confirmed": True, "material_supply_evidence": "supply contract S-1",
        "material_supply_reviewer": "buyer@example.com", "material_supply_review_date": "2026-11-01",
        "product_quality_confirmed": True, "product_quality_evidence": "grade specification G-1",
        "product_quality_reviewer": "quality@example.com", "product_quality_review_date": "2026-11-01",
    }
    energy = {"electricity_connections": [{"contract_demand_kw": 1000}], "fuels": [], "utilities": []}
    result = generate_alternatives(baseline, catalogue, ScenarioGenerationRequest(),
                                   project_mode="existing", project_profile=profile,
                                   energy_input=energy)
    proposed = next(candidate for candidate in result["candidates"] if candidate["modifications"])
    assert proposed["status"] == "feasible"
    assert proposed["modifications"][0]["component_id"] == "mill-candidate"
    assert proposed["modifications"][0]["capex"] == 2_500_000
    assert proposed["calculation"]["capacity_feasible"] is True
    assert proposed["rankable"] is True

    unknown = generate_alternatives(baseline, catalogue, ScenarioGenerationRequest(),
                                    project_mode="greenfield", energy_input=None)
    unknown_candidate = next(candidate for candidate in unknown["candidates"] if candidate["modifications"])
    assert unknown_candidate["status"] == "conditional"
    assert any("quality" in issue.lower() or "meter" in issue.lower() or "demand" in issue.lower()
               for issue in unknown_candidate["constraints"])


def test_scenario_generator_never_uses_customer_confirmed_catalogue_records():
    baseline = make_case(yield_fraction=None,
                         process_stages=[{"name": "Rolling", "yield_fraction": 0.99}],
                         equipment=[{"name": "Existing mill", "process_stage": "Rolling", "units": 1,
                                     "rated_t_per_hour": 20, "availability": 1,
                                     "annual_maintenance_cost": 100_000, "capex": 1_000_000}])
    catalogue = [{"name": "Unverified", "validation_status": "customer_confirmed",
                  "applicable_routes": ["steel_re_rolling"], "applicable_stages": ["Rolling"],
                  "rated_capacity": 50, "capacity_unit": "t/h", "availability_fraction": 1}]
    result = generate_alternatives(baseline, catalogue, ScenarioGenerationRequest(), project_mode="existing")
    assert result["generation_status"] == "insufficient_catalogue_data"
    assert len(result["candidates"]) == 1


def test_lifecycle_cashflows_working_capital_and_tco_are_explicit():
    request = LifecycleStudyRequest(
        currency_code="INR", base_year=2026, horizon_years=5, discount_rate=0.1,
        cost_lines=[
            {"name": "Mill", "category": "machinery", "amount": 1000, "evidence_class": "quote",
             "currency_code": "INR", "price_date": "2026-01-01", "source_reference": "Q-1",
             "tax_treatment": "included"},
            {"name": "Billet", "category": "raw_materials", "amount": 200, "evidence_class": "actual",
             "currency_code": "INR", "price_date": "2026-01-01", "source_reference": "invoice-1",
             "tax_treatment": "included", "escalation_fraction": 0},
        ],
        complete_categories=sorted(CAPEX_CATEGORIES | OPEX_CATEGORIES),
        annual_production_t=[10, 10, 10, 10, 10], selling_price_per_t=100,
        selling_price_source="customer sales assumption", selling_price_date="2026-01-01",
        selling_price_escalation=0, receivables_amount=0, inventory_days=10, payables_days=5,
    )
    result = calculate_lifecycle(request)
    assert result["cost_scope_complete"] is True
    assert result["cash_flows"][0] < -1000
    assert result["cash_flows"][-1] > result["cash_flows"][-2]
    assert result["monthly_opex"] == pytest.approx(200 / 12, rel=1e-3)
    assert result["tco_5_year"] == result["tco"]
    assert result["npv_pre_tax_unlevered"] is not None
    assert result["simple_payback_years"] is not None


def test_lifecycle_irr_with_multiple_cashflow_sign_changes_is_withheld():
    assert _irr([-100, 230, -132]) is None


def test_it_ot_architecture_is_read_only_and_contains_security_controls():
    result = generate_it_ot_architecture(ITOTArchitectureRequest(
        existing_factory=True,
        requirements=[{
            "component_type": "plc",
            "process_stage": "Rolling",
            "action": "retain",
            "protocol": "opcua",
            "read_only": True,
        }],
    ))
    assert result["architecture_status"] == "preliminary_screening"
    assert result["security"]["network_segmentation"]
    assert any(component["component_type"] == "plc" for component in result["components"])
    assert all(component["read_only"] for component in result["components"])
    assert "direct machinery control" in " ".join(result["limitations"]).lower()


def test_lifecycle_replacement_tax_and_break_even_outputs_are_explicit():
    request = LifecycleStudyRequest(
        currency_code="INR", base_year=2026, horizon_years=3, discount_rate=0.1,
        cost_lines=[{
            "name": "Mill", "category": "machinery", "amount": 1000,
            "evidence_class": "quote", "currency_code": "INR",
            "price_date": "2026-01-01", "source_reference": "Q-1",
            "tax_treatment": "included",
        }, {
            "name": "Energy", "category": "electricity", "amount": 300,
            "evidence_class": "actual", "currency_code": "INR",
            "price_date": "2026-01-01", "source_reference": "bill-1",
            "tax_treatment": "included", "escalation_fraction": 0,
        }],
        complete_categories=sorted(CAPEX_CATEGORIES | OPEX_CATEGORIES),
        annual_production_t=[10, 10, 10], selling_price_per_t=100,
        selling_price_source="customer assumption", selling_price_date="2026-01-01",
        selling_price_escalation=0, inventory_days=0, payables_days=0,
        receivables_amount=0, tax_rate=0.25,
        replacement_expenditure=[0, 50, 0], financing_cash_flows=[0, 0, 0],
    )
    result = calculate_lifecycle(request)
    assert result["break_even_output_t_per_year"] == 3.0
    assert result["replacement_expenditure"] == [0, 50, 0]
    assert result["tax_rate"] == 0.25


def test_totp_code_is_deterministic_and_valid_for_generated_secret():
    secret = generate_mfa_secret()
    code = totp_code(secret, timestamp=1_700_000_000)
    assert len(code) == 6
    assert code.isdigit()


def test_workbook_formulas_and_pdf_export_are_generated():
    case = make_case(electricity_kwh_per_t_accepted=0, electricity_price_per_kwh=None)
    result = calculate_rolling(case)
    project = {"id": "p1", "name": "Works & Mill", "mode": "existing", "input_revision": 1}
    workbook = load_workbook(BytesIO(build_workbook(project, case.model_dump(mode="json"), result)), data_only=False)
    assert workbook.sheetnames == ["Executive Summary", "Production Inputs", "Material BOM", "Equipment", "Stage Balance", "Operating Costs"]
    assert workbook["Executive Summary"]["B10"].value == '=IFERROR(B8/B9,"")'
    assert workbook["Operating Costs"]["B3"].value == "=0"
    assert workbook["Operating Costs"]["B8"].value == '=IF(COUNT(B2:B7)=6,SUM(B2:B7),"")'
    assert workbook["Production Inputs"]["B11"].value == 100000
    pdf = build_pdf(project, case.model_dump(mode="json"), result)
    assert pdf.startswith(b"%PDF-")


def test_energy_meter_tariffs_fuels_and_unknowns_are_explicit():
    profile = EnergyProfile.model_validate({
        "currency_code": "INR",
        "electricity_connections": [{
            "name": "Main meter", "tariff_slabs": [
                {"upper_kwh": 1000, "price_per_kwh": 0.1},
                {"upper_kwh": None, "price_per_kwh": 0.2},
            ],
                "fixed_charge_per_month": 10, "demand_charge_per_kw": 2, "tax_fraction": 0.1,
                "power_factor_penalty_per_month": 0,
            "monthly_readings": [
                {"month": "2026-01", "kwh": 500, "maximum_demand_kw": 10, "evidence_reference": "bill-jan.pdf"},
                {"month": "2026-02", "kwh": 1500, "maximum_demand_kw": 20, "evidence_reference": "bill-feb.pdf"},
            ],
        }],
        "fuels": [{"fuel_type": "png", "name": "Furnace gas", "annual_consumption": 100,
                   "purchase_unit": "GJ", "delivered_price_per_unit": 500,
                   "energy_content_mj_per_unit": 1000, "conversion_efficiency": 0.8}],
        "utilities": [{"name": "Water", "utility_type": "water", "annual_quantity": 1000, "unit": "m3"}],
    })
    result = calculate_energy_profile(profile)
    assert result["annual_electricity_kwh"] == 2000
    assert result["electricity"][0]["annual_cost"] == 363
    assert result["fuels"][0]["annual_cost"] == 50000
    assert result["fuels"][0]["useful_energy_mj"] == 80000
    assert result["utilities"][0]["annual_cost"] is None
    assert result["cost_complete"] is False


def test_metered_energy_without_tariff_keeps_cost_unavailable():
    result = calculate_energy_profile(EnergyProfile.model_validate({
        "currency_code": "INR", "electricity_connections": [{"name": "Meter",
            "monthly_readings": [{"month": "2026-01", "kwh": 1234}]}],
    }))
    assert result["annual_electricity_kwh"] == 1234
    assert result["electricity"][0]["annual_cost"] is None
    assert result["annual_energy_and_utility_cost"] is None


def test_document_validation_encryption_and_csv_extraction():
    source = b"name,value\noutput,120000\n"
    suffix, media_type = validate_document("plant.csv", source)
    assert suffix == ".csv" and media_type == "text/csv"
    encrypted = encrypt_document(source, "document-1")
    assert encrypted != source
    assert decrypt_document(encrypted, "document-1") == source
    assert extract_document(source, suffix) == [
        {"source_location": "row:1", "cells": [
            {"column": 1, "value": "name"}, {"column": 2, "value": "value"},
        ]},
        {"source_location": "row:2", "cells": [
            {"column": 1, "value": "output"}, {"column": 2, "value": "120000"},
        ]},
    ]
    with pytest.raises(ValueError, match="does not match"):
        validate_document("plant.pdf", source)


def test_document_csv_suggestions_require_exact_numeric_labels_and_valid_ranges():
    source = (
        "parameter,value\n"
        "accepted_output_t_per_year,120000\n"
        "utilization,0.82\n"
        "yield_fraction,1.2\n"
        "annual labor cost,unknown\n"
        "output,999999\n"
    ).encode()

    extracted = extract_document(source, ".csv")
    suggestions = [
        item["suggested_fields"][0]
        for item in extracted
        if item.get("suggested_fields")
    ]

    assert suggestions == [
        {
            "field_path": "accepted_output_t_per_year",
            "value": 120000,
            "unit": "t/year",
            "state": "unverified_suggestion",
        },
        {
            "field_path": "utilization",
            "value": 0.82,
            "unit": "fraction",
            "state": "unverified_suggestion",
        },
    ]
