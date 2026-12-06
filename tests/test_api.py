import base64
import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from tmt_mlops.industrial.lifecycle import CAPEX_CATEGORIES, OPEX_CATEGORIES
from tmt_mlops.api.main import app
from tmt_mlops.db.models import Base
from tmt_mlops.db.session import get_engine, get_session_factory


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'industrial-test.db'}")
    get_session_factory.cache_clear()
    get_engine.cache_clear()
    yield
    get_session_factory.cache_clear()
    get_engine.cache_clear()


def test_health_and_process_catalog():
    with TestClient(app) as client:
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").json()["service"] == "industrial-os-designer"
        catalog = client.get("/api/v1/processes").json()["processes"]
        assert next(p for p in catalog if p["name"] == "Steel re-rolling")["status"] == "stage_based_screening"
        assert client.get("/api/v1/predict").status_code == 404


def test_production_readiness_requires_scanner_and_persistent_document_storage(
    monkeypatch, tmp_path,
):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("INDUSTRIAL_OS_DEMO_PREVIEW", raising=False)
    monkeypatch.setenv(
        "DOCUMENT_ENCRYPTION_KEY",
        base64.urlsafe_b64encode(b"x" * 32).decode("ascii"),
    )
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path))
    monkeypatch.delenv("CLAMAV_HOST", raising=False)
    monkeypatch.setattr("tmt_mlops.api.main.os.path.ismount", lambda _: True)
    Base.metadata.create_all(bind=get_engine())

    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503


def test_demo_preview_is_ready_without_document_services_and_disables_writes(
    monkeypatch, tmp_path,
):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_SECRET", "test-demo-preview-auth-secret-32-chars")
    monkeypatch.delenv("INDUSTRIAL_OS_DEMO_PREVIEW", raising=False)
    monkeypatch.delenv("ALLOW_ORGANIZATION_REGISTRATION", raising=False)
    with TestClient(app) as client:
        owner = client.post("/api/v1/auth/register", json={
            "organization_name": "Preview Org", "email": "preview@example.com",
            "password": "preview-long-password-123",
        }).json()
        client.headers["Authorization"] = f"Bearer {owner['access_token']}"
        project = client.post("/api/v1/projects", json={"name": "Preview", "mode": "existing"}).json()

        monkeypatch.setenv("APP_ENV", "production")
        monkeypatch.setenv("INDUSTRIAL_OS_DEMO_PREVIEW", "true")
        monkeypatch.setenv("ALLOW_ORGANIZATION_REGISTRATION", "true")
        monkeypatch.setenv(
            "DOCUMENT_ENCRYPTION_KEY",
            base64.urlsafe_b64encode(b"x" * 32).decode("ascii"),
        )
        monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path / "not-mounted"))
        monkeypatch.delenv("CLAMAV_HOST", raising=False)

        readiness = client.get("/health/ready")
        assert readiness.status_code == 200
        assert readiness.json()["deployment_mode"] == "demo_preview"
        denied_registration = client.post("/api/v1/auth/register", json={
            "organization_name": "Blocked Org", "email": "blocked@example.com",
            "password": "blocked-long-password-123",
        })
        assert denied_registration.status_code == 403
        denied_upload = client.post(
            f"/api/v1/projects/{project['id']}/documents?filename=plant.csv",
            content=b"field,value\noutput,1\n",
            headers={"Content-Type": "text/csv"},
        )
        assert denied_upload.status_code == 403


def test_project_create_and_calculation():
    case = {
        "currency_code": "INR", "accepted_output_t_per_year": 100000, "operating_days": 300,
        "shifts_per_day": 2, "hours_per_shift": 8, "utilization": 0.8,
        "yield_fraction": 0.97, "electricity_kwh_per_t_accepted": 0,
        "electricity_price_per_kwh": 0, "annual_fuel_cost": 0,
        "annual_labor_cost": 0, "annual_other_opex": 0,
        "annual_fixed_maintenance": 0, "working_capital_days": 30,
        "materials": [{"name": "Billet", "consumption_t_per_t_accepted": 1.03, "landed_price_per_t": 50000, "evidence": "customer_actual"}],
        "equipment": [{"name": "Rolling line", "units": 1, "rated_t_per_hour": 35,
                       "availability": 0.85, "connected_kw": 0, "annual_maintenance_cost": 0, "capex": 1000000}],
    }
    with TestClient(app) as client:
        credentials = client.post("/api/v1/auth/register", json={
            "organization_name": "Test Organization", "email": "admin@example.com",
            "password": "long-test-password-123",
        })
        assert credentials.status_code == 200, credentials.text
        client.headers["Authorization"] = f"Bearer {credentials.json()['access_token']}"
        project = client.post("/api/v1/projects", json={"name": "Test line", "mode": "greenfield"}).json()
        response = client.post(f"/api/v1/projects/{project['id']}/calculate", json=case)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["capacity_feasible"]
        assert result["required_feed_t_per_year"] == 103092.784
        assert result["cost_per_accepted_t"] == 51500
        assert result["project"]["calculation_version"] == "steel-rolling-screening-0.2.0"
        saved = client.get(f"/api/v1/projects/{project['id']}").json()
        assert saved["inputs"]["yield_fraction"] == 0.97
        assert saved["input_revision"] == 1
        history = client.get(f"/api/v1/projects/{project['id']}/calculations").json()["calculations"]
        assert len(history) == 1 and history[0]["input_revision"] == 1
        assert history[0]["result"]["architecture"]["design_status"] == "preliminary_screening"
        case["yield_fraction"] = 0.96
        second = client.post(f"/api/v1/projects/{project['id']}/calculate", json=case)
        assert second.status_code == 200
        revisions = client.get(f"/api/v1/projects/{project['id']}/calculations").json()["calculations"]
        assert [entry["input_revision"] for entry in revisions] == [2, 1]
        assert revisions[0]["input_snapshot"]["yield_fraction"] == 0.96
        assert revisions[1]["input_snapshot"]["yield_fraction"] == 0.97


def test_scenario_snapshot_and_exports():
    case = {
        "currency_code": "INR", "accepted_output_t_per_year": 100000, "operating_days": 300,
        "shifts_per_day": 2, "hours_per_shift": 8, "utilization": 0.8,
        "yield_fraction": 0.97, "electricity_kwh_per_t_accepted": 100,
        "electricity_price_per_kwh": 8, "annual_fuel_cost": 100000,
        "annual_labor_cost": 200000, "annual_other_opex": 300000,
        "annual_fixed_maintenance": 400000, "working_capital_days": 30,
        "materials": [{"name": "Billet", "consumption_t_per_t_accepted": 1.03,
                       "landed_price_per_t": 50000, "evidence": "customer_actual"}],
        "equipment": [{"name": "Rolling line", "units": 1, "rated_t_per_hour": 35,
                       "availability": 0.85, "connected_kw": 1000,
                       "annual_maintenance_cost": 100000, "capex": 10000000}],
    }
    with TestClient(app) as client:
        credentials = client.post("/api/v1/auth/register", json={
            "organization_name": "Export Organization", "email": "export@example.com",
            "password": "another-long-test-password",
        })
        assert credentials.status_code == 200, credentials.text
        client.headers["Authorization"] = f"Bearer {credentials.json()['access_token']}"
        project = client.post("/api/v1/projects", json={"name": "Export test", "mode": "existing"}).json()
        pid = project["id"]
        assert client.post(f"/api/v1/projects/{pid}/calculate", json=case).status_code == 200
        alternative = {**case, "electricity_kwh_per_t_accepted": 90,
                       "equipment": [{**case["equipment"][0], "capex": 20000000}]}
        compare = client.post(f"/api/v1/projects/{pid}/scenarios/compare", json={
            "alternatives": [{"name": "Lower energy", "case": alternative,
                              "initial_investment": 20000000, "investment_evidence": "vendor_quote"}],
            "baseline_initial_investment": 10000000,
            "baseline_investment_evidence": "invoice", "horizon_years": 10, "discount_rate": 0.1,
            "quality_equivalence_source": "approved product specification PR-7",
            "quality_equivalence_reviewer": "process.engineer@example.com",
            "quality_equivalence_date": "2026-12-01",
        })
        assert compare.status_code == 200, compare.text
        assert compare.json()["scenarios"][1]["comparable"] is True
        assert len(client.get(f"/api/v1/projects/{pid}/scenarios").json()["comparisons"]) == 1
        workbook = client.get(f"/api/v1/projects/{pid}/exports/workbook")
        assert workbook.status_code == 200
        assert "spreadsheetml" in workbook.headers["content-type"]
        assert workbook.content[:2] == b"PK"
        report = client.get(f"/api/v1/projects/{pid}/exports/report")
        assert report.status_code == 200
        assert report.headers["content-type"] == "application/pdf"
        assert report.content.startswith(b"%PDF-")


def test_scenario_generation_is_persisted_and_comparison_uses_saved_revision():
    case = {
        "currency_code": "INR", "accepted_output_t_per_year": 100000, "operating_days": 300,
        "shifts_per_day": 2, "hours_per_shift": 8, "utilization": 0.8,
        "yield_fraction": 0.97, "electricity_kwh_per_t_accepted": 0,
        "electricity_price_per_kwh": 0, "annual_fuel_cost": 0, "annual_labor_cost": 0,
        "annual_other_opex": 0, "annual_fixed_maintenance": 0,
        "materials": [{"name": "Billet", "consumption_t_per_t_accepted": 1.03,
                       "landed_price_per_t": 50000, "evidence": "customer_actual"}],
        "equipment": [{"name": "Rolling line", "units": 1, "rated_t_per_hour": 35,
                       "availability": 0.85, "annual_maintenance_cost": 0, "capex": 1_000_000}],
    }
    with TestClient(app) as client:
        credentials = client.post("/api/v1/auth/register", json={
            "organization_name": "Scenario Organization", "email": "scenario@example.com",
            "password": "another-long-test-password",
        })
        assert credentials.status_code == 200
        client.headers["Authorization"] = f"Bearer {credentials.json()['access_token']}"
        project = client.post("/api/v1/projects", json={"name": "Scenario history", "mode": "existing"}).json()
        project_id = project["id"]
        assert client.post(f"/api/v1/projects/{project_id}/calculate", json=case).status_code == 200
        generated = client.post(f"/api/v1/projects/{project_id}/scenarios/generate", json={"objective": "balanced"})
        assert generated.status_code == 200, generated.text
        data = generated.json()
        assert data["generation_revision"] == 1
        assert data["baseline_input_revision"] == 1
        assert data["candidates"][0]["kind"] == "retain_existing"
        history = client.get(f"/api/v1/projects/{project_id}/scenarios/generations").json()["generations"]
        assert len(history) == 1 and history[0]["id"] == data["generation_id"]
        changed_case = {**case, "yield_fraction": 0.96}
        assert client.post(f"/api/v1/projects/{project_id}/calculate", json=changed_case).status_code == 200

        comparison = client.post(
            f"/api/v1/projects/{project_id}/scenarios/generations/{data['generation_id']}/compare",
            json={"candidate_id": data["candidates"][0]["candidate_id"], "horizon_years": 10,
                  "quality_equivalence_source": "product spec PS-1",
                  "quality_equivalence_reviewer": "engineer@example.com",
                  "quality_equivalence_date": "2026-12-01"},
        )
        assert comparison.status_code == 200, comparison.text
        assert comparison.json()["generation_id"] == data["generation_id"]
        assert comparison.json()["baseline_input_revision"] == 1
        assert comparison.json()["comparison_status"] == "complete"
        assert history[0]["baseline_input_revision"] == 1
        assert len(client.get(f"/api/v1/projects/{project_id}/scenarios").json()["comparisons"]) == 1
        assert client.post("/api/v1/projects/another-project/scenarios/generate", json={}).status_code == 404


def test_reviewed_catalogue_capacity_candidate_flows_through_persisted_api():
    case = {
        "currency_code": "INR", "accepted_output_t_per_year": 100000, "operating_days": 300,
        "shifts_per_day": 2, "hours_per_shift": 8, "utilization": 0.8, "yield_fraction": None,
        "process_stages": [{"name": "Rolling", "yield_fraction": 0.99}],
        "electricity_kwh_per_t_accepted": 50, "electricity_price_per_kwh": 8,
        "annual_fuel_cost": 0, "annual_labor_cost": 0, "annual_other_opex": 0,
        "annual_fixed_maintenance": 0,
        "materials": [{"name": "Billet", "consumption_t_per_t_accepted": 1.02,
                       "landed_price_per_t": 50000, "evidence": "customer_actual"}],
        "equipment": [{"name": "Existing mill", "process_stage": "Rolling", "units": 1,
                       "rated_t_per_hour": 20, "availability": 1, "connected_kw": 10,
                       "annual_maintenance_cost": 100000, "capex": 1_000_000}],
    }
    with TestClient(app) as client:
        credentials = client.post("/api/v1/auth/register", json={
            "organization_name": "Candidate Organization", "email": "candidate@example.com",
            "password": "another-long-test-password",
        }).json()
        client.headers["Authorization"] = f"Bearer {credentials['access_token']}"
        project = client.post("/api/v1/projects", json={"name": "Capacity gap", "mode": "existing"}).json()
        project_id = project["id"]
        assert client.post(f"/api/v1/projects/{project_id}/calculate", json=case).status_code == 200
        profile = {
            "material_supply_confirmed": True, "material_supply_evidence": "contract C-1",
            "material_supply_reviewer": "buyer@example.com", "material_supply_review_date": "2026-11-01",
            "product_quality_confirmed": True, "product_quality_evidence": "spec G-1",
            "product_quality_reviewer": "quality@example.com", "product_quality_review_date": "2026-11-01",
        }
        assert client.put(f"/api/v1/projects/{project_id}/draft", json={"profile": profile}).status_code == 200
        energy = {"currency_code": "INR", "electricity_connections": [{"name": "Main", "contract_demand_kw": 1000,
                  "monthly_readings": [{"month": "2026-01", "kwh": 1000}]}]}
        assert client.post(f"/api/v1/projects/{project_id}/energy/calculate", json=energy).status_code == 200
        item_response = client.post("/api/v1/organization/equipment", json={
            "name": "Reviewed parallel mill", "category": "rolling_mill",
            "applicable_routes": ["steel_re_rolling"], "applicable_stages": ["Rolling"],
            "rated_capacity": 40, "capacity_unit": "t/h", "availability_fraction": 0.9,
            "connected_kw": 50, "utility_scope_confirmed": True, "physical_requirements_reviewed": True,
            "maintenance_requirements": {"annual_cost": 100000}, "purchase_price": 2000000,
            "installation_cost": 500000, "currency_code": "INR", "price_date": "2026-11-01",
            "price_source": "quote Q-7", "technical_source": "datasheet DS-7",
            "validation_reviewer": "reviewer@example.com", "validation_status": "engineer_reviewed",
        })
        assert item_response.status_code == 200, item_response.text
        item = item_response.json()
        assert item["id"]
        generated = client.post(f"/api/v1/projects/{project_id}/scenarios/generate", json={"objective": "minimum_capex"})
        assert generated.status_code == 200, generated.text
        candidate = next(row for row in generated.json()["candidates"] if row["modifications"])
        assert candidate["status"] == "feasible"
        assert candidate["rankable"] is True
        assert candidate["modifications"][0]["component_id"] == item["id"]
        assert candidate["capex"] == 2_500_000
        compared = client.post(
            f"/api/v1/projects/{project_id}/scenarios/generations/{generated.json()['generation_id']}/compare",
            json={"candidate_id": candidate["candidate_id"], "horizon_years": 10,
                  "baseline_initial_investment": 1000000, "candidate_initial_investment": 3500000,
                  "quality_equivalence_source": "spec G-1", "quality_equivalence_reviewer": "quality@example.com",
                  "quality_equivalence_date": "2026-11-01"},
        )
        assert compared.status_code == 200, compared.text
        assert compared.json()["scenarios"][1]["comparable"] is False
        assert compared.json()["scenarios"][1]["annual_savings_vs_baseline"] is None
        assert compared.json()["scenarios"][1]["capacity_feasible"] is True
        assert compared.json()["scenarios"][1]["comparison_reasons"]


def test_identical_document_upload_is_idempotent_within_project(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path / "documents"))
    with TestClient(app) as client:
        credentials = client.post("/api/v1/auth/register", json={
            "organization_name": "Document Organization", "email": "documents@example.com",
            "password": "another-long-test-password",
        }).json()
        client.headers["Authorization"] = f"Bearer {credentials['access_token']}"
        project = client.post("/api/v1/projects", json={"name": "Documents", "mode": "existing"}).json()
        url = f"/api/v1/projects/{project['id']}/documents"
        first = client.post(url, params={"filename": "bill.csv"}, content=b"month,kwh\n2026-01,100\n",
                            headers={"Content-Type": "application/octet-stream"})
        assert first.status_code == 200, first.text
        duplicate = client.post(url, params={"filename": "same-content.csv"}, content=b"month,kwh\n2026-01,100\n",
                                headers={"Content-Type": "application/octet-stream"})
        assert duplicate.status_code == 200, duplicate.text
        assert duplicate.json()["duplicate"] is True
        assert duplicate.json()["id"] == first.json()["id"]
        assert len(client.get(url).json()["documents"]) == 1


def test_measured_output_validation_is_tenant_scoped_and_fails_closed():
    headers = [
        "site_id", "line_id", "period_start", "actual_value", "predicted_value",
        "unit", "data_provenance", "source_reference", "validation_split",
    ]
    rows = []
    for site_id in ("SITE-01", "SITE-02"):
        for month in range(1, 4):
            rows.append(
                f"{site_id},LINE-1,2024-{month:02d}-01,1000,995,tonnes/month,"
                f"measured,source:{site_id}:{month},temporal_holdout"
            )
    for site_id in ("SITE-03", "SITE-04"):
        for month in range(1, 3):
            rows.append(
                f"{site_id},LINE-1,2025-{month:02d}-01,1000,995,tonnes/month,"
                f"measured,source:{site_id}:{month},site_holdout"
            )
    csv_data = (",".join(headers) + "\n" + "\n".join(rows) + "\n").encode()

    with TestClient(app) as client:
        owner = client.post("/api/v1/auth/register", json={
            "organization_name": "Validation Organization", "email": "validation@example.com",
            "password": "another-long-test-password",
        }).json()
        client.headers["Authorization"] = f"Bearer {owner['access_token']}"
        project = client.post(
            "/api/v1/projects", json={"name": "Validation", "mode": "existing"}
        ).json()
        endpoint = f"/api/v1/projects/{project['id']}/validation/evaluate"
        report = client.post(
            endpoint,
            params={"filename": "measured-outputs.csv"},
            content=csv_data,
            headers={"Content-Type": "text/csv"},
        )
        assert report.status_code == 200, report.text
        result = report.json()
        assert result["rows"] == 10
        assert result["data_provenance"] == "measured"
        assert result["validation"]["temporal_holdout"]["passed"] is True
        assert result["validation"]["site_holdout"]["independent"] is True
        assert result["production_eligible"] is False
        assert any("engineering review" in item for item in result["production_blockers"])
        assert result["input_filename"] == "measured-outputs.csv"
        assert len(result["input_sha256"]) == 64

        other = client.post("/api/v1/auth/register", json={
            "organization_name": "Other Validation Organization", "email": "other-validation@example.com",
            "password": "another-long-test-password",
        }).json()
        client.headers["Authorization"] = f"Bearer {other['access_token']}"
        denied = client.post(
            endpoint,
            params={"filename": "measured-outputs.csv"},
            content=csv_data,
            headers={"Content-Type": "text/csv"},
        )
        assert denied.status_code == 404


def test_measured_output_validation_rejects_bad_csv_and_row_overflow(monkeypatch):
    with TestClient(app) as client:
        credentials = client.post("/api/v1/auth/register", json={
            "organization_name": "Validation Limits", "email": "validation-limits@example.com",
            "password": "another-long-test-password",
        }).json()
        client.headers["Authorization"] = f"Bearer {credentials['access_token']}"
        project = client.post(
            "/api/v1/projects", json={"name": "Validation limits", "mode": "existing"}
        ).json()
        endpoint = f"/api/v1/projects/{project['id']}/validation/evaluate"
        bad_csv = client.post(
            endpoint, params={"filename": "invalid.csv"}, content=b"not,a,validation,record\n",
            headers={"Content-Type": "text/csv"},
        )
        assert bad_csv.status_code == 422

        monkeypatch.setattr("tmt_mlops.api.main.MAX_VALIDATION_ROWS", 1)
        row_overflow = client.post(
            endpoint,
            params={"filename": "too-many.csv"},
            content=(
                b"site_id,line_id,period_start,actual_value,predicted_value,unit,data_provenance,"
                b"source_reference,validation_split\n"
                b"A,L,2024-01-01,10,9,t/month,measured,a,temporal_holdout\n"
                b"B,L,2024-02-01,10,9,t/month,measured,b,temporal_holdout\n"
            ),
            headers={"Content-Type": "text/csv"},
        )
        assert row_overflow.status_code == 413


def test_lifecycle_study_is_saved_as_an_immutable_revision():
    with TestClient(app) as client:
        credentials = client.post("/api/v1/auth/register", json={
            "organization_name": "Lifecycle Organization", "email": "lifecycle@example.com",
            "password": "another-long-test-password",
        }).json()
        client.headers["Authorization"] = f"Bearer {credentials['access_token']}"
        project = client.post("/api/v1/projects", json={"name": "Lifecycle", "mode": "greenfield"}).json()
        request = {
            "currency_code": "INR", "base_year": 2026, "horizon_years": 1, "discount_rate": 0.1,
            "cost_lines": [
                {"name": "Mill", "category": "machinery", "amount": 1000, "evidence_class": "quote",
                 "currency_code": "INR", "price_date": "2026-01-01", "source_reference": "Q-1",
                 "tax_treatment": "included"},
                {"name": "Power", "category": "electricity", "amount": 100, "evidence_class": "actual",
                 "currency_code": "INR", "price_date": "2026-01-01", "source_reference": "bill-1",
                 "tax_treatment": "included", "escalation_fraction": 0},
            ],
            "complete_categories": sorted(CAPEX_CATEGORIES | OPEX_CATEGORIES),
            "annual_production_t": [10], "selling_price_per_t": 200,
            "selling_price_source": "customer forecast", "selling_price_date": "2026-01-01",
            "selling_price_escalation": 0, "receivables_amount": 0, "inventory_days": 0,
            "payables_days": 0,
        }
        first = client.post(f"/api/v1/projects/{project['id']}/lifecycle/calculate", json=request)
        assert first.status_code == 200, first.text
        assert first.json()["study_revision"] == 1
        assert first.json()["npv_pre_tax_unlevered"] == pytest.approx(727.27, abs=0.02)
        history = client.get(f"/api/v1/projects/{project['id']}/lifecycle/studies").json()["studies"]
        assert len(history) == 1 and history[0]["result"]["tco_5_year"] is None


def test_authentication_and_tenant_isolation():
    with TestClient(app) as client:
        one = client.post("/api/v1/auth/register", json={
            "organization_name": "Org One", "email": "one@example.com", "password": "long-password-one-123",
        }).json()
        client.headers["Authorization"] = f"Bearer {one['access_token']}"
        project = client.post("/api/v1/projects", json={"name": "Private", "mode": "existing"}).json()
        discovery = {"systems": [{"name": "Customer ERP", "category": "erp"}]}
        assert client.get("/api/v1/projects").json()["projects"]
        two = client.post("/api/v1/auth/register", json={
            "organization_name": "Org Two", "email": "two@example.com", "password": "long-password-two-123",
        }).json()
        assert client.post("/api/v1/auth/login", json={
            "email": "one@example.com", "password": "long-password-one-123",
        }).status_code == 200
        client.headers["Authorization"] = f"Bearer {two['access_token']}"
        assert client.get("/api/v1/projects").json()["projects"] == []
        assert client.get(f"/api/v1/projects/{project['id']}").status_code == 404
        assert client.get(f"/api/v1/projects/{project['id']}/draft").status_code == 404
        assert client.post(
            f"/api/v1/projects/{project['id']}/operating-system/discover", json=discovery,
        ).status_code == 404
        client.headers.pop("Authorization")
        client.cookies.clear()
        assert client.get("/api/v1/projects").status_code == 401


def test_organization_roles_limit_writes():
    with TestClient(app) as client:
        admin = client.post("/api/v1/auth/register", json={
            "organization_name": "Role Test", "email": "admin@roles.test",
            "password": "a-long-admin-password-123",
        }).json()
        client.headers["Authorization"] = f"Bearer {admin['access_token']}"
        project = client.post("/api/v1/projects", json={"name": "Role project", "mode": "existing"}).json()
        member = client.post("/api/v1/organization/members", json={
            "email": "viewer@roles.test", "password": "a-long-viewer-password-123", "role": "viewer",
        })
        assert member.status_code == 200, member.text
        assert client.get("/api/v1/organization/members").status_code == 200
        viewer = client.post("/api/v1/auth/login", json={
            "email": "viewer@roles.test", "password": "a-long-viewer-password-123",
        }).json()
        client.headers["Authorization"] = f"Bearer {viewer['access_token']}"
        assert client.get("/api/v1/projects").status_code == 200
        assert client.post("/api/v1/projects", json={"name": "Denied", "mode": "existing"}).status_code == 403
        assert client.post(
            f"/api/v1/projects/{project['id']}/operating-system/discover",
            json={"systems": [{"name": "Customer ERP", "category": "erp"}]},
        ).status_code == 403


def test_project_drafts_are_versioned_and_source_aware():
    with TestClient(app) as client:
        credentials = client.post("/api/v1/auth/register", json={
            "organization_name": "Draft Organization", "email": "draft@example.com",
            "password": "a-long-draft-password-123",
        }).json()
        client.headers["Authorization"] = f"Bearer {credentials['access_token']}"
        project = client.post("/api/v1/projects", json={"name": "Draft", "mode": "existing"}).json()
        pid = project["id"]
        architecture = {
            "schema_version": "industrial-os-architecture-1.0",
            "workflow_map": {"production_energy": {
                "source_mode": "excel_csv", "owner": "Operations", "cadence": "Monthly",
            }},
            "cost_register": {"currency_code": "INR", "setup": {
                "platform_configuration": {"amount": 125000, "source_reference": "Approved quote Q-17"},
            }},
        }
        first = client.put(f"/api/v1/projects/{pid}/draft", json={
            "profile": {"product": "Rebar", "site": "Plant A",
                        "industrial_os_architecture": architecture},
            "evidence": [{"field_path": "profile.site", "value": "Plant A",
                          "source_type": "customer_actual", "state": "verified",
                          "source_reference": "site-survey.pdf p. 2", "reviewer": "engineer@example.com"}],
        })
        assert first.status_code == 200, first.text
        second = client.put(f"/api/v1/projects/{pid}/draft", json={
            "profile": {"product": "Rebar", "site": "Plant B"}, "evidence": [],
        })
        assert second.json()["draft_revision"] == 2
        history = client.get(f"/api/v1/projects/{pid}/draft/revisions").json()["revisions"]
        assert [item["draft_revision"] for item in history] == [2, 1]
        assert history[1]["draft"]["profile"]["site"] == "Plant A"
        assert history[1]["draft"]["profile"]["industrial_os_architecture"] == architecture
        invalid = client.put(f"/api/v1/projects/{pid}/draft", json={
            "evidence": [{"field_path": "output", "value": 1, "source_type": "customer_actual",
                          "state": "verified"}],
        })
        assert invalid.status_code == 422


def test_operating_system_discovery_saves_a_versioned_map_without_replacing_draft_data():
    with TestClient(app) as client:
        credentials = client.post("/api/v1/auth/register", json={
            "organization_name": "Operating Model Organization",
            "email": "operating-model@example.com",
            "password": "a-long-operating-model-password-123",
        }).json()
        client.headers["Authorization"] = f"Bearer {credentials['access_token']}"
        project = client.post("/api/v1/projects", json={
            "name": "Plant operating model", "mode": "existing",
        }).json()
        project_id = project["id"]
        draft = client.put(f"/api/v1/projects/{project_id}/draft", json={
            "profile": {"promoter_name": "North Works", "site_constraints": "Keep dispatch road clear"},
            "evidence": [],
        })
        assert draft.status_code == 200

        response = client.post(
            f"/api/v1/projects/{project_id}/operating-system/discover",
            json={
                "data_mode": "preliminary_planning",
                "systems": [{"name": "Inventory workbook", "category": "spreadsheet"}],
                "processes": [{
                    "department": "Stores",
                    "activity": "Record material receipt",
                    "current_method": "spreadsheet",
                    "system_names": ["Inventory workbook"],
                    "inputs": ["Supplier delivery note"],
                    "outputs": ["Goods receipt record"],
                }],
            },
        )

        assert response.status_code == 200, response.text
        assert response.json()["draft_revision"] == 2
        saved = client.get(f"/api/v1/projects/{project_id}/draft").json()["draft"]
        profile = saved["profile"]
        assert profile["promoter_name"] == "North Works"
        assert profile["site_constraints"] == "Keep dispatch road clear"
        assert profile["data_mode"] == "preliminary_planning"
        assert profile["as_is_architecture"]["investment_recommendation"]["status"] == "not_generated"
        revisions = client.get(f"/api/v1/projects/{project_id}/draft/revisions").json()["revisions"]
        assert [item["draft_revision"] for item in revisions] == [2, 1]


def test_organization_equipment_catalogue_requires_sources_and_isolated():
    with TestClient(app) as client:
        owner = client.post("/api/v1/auth/register", json={
            "organization_name": "Equipment Org", "email": "equipment@example.com",
            "password": "equipment-long-password-123",
        }).json()
        client.headers["Authorization"] = f"Bearer {owner['access_token']}"
        invalid = client.post("/api/v1/organization/equipment", json={
            "name": "Mill", "category": "Rolling", "rated_capacity": 100,
        })
        assert invalid.status_code == 422
        created = client.post("/api/v1/organization/equipment", json={
            "name": "User quoted mill", "category": "Rolling", "applicable_routes": ["steel_re_rolling"],
            "applicable_stages": ["Finishing"], "rated_capacity": 20, "capacity_unit": "t/hour",
            "purchase_price": 1000, "currency_code": "INR", "price_date": "2026-01-01",
            "price_source": "quote-17.pdf p. 4", "technical_source": "datasheet-17.pdf p. 2",
            "quote_status": "quoted", "validation_status": "customer_confirmed",
        })
        assert created.status_code == 200, created.text
        eid = created.json()["id"]
        assert len(client.get("/api/v1/organization/equipment?stage=finishing").json()["items"]) == 1
        other = client.post("/api/v1/auth/register", json={
            "organization_name": "Other Equipment Org", "email": "other-equipment@example.com",
            "password": "other-equipment-long-password",
        }).json()
        client.headers["Authorization"] = f"Bearer {other['access_token']}"
        assert client.get("/api/v1/organization/equipment").json()["items"] == []
        assert client.get(f"/api/v1/organization/equipment/{eid}").status_code == 404


def test_energy_profile_studies_are_organization_scoped_and_versioned():
    with TestClient(app) as client:
        owner = client.post("/api/v1/auth/register", json={
            "organization_name": "Energy Org", "email": "energy@example.com",
            "password": "energy-long-password-123",
        }).json()
        client.headers["Authorization"] = f"Bearer {owner['access_token']}"
        project = client.post("/api/v1/projects", json={"name": "Energy study", "mode": "existing"}).json()
        first = client.post(f"/api/v1/projects/{project['id']}/energy/calculate", json={
            "currency_code": "INR", "electricity_connections": [{"name": "Main", "monthly_readings": [
                {"month": "2026-01", "kwh": 1000, "maximum_demand_kw": 100}],
                "tariff_slabs": [{"upper_kwh": None, "price_per_kwh": 8}],
                "fixed_charge_per_month": 100, "demand_charge_per_kw": 20}],
        })
        assert first.status_code == 200, first.text
        assert first.json()["study_revision"] == 1
        assert first.json()["annual_electricity_kwh"] == 1000
        second = client.post(f"/api/v1/projects/{project['id']}/energy/calculate", json={
            "currency_code": "INR", "electricity_connections": [{"name": "Main", "monthly_readings": [
                {"month": "2026-01", "kwh": 2000}]}],
        })
        assert second.json()["study_revision"] == 2
        assert [x["study_revision"] for x in client.get(
            f"/api/v1/projects/{project['id']}/energy/studies").json()["studies"]] == [2, 1]


def test_cookie_session_requires_csrf_for_mutations():
    with TestClient(app) as client:
        response = client.post("/api/v1/auth/register", json={
            "organization_name": "Cookie Org", "email": "cookie@example.com",
            "password": "cookie-long-password-123",
        })
        assert response.status_code == 200
        assert "httponly" in response.headers["set-cookie"].lower()
        assert client.get("/api/v1/auth/me").status_code == 200
        denied = client.post("/api/v1/projects", json={"name": "Missing CSRF", "mode": "existing"})
        assert denied.status_code == 403
        client.headers["X-CSRF-Token"] = client.cookies.get("industrial_csrf")
        created = client.post("/api/v1/projects", json={"name": "Cookie protected", "mode": "existing"})
        assert created.status_code == 200, created.text
        assert client.post("/api/v1/auth/logout").status_code == 200
        assert client.get("/api/v1/projects").status_code == 401


def test_project_documents_are_encrypted_scoped_and_quarantined(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCUMENT_STORAGE_DIR", str(tmp_path / "encrypted-documents"))
    monkeypatch.delenv("CLAMAV_HOST", raising=False)
    with TestClient(app) as client:
        owner = client.post("/api/v1/auth/register", json={
            "organization_name": "Documents Org", "email": "documents@example.com",
            "password": "documents-long-password-123",
        }).json()
        client.headers["Authorization"] = f"Bearer {owner['access_token']}"
        project = client.post("/api/v1/projects", json={"name": "Documents", "mode": "existing"}).json()
        content = b"field,value\noutput,125000\n"
        upload = client.post(f"/api/v1/projects/{project['id']}/documents?filename=plant.csv",
                             content=content, headers={"Content-Type": "text/csv"})
        assert upload.status_code == 200, upload.text
        document = upload.json()
        assert document["scan_status"] == "pending_scan"
        assert client.get(f"/api/v1/documents/{document['id']}/extract").status_code == 409
        assert client.get(f"/api/v1/documents/{document['id']}/download").status_code == 409
        storage_file = next((tmp_path / "encrypted-documents").rglob("*.blob"))
        assert storage_file.read_bytes() != content
        assert client.delete(f"/api/v1/documents/{document['id']}").status_code == 200
        assert not storage_file.exists()


def test_document_extraction_returns_unverified_field_suggestions(monkeypatch):
    monkeypatch.setattr("tmt_mlops.api.main.scan_with_clamav", lambda data: "clean")
    with TestClient(app) as client:
        owner = client.post("/api/v1/auth/register", json={
            "organization_name": "Reviewed Documents Org", "email": "reviewed-documents@example.com",
            "password": "reviewed-documents-password-123",
        }).json()
        client.headers["Authorization"] = f"Bearer {owner['access_token']}"
        project = client.post("/api/v1/projects", json={"name": "Reviewed documents", "mode": "existing"}).json()
        upload = client.post(
            f"/api/v1/projects/{project['id']}/documents?filename=plant.csv",
            content=b"field,value\naccepted_output_t_per_year,125000\n",
            headers={"Content-Type": "text/csv"},
        )
        assert upload.status_code == 200, upload.text

        extracted = client.get(f"/api/v1/documents/{upload.json()['id']}/extract")
        assert extracted.status_code == 200, extracted.text
        suggestion = extracted.json()["candidates"][1]["content"]["suggested_fields"][0]
        assert suggestion == {
            "field_path": "accepted_output_t_per_year",
            "value": 125000,
            "unit": "t/year",
            "state": "unverified_suggestion",
        }
        assert extracted.json()["review_required"] is True
        assert extracted.json()["values_are_not_approved_inputs"] is True


def test_recovery_invitations_and_it_ot_routes():
    with TestClient(app) as client:
        owner = client.post("/api/v1/auth/register", json={
            "organization_name": "Completion Org", "email": "completion@example.com",
            "password": "completion-long-password-123",
        }).json()
        client.headers["Authorization"] = f"Bearer {owner['access_token']}"

        recovery = client.post("/api/v1/auth/recovery/request",
                               json={"email": "completion@example.com"})
        assert recovery.status_code == 200

        invitation = client.post("/api/v1/organization/invitations", json={
            "email": "invited@example.com", "role": "engineer", "expires_in_hours": 24,
        })
        assert invitation.status_code == 200, invitation.text
        accepted = client.post("/api/v1/organization/invitations/accept", json={
            "token": invitation.json()["token"],
            "password": "invited-long-password-123",
        })
        assert accepted.status_code == 200, accepted.text
        assert len(client.get("/api/v1/organization/invitations").json()["invitations"]) == 1

        project = client.post("/api/v1/projects", json={
            "name": "IT OT project", "mode": "greenfield",
        }).json()
        architecture = client.post(
            f"/api/v1/projects/{project['id']}/it-ot/architecture",
            json={"existing_factory": False, "requirements": [{
                "component_type": "scada", "process_stage": "Rolling",
                "action": "add", "protocol": "opcua", "read_only": True,
            }]},
        )
        assert architecture.status_code == 200, architecture.text
        assert architecture.json()["architecture_status"] == "preliminary_screening"
        assert any(row["component_type"] == "cybersecurity"
                   for row in architecture.json()["components"])


def test_operating_system_package_is_revisioned_encrypted_and_tenant_scoped():
    with TestClient(app) as client:
        owner = client.post("/api/v1/auth/register", json={
            "organization_name": "OS Package Org",
            "email": "os-package@example.com",
            "password": "os-package-long-password-123",
        }).json()
        client.headers["Authorization"] = f"Bearer {owner['access_token']}"
        project = client.post("/api/v1/projects", json={
            "name": "Package project", "mode": "existing",
        }).json()
        project_id = project["id"]

        missing_discovery = client.post(
            f"/api/v1/projects/{project_id}/operating-system/generations",
        )
        assert missing_discovery.status_code == 409

        discovery = client.post(
            f"/api/v1/projects/{project_id}/operating-system/discover",
            json={
                "data_mode": "preliminary_planning",
                "systems": [{"name": "Production workbook", "category": "spreadsheet"}],
                "processes": [{
                    "department": "Production",
                    "activity": "Record shift production",
                    "current_method": "spreadsheet",
                    "system_names": ["Production workbook"],
                    "inputs": ["Production plan"],
                    "outputs": ["Shift production report"],
                    "adequacy": "adequate",
                }],
            },
        )
        assert discovery.status_code == 200, discovery.text
        generated = client.post(
            f"/api/v1/projects/{project_id}/operating-system/generations",
        )
        assert generated.status_code == 200, generated.text
        result = generated.json()
        assert result["generation_revision"] == 1
        assert result["source_draft_revision"] == discovery.json()["draft_revision"]
        assert result["result"]["target_architecture"]["process_decisions"][0]["action"] == "KEEP"

        history = client.get(
            f"/api/v1/projects/{project_id}/operating-system/generations",
        )
        assert history.status_code == 200
        assert history.json()["generations"][0]["artifact_sha256"] == result["artifact_sha256"]

        download = client.get(result["download_url"])
        assert download.status_code == 200
        assert download.content.startswith(b"PK")
        with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
            assert archive.testzip() is None
            assert "workbooks/master_operating_system.xlsx" in archive.namelist()
            assert "source/operating_system_discovery.json" in archive.namelist()
        assert download.headers["etag"] == f'"{result["artifact_sha256"]}"'

        other = client.post("/api/v1/auth/register", json={
            "organization_name": "Other OS Package Org",
            "email": "other-os-package@example.com",
            "password": "other-os-package-long-password-123",
        }).json()
        client.headers["Authorization"] = f"Bearer {other['access_token']}"
        assert client.get(
            f"/api/v1/projects/{project_id}/operating-system/generations",
        ).status_code == 404
        assert client.get(result["download_url"]).status_code == 404


def test_public_os_demo_package_is_fixed_and_synthetic():
    with TestClient(app) as client:
        preview = client.get("/api/v1/demo/operating-system-preview")
        assert preview.status_code == 200
        assert preview.json()["discovery"]["data_mode"] == "preliminary_planning"
        assert "not sent" in preview.json()["privacy_boundary"]
        package = client.get("/api/v1/demo/operating-system-package")
        assert package.status_code == 200
        with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
            assert archive.testzip() is None
            manifest = archive.read("manifest.json").decode("utf-8")
            assert '"synthetic_demo": true' in manifest
            assert "workbooks/master_operating_system.xlsx" in archive.namelist()
