from recoverready.engine import build_plan
from recoverready.models import PlanRequest
from recoverready.reports import report_html


def test_report_escapes_and_reuses_saved_decisions(catalog):
    plan = build_plan(catalog, PlanRequest(scenario_id="FX-DELETION"), "test-report")
    plan.public["scenario_name"] = "<script>alert('injected')</script>"
    report = report_html(plan.public, plan.decisions, [])
    assert "<script>" not in report
    assert "&lt;script&gt;" in report
    assert "INTEGRITY_FAILED" in report and "FX-LINUX-P1" in report and "test-report" in report
