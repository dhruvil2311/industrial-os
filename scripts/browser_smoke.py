"""Run a browser journey against a locally running Industrial OS Designer API."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import gettempdir
import zipfile

from openpyxl import Workbook
from playwright.sync_api import expect, sync_playwright


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--email", default="browser@example.com")
    parser.add_argument("--password", default="browser-test-password-123")
    args = parser.parse_args()
    viewer_email = f"viewer-{args.email}"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(args.base_url, wait_until="networkidle")
        expect(page.get_by_role("heading", name="Plan the plant. Prove the system.")).to_be_visible()
        demo_api_requests: list[tuple[str, str, str | None]] = []
        page.on(
            "request",
            lambda request: demo_api_requests.append(
                (request.method, request.url, request.post_data)
            ) if "/api/v1/demo/" in request.url else None,
        )
        page.locator("#nav-demo").click()
        expect(page.locator("#demo-os-preview-status")).to_contain_text("preview ready")
        expect(page.locator("#demo-os-module-list")).to_contain_text("production records")
        private_demo_csv = Path(gettempdir()) / f"industrial-os-private-demo-{args.email.replace('@', '-')}.csv"
        private_demo_csv.write_text(
            "date,billet_input_t,accepted_output_t,electricity_kwh\n"
            "2026-01-01,10,9.7,1000\n",
            encoding="utf-8",
        )
        page.locator("#demo-production-file").set_input_files(str(private_demo_csv))
        page.locator("#run-product-demo").click()
        expect(page.locator("#product-demo-message")).to_contain_text("selected production file")
        with page.expect_download() as demo_package_download:
            page.locator("#demo-os-generation a").click()
        with zipfile.ZipFile(demo_package_download.value.path()) as archive:
            assert archive.testzip() is None
            assert "workbooks/master_operating_system.xlsx" in archive.namelist()
        assert all(method == "GET" and body is None and private_demo_csv.name not in url
                   for method, url, body in demo_api_requests)
        private_demo_csv.unlink(missing_ok=True)
        page.locator(".demo-close").first.click()
        page.locator("#nav-create").click()
        expect(page.get_by_role("heading", name="Create your organization")).to_be_visible()
        page.locator("#auth-mode").select_option("register")
        page.locator("#auth-org").fill("Browser smoke organization")
        page.locator("#auth-email").fill(args.email)
        page.locator("#auth-password").fill("short-pass")
        page.locator("#auth-submit").click()
        expect(page.locator("#auth-password-error")).to_contain_text("at least 12 characters")
        page.locator("#auth-password").fill(args.password)
        page.locator("#auth-submit").click()
        expect(page.locator("#auth-panel")).to_be_hidden()

        def create_project(name: str, mode: str) -> None:
            page.locator("#new-project").click()
            page.locator("#pname").fill(name)
            page.locator("#pmode").select_option(mode)
            page.locator("#plocation").fill("Test location")
            page.locator("#create-project").click()
            expect(page.locator("#project-heading")).to_have_text(name)
            expect(page.locator("#document-message")).not_to_contain_text("Cannot read")
            expect(page.locator("#intake-profile")).not_to_be_visible()
            expect(page.locator("#materials tr input").first).to_have_value("")
            expect(page.locator("#equipment tr input").first).to_have_value("")

        def add_business_process(
            department: str,
            activity: str,
            method: str,
            inputs: str,
            outputs: str,
            handoff: str,
            adequacy: str,
        ) -> None:
            page.locator("#add-business-process").click()
            row = page.locator(".business-process-row").last
            row.locator('[data-field="department"]').fill(department)
            row.locator('[data-field="activity"]').fill(activity)
            row.locator('[data-field="current_method"]').select_option(method)
            row.locator('[data-field="system_names"]').fill("Inventory register")
            row.locator('[data-field="owner"]').fill(f"{department} owner")
            row.locator('[data-field="inputs"]').fill(inputs)
            row.locator('[data-field="outputs"]').fill(outputs)
            row.locator('[data-field="handoff_method"]').select_option(handoff)
            row.locator('[data-field="adequacy"]').select_option(adequacy)

        def enter_and_calculate() -> None:
            for selector, value in {
                "#currency": "INR", "#output": "1000", "#days": "300", "#shifts": "2",
                "#hours": "8", "#utilization": "0.8", "#yield": "0.97", "#kwh": "0",
                "#tariff": "0", "#fuel": "0", "#labor": "0", "#other": "0",
                "#maintenance": "0", "#wc-days": "0",
            }.items():
                page.locator(selector).fill(value)
            material = page.locator("#materials tr").first
            material.locator("input").nth(0).fill("Test billet")
            material.locator("input").nth(2).fill("1.03")
            material.locator("select").select_option("customer_actual")
            equipment = page.locator("#equipment tr").first
            equipment.locator("input").nth(0).fill("Test rolling line")
            equipment.locator("input").nth(2).fill("1")
            equipment.locator("input").nth(3).fill("35")
            equipment.locator("input").nth(4).fill("0.85")
            equipment.locator("input").nth(6).fill("0")
            equipment.locator("input").nth(7).fill("1000")
            page.locator("#calculate").click()
            expect(page.locator("#results")).to_be_visible()
            expect(page.locator("#history-panel")).to_be_visible()

        create_project("Existing plant journey", "existing")
        page.locator("#discovery-data-mode").select_option("actual_customer")
        page.locator("#add-business-system").click()
        system = page.locator(".business-system-row").last
        system.locator('[data-field="name"]').fill("Inventory register")
        system.locator('[data-field="category"]').select_option("spreadsheet")
        system.locator('[data-field="owner"]').fill("Stores lead")
        system.locator('[data-field="data_transfer"]').select_option("manual_reentry")
        add_business_process("Stores", "Receive material", "spreadsheet", "Delivery note", "Goods receipt", "not_applicable", "adequate")
        add_business_process("Production", "Issue material", "manual", "Goods receipt", "Material issue", "manual_reentry", "needs_improvement")
        page.locator("#generate-as-is").click()
        expect(page.locator("#discovery-result")).to_contain_text("Customer-entered data; not independently verified")
        expect(page.locator("#discovery-result")).to_contain_text("manual re-entry reported")
        expect(page.locator("#discovery-result")).to_contain_text("CONFIGURE")
        expect(page.locator("#discovery-result")).to_contain_text("Investment recommendation not generated")
        with page.expect_download() as os_package_download:
            page.locator("#generate-os-package").click()
        os_package = os_package_download.value
        assert os_package.suggested_filename.endswith(".zip")
        with zipfile.ZipFile(os_package.path()) as archive:
            assert archive.testzip() is None
            assert "workbooks/master_operating_system.xlsx" in archive.namelist()
            assert "engineering/factory_screening.xlsx" not in archive.namelist()
        large_csv = Path(gettempdir()) / f"industrial-os-large-{args.email.replace('@', '-')}.csv"
        small_csv = Path(gettempdir()) / f"industrial-os-inputs-{args.email.replace('@', '-')}.csv"
        validation_csv = Path(gettempdir()) / f"industrial-os-validation-{args.email.replace('@', '-')}.csv"
        workbook_path = Path(gettempdir()) / f"industrial-os-inputs-{args.email.replace('@', '-')}.xlsx"
        headers = "accepted_output_t_per_year,operating_days,shifts_per_day,hours_per_shift,utilization,yield_fraction,electricity_kwh_per_t_accepted\n"
        values = "1000,300,2,8,0.8,0.97,0\n"
        large_csv.write_text("period,production_t\n" + "".join(f"2026-{index % 12 + 1:02d},{index}\n" for index in range(30000)), encoding="utf-8")
        small_csv.write_text(headers + values, encoding="utf-8")
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["accepted_output_t_per_year", "operating_days"])
        for index in range(1000):
            sheet.append([1000 + index, 300])
        workbook.save(workbook_path)
        validation_rows = []
        for site_id in ("SYN-SITE-01", "SYN-SITE-02"):
            for month in range(1, 4):
                validation_rows.append(
                    f"{site_id},LINE-1,2024-{month:02d}-01,1000,995,synthetic_tonnes,"
                    f"synthetic,synthetic:{site_id}:{month},temporal_holdout"
                )
        for site_id in ("SYN-SITE-03", "SYN-SITE-04"):
            for month in range(1, 3):
                validation_rows.append(
                    f"{site_id},LINE-1,2025-{month:02d}-01,1000,995,synthetic_tonnes,"
                    f"synthetic,synthetic:{site_id}:{month},site_holdout"
                )
        validation_csv.write_text(
            "site_id,line_id,period_start,actual_value,predicted_value,unit,data_provenance,"
            "source_reference,validation_split\n" + "\n".join(validation_rows) + "\n",
            encoding="utf-8",
        )
        for path in (large_csv, workbook_path, small_csv):
            page.locator("#project-document").set_input_files(str(path))
            page.locator("#upload-document").click()
            expect(page.locator("#document-message")).to_contain_text("Uploaded.")
        source_row = page.locator(".document-row").filter(has_text=small_csv.name)
        expect(source_row).to_be_visible()
        if "scan: clean" in source_row.inner_text():
            source_row.locator(".doc-action").click()
            suggestion = page.locator(".prefill-suggestion").first
            expect(suggestion).to_be_visible()
            suggestion.click()
            expect(page.locator(".candidate-path").first).to_have_value("accepted_output_t_per_year")
            page.locator(".candidate-confirm").first.click()
            expect(page.locator("#output")).to_have_value("1000")
            expect(page.locator("#document-message")).to_contain_text("prefilled into design inputs")
        else:
            source_row.locator(".doc-action").click()
            expect(page.locator("#document-message")).to_contain_text("Set CLAMAV_HOST")
        page.locator("#validation-csv").set_input_files(str(validation_csv))
        page.locator("#evaluate-validation").click()
        expect(page.locator("#validation-message")).to_contain_text("Production eligibility: blocked")
        expect(page.locator("#validation-result")).to_contain_text("synthetic_or_mixed")
        with page.expect_download() as validation_download:
            page.locator("#download-validation-report").click()
        validation_report = json.loads(
            Path(validation_download.value.path()).read_text(encoding="utf-8")
        )
        assert validation_report["production_eligible"] is False
        assert validation_report["data_provenance"] == "synthetic_or_mixed"
        enter_and_calculate()
        with page.expect_download() as integrated_package_download:
            page.locator("#generate-os-package").click()
        with zipfile.ZipFile(integrated_package_download.value.path()) as archive:
            assert archive.testzip() is None
            assert "engineering/factory_screening.xlsx" in archive.namelist()
            assert "engineering/factory_screening.pdf" in archive.namelist()
        page.locator("#generate-scenarios").click()
        expect(page.locator("#generation-result")).to_be_visible()
        expect(page.locator("#generation-result")).to_contain_text("Retain current configuration")
        page.locator("#quality-source").fill("Product specification PS-1")
        page.locator("#quality-reviewer").fill("Process engineer")
        page.locator("#quality-date").fill("2026-12-01")
        page.locator(".compare-generated").first.click()
        expect(page.locator("#scenario-result")).to_contain_text("Quality equivalence review recorded")
        with page.expect_download() as download:
            page.locator("#workbook-link").click()
        workbook = download.value
        assert workbook.suggested_filename.endswith(".xlsx")
        assert Path(workbook.path()).stat().st_size > 1000
        with page.expect_download() as download:
            page.locator("#report-link").click()
        report = download.value
        assert report.suggested_filename.endswith(".pdf")
        assert Path(report.path()).read_bytes().startswith(b"%PDF-")

        create_project("Greenfield plant journey", "greenfield")
        enter_and_calculate()
        page.set_viewport_size({"width": 390, "height": 844})
        overflow = page.evaluate("""() => ({
            documentWidth: document.documentElement.scrollWidth,
            viewportWidth: window.innerWidth,
            elements: [...document.querySelectorAll('body *')]
                .filter(element => element.getBoundingClientRect().right > window.innerWidth + 1)
                .slice(0, 12)
                .map(element => ({tag: element.tagName, id: element.id, className: element.className,
                    right: Math.round(element.getBoundingClientRect().right)}))
        })""")
        assert overflow["documentWidth"] <= overflow["viewportWidth"], f"Mobile overflow: {overflow}"
        screenshot = Path(gettempdir()) / "industrial-os-browser-smoke.png"
        page.screenshot(path=str(screenshot), full_page=True)

        page.set_viewport_size({"width": 1440, "height": 1000})
        page.locator("#organization-controls > summary").click()
        page.locator("#member-email").fill(viewer_email)
        page.locator("#member-role").select_option("viewer")
        page.locator("#member-password").fill("short-pass")
        page.locator("#create-member").click()
        expect(page.locator("#member-password-error")).to_contain_text("at least 12 characters")
        page.locator("#member-password").fill("viewer-test-password-456")
        page.locator("#create-member").click()
        expect(page.locator("#member-message")).to_contain_text("Created")
        page.locator("#logout").click()
        expect(page.locator("#auth-panel")).to_be_hidden()
        page.locator("#nav-signin").click()
        expect(page.locator("#auth-panel")).to_be_visible()
        page.locator("#auth-mode").select_option("login")
        page.locator("#auth-email").fill(viewer_email)
        page.locator("#auth-password").fill("viewer-test-password-456")
        page.locator("#auth-submit").click()
        expect(page.locator("#auth-panel")).to_be_hidden()
        page.locator(".project-row").first.click()
        expect(page.locator("#generate-scenarios")).to_be_disabled()
        expect(page.locator("#generate-os-package")).to_be_disabled()
        expect(page.locator("#new-project")).to_be_disabled()
        page.locator("#logout").click()
        assert not errors, "Browser errors: " + "; ".join(errors)
        browser.close()
        large_csv.unlink(missing_ok=True)
        small_csv.unlink(missing_ok=True)
        validation_csv.unlink(missing_ok=True)
        workbook_path.unlink(missing_ok=True)
        private_demo_csv.unlink(missing_ok=True)
    print(f"Browser smoke passed: synthetic whole-product demo and local-file privacy, registration, versioned AS-IS and package generation, blank project inputs, measured-output CSV evaluation, existing and greenfield calculation, generation, comparison, workbook/report downloads, mobile width, viewer restrictions and logout. Screenshot: {screenshot}")


if __name__ == "__main__":
    main()
