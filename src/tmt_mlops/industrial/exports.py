from __future__ import annotations

from io import BytesIO
from typing import Any
from html import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _value(value: Any) -> Any:
    return value if value is not None else "Unknown"


def build_workbook(project: dict, inputs: dict, result: dict, comparison: dict | None = None,
                   lifecycle: dict | None = None) -> bytes:
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Executive Summary"
    summary.append(["Industrial OS Designer - Preliminary screening workbook", None])
    summary_rows = [
        ["Project", project.get("name")], ["Project mode", project.get("mode")],
        ["Route", result.get("route")], ["Calculation version", result.get("calculation_version")],
        ["Input revision", project.get("input_revision")], ["Currency", result.get("currency_code")],
        ["Accepted output (t/year)", "='Production Inputs'!B2"],
        ["Effective yield", "='Production Inputs'!B10"],
        ["Required feed (t/year)", '=IFERROR(B8/B9,"")'],
        ["Capacity (accepted t/year)", "=MIN('Stage Balance'!I2:I100)"],
        ["Capacity feasible", '=IF(B11>=B8,TRUE,FALSE)'],
        ["Annual OPEX", "='Operating Costs'!B8"],
        ["Cost per accepted tonne", "='Operating Costs'!B9"],
        ["Equipment CAPEX subtotal", '=IF(COUNT(Equipment!I2:I100)=COUNTA(Equipment!A2:A100),SUM(Equipment!I2:I100),"")'],
        ["Working capital screening estimate", """=IF(OR('Operating Costs'!B8="",'Production Inputs'!B15=""),"",'Operating Costs'!B8*'Production Inputs'!B15/365)"""],
        ["Engineering status", result.get("architecture", {}).get("design_status")],
        ["Limitation", result.get("data_quality", {}).get("calculation_scope")],
        ["Mass-balance variance (t/year)", result.get("mass_balance_variance_t_per_year")],
        ["Yield consistency warning", result.get("yield_consistency_gap")],
    ]
    for row in summary_rows:
        summary.append(row)

    assumptions = workbook.create_sheet("Production Inputs")
    assumptions.append(["Input", "Value", "Unit", "Evidence / status"])
    values = [
        ("Accepted output", inputs.get("accepted_output_t_per_year"), "t/year", "Customer entered"),
        ("Overall yield", inputs.get("yield_fraction"), "fraction", "Customer entered"),
        ("Operating days", inputs.get("operating_days"), "days/year", "Customer entered"),
        ("Shifts per day", inputs.get("shifts_per_day"), "shifts/day", "Customer entered"),
        ("Hours per shift", inputs.get("hours_per_shift"), "hours", "Customer entered"),
        ("Utilization", inputs.get("utilization"), "fraction", "Customer entered"),
        ("Electricity intensity", inputs.get("electricity_kwh_per_t_accepted"), "kWh/accepted t", "Customer entered"),
        ("Electricity tariff", inputs.get("electricity_price_per_kwh"), f"{result.get('currency_code')}/kWh", "Customer entered"),
        ("Effective yield", None, "fraction", "Formula from stage yields or overall yield"),
        ("Annual fuel cost", inputs.get("annual_fuel_cost"), result.get("currency_code"), "Customer entered"),
        ("Annual labor cost", inputs.get("annual_labor_cost"), result.get("currency_code"), "Customer entered"),
        ("Annual other OPEX", inputs.get("annual_other_opex"), result.get("currency_code"), "Customer entered"),
        ("Fixed annual maintenance", inputs.get("annual_fixed_maintenance"), result.get("currency_code"), "Customer entered"),
        ("Working capital days", inputs.get("working_capital_days"), "days", "Customer entered"),
    ]
    for name, value, unit, evidence in values:
        assumptions.append([name, value, unit, evidence if value is not None or "Formula" in evidence else "Missing"])
    if inputs.get("process_stages"):
        assumptions["B10"] = "=PRODUCT('Stage Balance'!C2:C100)"
    else:
        assumptions["B10"] = "=B3"

    materials = workbook.create_sheet("Material BOM")
    materials.append(["Material", "Grade", "Consumption t/accepted t", "Landed price", "Annual quantity t", "Annual cost", "Evidence"])
    for idx, material in enumerate(inputs.get("materials", []), start=2):
        materials.append([material.get("name"), material.get("grade"), material.get("consumption_t_per_t_accepted"),
                          material.get("landed_price_per_t"), f"='Production Inputs'!B2*C{idx}",
                          f"""=IF(D{idx}="","",E{idx}*D{idx})""", material.get("evidence")])

    equipment = workbook.create_sheet("Equipment")
    equipment.append(["Equipment", "Mapped stage", "Units", "Rated t/hour each", "Availability", "Effective t/hour", "Connected kW", "Maintenance", "CAPEX", "Price status"])
    for idx, item in enumerate(inputs.get("equipment", []), start=2):
        equipment.append([item.get("name"), item.get("process_stage"), item.get("units"), item.get("rated_t_per_hour"),
                          item.get("availability"), f"=C{idx}*D{idx}*E{idx}", item.get("connected_kw"),
                          item.get("annual_maintenance_cost"), item.get("capex"),
                          "Customer entered" if item.get("capex") is not None else "Quotation required"])

    stage_sheet = workbook.create_sheet("Stage Balance")
    stage_sheet.append(["Sequence", "Stage", "Yield", "Input t/year", "Output t/year", "Loss t/year", "Loss category", "Recoverable t/year", "Accepted capacity t/year"])
    configured_stages = inputs.get("process_stages") or []
    stage_count = len(configured_stages) if configured_stages else len(inputs.get("equipment", []))
    for idx in range(stage_count):
        row = idx + 2
        if configured_stages:
            stage = configured_stages[idx]
            name = stage["name"]
            stage_yield = stage["yield_fraction"]
            category = stage.get("loss_category", "unspecified")
            recoverable_share = stage.get("recoverable_fraction")
            input_formula = "='Executive Summary'!B10" if idx == 0 else f"=E{row-1}"
            output_formula = f"=D{row}*C{row}"
            loss_formula = f"=D{row}-E{row}"
            recoverable_formula = f"=F{row}*{recoverable_share}" if recoverable_share is not None else None
            downstream_formula = f"PRODUCT(C{row+1}:C{stage_count+1})" if idx < stage_count - 1 else "1"
            capacity_formula = (f"=SUMIF(Equipment!B$2:B$100,B{row},Equipment!F$2:F$100)*"
                                f"'Production Inputs'!B4*'Production Inputs'!B5*'Production Inputs'!B6*"
                                f"'Production Inputs'!B7*{downstream_formula}")
        else:
            item = inputs.get("equipment", [])[idx]
            name = item.get("process_stage") or item.get("name")
            stage_yield, category, input_formula, output_formula, loss_formula, recoverable_formula = None, "not_modelled", None, None, None, None
            capacity_formula = f"=Equipment!F{row}*'Production Inputs'!B4*'Production Inputs'!B5*'Production Inputs'!B6*'Production Inputs'!B7"
        stage_sheet.append([idx + 1, name, stage_yield, input_formula, output_formula, loss_formula,
                            category, recoverable_formula, capacity_formula])

    costs = workbook.create_sheet("Operating Costs")
    costs.append(["Cost line", "Annual amount", "Unit / source"])
    costs.append(["Materials", """=IF(COUNT('Material BOM'!F2:F100)=COUNTA('Material BOM'!A2:A100),SUM('Material BOM'!F2:F100),"")""", result.get("currency_code")])
    electricity_intensity = inputs.get("electricity_kwh_per_t_accepted")
    electricity_formula = ("=0" if electricity_intensity == 0 else
        """=IF(OR('Production Inputs'!B8="",'Production Inputs'!B9=""),"",'Production Inputs'!B2*'Production Inputs'!B8*'Production Inputs'!B9)""")
    costs.append(["Electricity", electricity_formula if result.get("electricity_cost_per_year") is not None else None, result.get("currency_code")])
    costs.append(["Fuel", """=IF('Production Inputs'!B11="","",'Production Inputs'!B11)""", result.get("currency_code")])
    costs.append(["Labor", """=IF('Production Inputs'!B12="","",'Production Inputs'!B12)""", result.get("currency_code")])
    costs.append(["Other OPEX", """=IF('Production Inputs'!B13="","",'Production Inputs'!B13)""", result.get("currency_code")])
    maintenance_formula = """=IF(COUNT(Equipment!H2:H100)=COUNTA(Equipment!A2:A100),IF('Production Inputs'!B14="","",SUM(Equipment!H2:H100)+'Production Inputs'!B14),"")"""
    costs.append(["Maintenance", maintenance_formula, result.get("currency_code")])
    costs.append(["Annual OPEX", '=IF(COUNT(B2:B7)=6,SUM(B2:B7),"")', result.get("currency_code")])
    costs.append(["Cost per accepted tonne", """=IF(OR(B8="",'Production Inputs'!B2=""),"",B8/'Production Inputs'!B2)""", f"{result.get('currency_code')}/t"])

    if comparison:
        scenarios = workbook.create_sheet("Scenario Comparison")
        scenarios.append(["Scenario", "Comparable", "Annual OPEX", "Cost/accepted t", "Annual savings vs baseline", "Initial investment", "Incremental investment", "Payback years", "NPV", "Recommendation"])
        for item in comparison.get("scenarios", []):
            scenarios.append([item.get("name"), item.get("comparable"), item.get("annual_opex"), item.get("cost_per_accepted_t"), item.get("annual_savings_vs_baseline"), item.get("initial_investment"), item.get("incremental_investment_vs_baseline"), item.get("simple_payback_years"), item.get("npv_vs_baseline"), item.get("recommendation")])

    if lifecycle:
        life_input, life_result = lifecycle["input"], lifecycle["result"]
        ledger = workbook.create_sheet("Lifecycle Ledger")
        ledger.append(["Lifecycle study", f"Revision {lifecycle.get('study_revision')}"])
        ledger.append(["Currency", life_result.get("currency_code")])
        ledger.append(["Base year", life_input.get("base_year")])
        ledger.append(["Horizon years", life_input.get("horizon_years")])
        ledger.append(["Declared category completeness", ", ".join(life_input.get("complete_categories", []))])
        ledger.append(["Cost scope complete", life_result.get("cost_scope_complete")])
        ledger.append(["Tax treatment complete", life_result.get("tax_treatment_complete")])
        ledger.append(["CAPEX", _value(life_result.get("capex"))])
        ledger.append(["Annual OPEX", _value(life_result.get("annual_opex"))])
        ledger.append(["Working capital", _value(life_result.get("working_capital"))])
        ledger.append(["TCO", _value(life_result.get("tco"))])
        ledger.append(["Pre-tax unlevered NPV", _value(life_result.get("npv_pre_tax_unlevered"))])
        ledger.append(["Pre-tax unlevered IRR", _value(life_result.get("irr_pre_tax_unlevered"))])
        ledger.append([])
        ledger.append(["Cost line", "Category", "Amount", "Currency", "Evidence class", "Source", "Price date", "Tax treatment", "Escalation"])
        for line in life_input.get("cost_lines", []):
            ledger.append([line.get("name"), line.get("category"), line.get("amount"), line.get("currency_code"),
                           line.get("evidence_class"), line.get("source_reference"), line.get("price_date"),
                           line.get("tax_treatment"), line.get("escalation_fraction")])
        cashflows = workbook.create_sheet("Lifecycle Cash Flow")
        cashflows.append(["Year", "Annual production t", "Annual cost", "Cash flow", "Unit cost"])
        cashflows.append([0, None, None, life_result.get("cash_flows", [None])[0], None])
        for year in range(life_input.get("horizon_years", 0)):
            index = year + 1
            production = life_input.get("annual_production_t", [])
            costs = life_result.get("annual_costs", [])
            flows = life_result.get("cash_flows", [])
            unit_costs = life_result.get("unit_cost_by_year", [])
            cashflows.append([index, production[year] if year < len(production) else None,
                              costs[year] if year < len(costs) else None,
                              flows[index] if index < len(flows) else None,
                              unit_costs[year] if year < len(unit_costs) else None])

    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="245A46")
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        for column in sheet.columns:
            width = min(52, max(14, max(len(str(cell.value or "")) for cell in column) + 2))
            sheet.column_dimensions[get_column_letter(column[0].column)].width = width
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def build_pdf(project: dict, inputs: dict, result: dict, comparison: dict | None = None,
              lifecycle: dict | None = None) -> bytes:
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(A4), rightMargin=14*mm, leftMargin=14*mm,
                            topMargin=12*mm, bottomMargin=12*mm)
    styles = getSampleStyleSheet()
    story = [Paragraph("Industrial OS Designer · Preliminary Factory Screening", styles["Title"]),
             Paragraph(f"Project: {escape(str(project.get('name')))} | Mode: {escape(str(project.get('mode')))} | Route: Steel re-rolling", styles["Normal"]),
             Paragraph(f"Calculation: {escape(str(result.get('calculation_version')))} | Input revision: {project.get('input_revision')} | Status: {escape(str(result.get('architecture', {}).get('design_status')))}", styles["Normal"]), Spacer(1, 6*mm)]
    summary = [["Accepted output", "Required feed", "Capacity", "Feasible", "Annual OPEX", "Unit cost"],
               [f"{result.get('accepted_output_t_per_year')} t/y", f"{result.get('required_feed_t_per_year')} t/y",
                f"{result.get('capacity_t_per_year')} t/y", str(result.get('capacity_feasible')),
                _value(result.get('annual_opex')), _value(result.get('cost_per_accepted_t'))]]
    story.append(Table(summary, repeatRows=1, style=TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#245A46")), ("TEXTCOLOR", (0,0), (-1,0), colors.white),
        ("GRID", (0,0), (-1,-1), 0.4, colors.HexColor("#CCD5CE")), ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("PADDING", (0,0), (-1,-1), 6)])))
    story += [Spacer(1, 5*mm), Paragraph("Process stages and material balance", styles["Heading2"])]
    stage_rows = [["Stage", "Input t/y", "Output t/y", "Loss t/y", "Loss category", "Accepted capacity t/y"]]
    stage_rows += [[item.get("name"), _value(item.get("input_t_per_year")), _value(item.get("output_t_per_year")),
                    _value(item.get("loss_t_per_year")), item.get("loss_category"), _value(item.get("accepted_capacity_t_per_year"))]
                   for item in result.get("process_stages", [])]
    story.append(Table(stage_rows, repeatRows=1, style=TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#E8F0EB")),
        ("GRID", (0,0), (-1,-1), 0.4, colors.HexColor("#CCD5CE")), ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("PADDING", (0,0), (-1,-1), 5)])))
    story += [Spacer(1, 5*mm), Paragraph("Equipment schedule", styles["Heading2"])]
    eq_rows = [["Equipment", "Stage", "Units", "Rated t/h", "Effective t/h", "CAPEX", "Price status"]]
    eq_rows += [[i.get("equipment"), i.get("process_stage") or "Not mapped", i.get("quantity"),
                 i.get("rated_capacity_t_per_hour_per_unit"), i.get("effective_capacity_t_per_hour"),
                 _value(i.get("capex")), i.get("price_status")] for i in result.get("architecture", {}).get("equipment_schedule", [])]
    story.append(Table(eq_rows, repeatRows=1, style=TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#E8F0EB")),
        ("GRID", (0,0), (-1,-1), 0.4, colors.HexColor("#CCD5CE")), ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("PADDING", (0,0), (-1,-1), 5)])))
    story += [Spacer(1, 5*mm), Paragraph("Materials", styles["Heading2"])]
    mat_rows = [["Material", "Grade", "Qty t/y", "Landed price", "Annual cost", "Evidence"]]
    mat_rows += [[i.get("material"), i.get("grade"), i.get("quantity_t_per_year"), _value(i.get("landed_price_per_t")),
                  _value(i.get("annual_cost")), i.get("evidence")] for i in result.get("architecture", {}).get("material_requirements", [])]
    story.append(Table(mat_rows, repeatRows=1, style=TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#E8F0EB")),
        ("GRID", (0,0), (-1,-1), 0.4, colors.HexColor("#CCD5CE")), ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("PADDING", (0,0), (-1,-1), 5)])))
    story += [Spacer(1, 5*mm), Paragraph("Assumptions and engineering limitations", styles["Heading2"])]
    for item in result.get("limitations", []):
        story.append(Paragraph(f"• {item}", styles["BodyText"]))
    story.append(Paragraph(escape(str(result.get("data_quality", {}).get("calculation_scope", ""))), styles["BodyText"]))
    if comparison:
        story += [Spacer(1, 5*mm), Paragraph("Scenario comparison", styles["Heading2"])]
        comp_rows = [["Scenario", "Comparable", "Annual OPEX", "Unit cost", "Savings", "Investment", "Payback", "NPV"]]
        comp_rows += [[i.get("name"), str(i.get("comparable")), _value(i.get("annual_opex")),
                       _value(i.get("cost_per_accepted_t")), _value(i.get("annual_savings_vs_baseline")),
                       _value(i.get("initial_investment")), _value(i.get("simple_payback_years")),
                       _value(i.get("npv_vs_baseline"))] for i in comparison.get("scenarios", [])]
        story.append(Table(comp_rows, repeatRows=1, style=TableStyle([
            ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#E8F0EB")),
            ("GRID", (0,0), (-1,-1), 0.4, colors.HexColor("#CCD5CE")), ("VALIGN", (0,0), (-1,-1), "TOP"),
            ("PADDING", (0,0), (-1,-1), 5)])))
    if lifecycle:
        life_input, life_result = lifecycle["input"], lifecycle["result"]
        story += [Spacer(1, 5*mm), Paragraph("Lifecycle economics · user-entered scope", styles["Heading2"])]
        life_rows = [["Study revision", "Cost scope complete", "CAPEX", "Annual OPEX", "TCO", "Pre-tax NPV", "Pre-tax IRR"],
                     [str(lifecycle.get("study_revision")), str(life_result.get("cost_scope_complete")),
                      _value(life_result.get("capex")), _value(life_result.get("annual_opex")),
                      _value(life_result.get("tco")), _value(life_result.get("npv_pre_tax_unlevered")),
                      _value(life_result.get("irr_pre_tax_unlevered"))]]
        story.append(Table(life_rows, repeatRows=1, style=TableStyle([
            ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#E8F0EB")),
            ("GRID", (0,0), (-1,-1), 0.4, colors.HexColor("#CCD5CE")),
            ("VALIGN", (0,0), (-1,-1), "TOP"), ("PADDING", (0,0), (-1,-1), 5)])))
        story.append(Paragraph(
            f"Lifecycle study uses revision {lifecycle.get('study_revision')}, base year {life_input.get('base_year')}, "
            f"horizon {life_input.get('horizon_years')} years and declared categories: "
            f"{escape(', '.join(life_input.get('complete_categories', [])))}. "
            "The calculation is preliminary, pre-tax and unlevered; see the lifecycle input register for line-level sources and exclusions.",
            styles["BodyText"]))
    doc.build(story)
    return output.getvalue()
