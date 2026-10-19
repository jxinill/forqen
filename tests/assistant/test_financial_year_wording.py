"""Tool descriptions and template wording follow the business's financial year start (identical for April)."""

from __future__ import annotations

import json
from datetime import date

from forqen.assistant.core.periods import financial_year, financial_year_label, financial_year_wording


def descriptions(registry, ctx) -> str:
    return json.dumps([(t.description, t.parameters) for t in registry.provider_tools(ctx)], ensure_ascii=False)


def test_tool_descriptions_name_the_business_s_start_month(registry, seeded):
    april = descriptions(registry, seeded)
    assert "from 1 April" in april
    with financial_year(1):
        january = descriptions(registry, seeded)
    assert "from 1 January" in january and "1 April" not in january
    assert january == april.replace("1 April", "1 January")  # nothing else changes
    with financial_year(4):
        assert descriptions(registry, seeded) == april  # April: byte-identical


def test_wording_and_labels():
    assert financial_year_wording("this_financial_year = from 1 April.") == "this_financial_year = from 1 April."
    with financial_year(7):
        assert financial_year_wording("this_financial_year = from 1 April.") == "this_financial_year = from 1 July."
    assert financial_year_label(date(2026, 4, 1)) == "2026–27" and financial_year_label(date(2026, 1, 1)) == "2026"


def test_a_template_answer_names_the_calendar_year_for_a_january_start(assistant, seeded):
    from .conftest import ScriptedProvider

    from dataclasses import replace

    helper = assistant(ScriptedProvider([]))
    helper.templates = True
    january_business = replace(seeded, business=replace(seeded.business, fy_start_month=1))  # the business's own setting
    jan = helper.answer(january_business, "How is my business doing this financial year?")
    april = helper.answer(seeded, "How is my business doing this financial year?")
    assert "financial year 2026 so far" in jan.text and "2026–27" not in jan.text
    assert "financial year 2026–27 so far" in april.text
