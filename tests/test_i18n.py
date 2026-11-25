"""The language framework: catalogs complete and consistent, nothing written outside them, the setting per person with the
business default, the fallback to English, the review spreadsheet both ways, WhatsApp messages unchanged, and numbers
that stay Latin digits with Indian grouping in every language."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest

from forqen.config import PROJECT_ROOT
from forqen.i18n import DEFAULT_LANGUAGE, LANGUAGES, Lazy, current_language, in_english, in_language, lt, reload_catalogs, set_language, tr
from forqen.errors import ValidationError
from forqen import i18n
from forqen.i18n import guard, review

FORQEN = PROJECT_ROOT / "forqen"
SKIP = ("demo/", "ai/", "i18n/", "ca_pack_files.py", "data/database.py", "data/seed.py", "config.py", "app_factory.py",
        "assistant/core/contracts.py", "assistant/core/registry.py", "assistant_plugin.py", "metrics/engine.py", "demo_reset.py", "data/backups.py")  # fmt: skip
ERRORS_ONLY = ("modules/", "services/", "models/", "data/", "assistant/", "data_control.py", "demo_reset.py", "onboarding.py", "samples.py")
INDIAN_DIGITS = re.compile(r"[०-९૦-૯]")


@pytest.fixture(autouse=True)
def english_afterwards():
    yield
    set_language(DEFAULT_LANGUAGE)


@pytest.fixture
def temporary_catalogs(tmp_path):
    """A copy of the catalogs a test may change. The real ones are read again afterwards."""
    for language in ("en", "hi", "gu", "hi_latn"):
        (tmp_path / f"{language}.json").write_text((review.CATALOGS / f"{language}.json").read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(review, "CATALOGS", tmp_path)
        patch.setattr(i18n, "CATALOGS", tmp_path)
        reload_catalogs()
        yield tmp_path
    reload_catalogs()


# ------------------------------------------------------------------ the guard


def test_no_user_facing_string_is_written_outside_the_catalogs():
    assert guard.scan(FORQEN, errors_only_under=ERRORS_ONLY, skip=SKIP) == []


@pytest.mark.parametrize("planted", [
    'st.button("Save this now")',
    'st.caption(f"Saved {n} records today")',
    'st.selectbox("Pick one", options, help="Choose the right one")',
    'html = badge("Not secure at all", "warning")',
    'head = _card_head("Due today", "task_alt")',
    'sample_notice("import your own sales")',
    'raise ValidationError("That date is wrong")',
    'st.html(f\'<div class="x"><h2>What would you like to know?</h2>{y}</div>\')',
])  # fmt: skip
def test_the_guard_finds_a_planted_string(planted):
    assert guard.stray_strings(planted), planted


@pytest.mark.parametrize("fine", [
    'st.button(tr("a.key"))',
    'st.html(f\'<div class="fq-card"><span>{escape(tr("a.key"))}</span></div>\')',
    'logger.warning("Could not read the file")',
    'st.selectbox(tr("a.key"), options, key="fq_picker")',
    'st.date_input(tr("a.key"), format="DD/MM/YYYY")',
])  # fmt: skip
def test_the_guard_leaves_catalogued_and_code_strings_alone(fine):
    assert guard.stray_strings(fine) == []


def test_every_key_the_code_uses_exists():
    english = review.read_catalog("en")
    used = set()
    for path in FORQEN.rglob("*.py"):
        used |= set(re.findall(r'\b(?:tr|lt)\(\s*"([a-z_]+(?:\.[a-zA-Z0-9_]+)+)"', path.read_text(encoding="utf-8")))
    assert sorted(used - set(english)) == []


def test_a_format_func_returns_plain_text():
    """Streamlit gives a format_func's result to protobuf as it is: a Lazy there would show its English."""
    import ast

    wrong = []
    for path in (FORQEN / "frontend").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.keyword) and node.arg == "format_func" and isinstance(node.value, ast.Lambda):
                body = node.value.body
                if not (isinstance(body, ast.Call) and getattr(body.func, "id", "") == "str"):
                    wrong.append(f"{path.name}:{body.lineno}")
    assert wrong == []


def test_from_english_finds_a_fixed_sentence_and_leaves_the_rest():
    from forqen.i18n import from_english

    with in_language("hi"):
        assert from_english("No staff, tasks or reminders have been added yet.") == "अभी कोई स्टाफ़, काम या रिमाइंडर नहीं जोड़ा गया।"
        assert from_english("Showing 12 of 13.") == "Showing 12 of 13."
    assert from_english("No staff, tasks or reminders have been added yet.") == "No staff, tasks or reminders have been added yet."


# ------------------------------------------------------------------ the catalogs


@pytest.mark.parametrize("language", ["hi", "gu"])
def test_no_key_is_missing(language):
    assert review.missing_keys(language) == []


def test_the_missing_key_report_lists_a_planted_key(temporary_catalogs):
    english = review.read_catalog("en")
    english["planted.key"] = "Only in English"
    review.write_catalog("en", english)
    assert review.missing_keys("hi") == ["planted.key"] == review.missing_keys("gu")


@pytest.mark.parametrize("language", ["hi", "gu"])
def test_placeholders_agree_with_english(language):
    assert review.broken_placeholders(language) == []


def test_a_placeholder_the_translation_invents_is_broken(temporary_catalogs):
    hindi = review.read_catalog("hi")
    hindi["home.hello"] = {"text": "नमस्ते, {nam}", "status": "to review"}
    review.write_catalog("hi", hindi)
    assert "home.hello" in review.broken_placeholders("hi")


def test_a_translation_may_drop_only_an_english_plural_ending():
    assert not review.placeholder_problem("{count} batch{value}", "{count} बैच")
    assert review.placeholder_problem("{count} batches", "बैच")
    assert review.placeholder_problem("batches", "{count} बैच")


@pytest.mark.parametrize("language", ["hi", "gu"])
def test_every_translation_is_marked_for_review(language):
    catalog = review.read_catalog(language)
    wrong = {k: v["status"] for k, v in catalog.items() if v["status"] != ("written earlier" if k.startswith("whatsapp.") else "to review")}
    assert wrong == {}


@pytest.mark.parametrize("language", ["hi", "gu"])
def test_digits_stay_latin(language):
    assert [k for k, v in review.read_catalog(language).items() if INDIAN_DIGITS.search(v["text"])] == []


def test_every_language_names_the_compact_amount_words():
    with in_language("hi"):
        assert "लाख" in tr("finance.charts.lakh")
    with in_language("gu"):
        assert "લાખ" in tr("finance.charts.lakh")


# ------------------------------------------------------------------ choosing the language


def test_a_key_missing_from_a_language_falls_back_to_english(temporary_catalogs):
    hindi = review.read_catalog("hi")
    del hindi["home.hello"]
    review.write_catalog("hi", hindi)
    assert tr("home.hello", lang="hi", name="Asha") == "Hello, Asha"


def test_an_unknown_language_is_english():
    set_language("xx")
    assert current_language() == "en"
    assert tr("home.hello", name="Asha") == "Hello, Asha"


def test_an_unknown_key_is_an_error_not_a_blank():
    with pytest.raises(KeyError):
        tr("no.such.key")


def test_lazy_text_follows_the_current_language():
    text = lt("home.ai_on")
    assert isinstance(text, Lazy)
    assert str(text) == "AI on"
    with in_language("hi"):
        assert str(text) == "AI चालू"
        assert f"{text}" == "AI चालू"
    with in_language("gu"):
        assert str(text) == "AI ચાલુ"


def test_in_english_holds_for_documents_whatever_the_setting():
    @in_english
    def document() -> str:
        return tr("home.ai_on")

    with in_language("gu"):
        assert document() == "AI on"
        assert current_language() == "gu"


def test_the_language_is_per_person_and_the_business_default_is_for_those_who_chose_none(tmp_path, monkeypatch):
    monkeypatch.setenv("FORQEN_ENV_FILE", "")
    monkeypatch.setenv("FORQEN_ENV", "test")
    monkeypatch.setenv("FORQEN_DATABASE_PATH", str(tmp_path / "language.db"))
    monkeypatch.setenv("FORQEN_AI_PROVIDER", "none")
    from forqen.app_factory import build_services

    services = build_services()
    asha = services.auth.sign_in("usr_demo_asha")
    assert asha.user.language == ""  # chooses nothing: the business default applies
    services.accounts.set_language(asha, "gu")
    assert services.auth.sign_in("usr_demo_asha").user.language == "gu"
    assert services.auth.sign_in("usr_demo_neha").user.language == ""  # one person's choice is theirs alone
    with pytest.raises(ValidationError):
        services.accounts.set_language(asha, "xx")
    ctx = services.access.open_business(asha, "biz_demo_traders")
    assert ctx.business.default_language == "en"
    services.businesses.set_default_language(ctx, "hi")
    assert services.access.open_business(asha, "biz_demo_traders").business.default_language == "hi"
    other = services.access.open_business(asha, "biz_demo_kitchen")
    assert other.business.default_language == "en"  # one business's default is its own


# ------------------------------------------------------------------ the review spreadsheet


def test_the_spreadsheet_has_every_key_and_the_six_columns(temporary_catalogs, tmp_path):
    from openpyxl import load_workbook

    path = tmp_path / "review.xlsx"
    count = review.export_review(path, FORQEN)
    rows = list(load_workbook(path, read_only=True).active.iter_rows(values_only=True))
    assert rows[0] == ("key", "English", "Hindi", "Gujarati", "where it appears", "status")
    assert len(rows) - 1 == count == len(review.read_catalog("en"))
    by_key = {r[0]: r for r in rows[1:]}
    row = by_key["home.money_in_and_out"]
    assert row[1] == "Money in and out" and row[2] and row[3] and row[2] != row[1]  # Hindi and Gujarati are filled in
    assert "home.py" in row[4] and row[5] in ("to review", "reviewed")


def _correct(path: Path, key: str, column: str, text: str, status: str | None = None) -> None:
    from openpyxl import load_workbook

    book = load_workbook(path)
    sheet = book.active
    header = [c.value for c in sheet[1]]
    for row in sheet.iter_rows(min_row=2):
        if row[0].value == key:
            row[header.index(column)].value = text
            if status:
                row[header.index("status")].value = status
    book.save(path)


def test_a_correction_comes_back_into_the_catalog(temporary_catalogs, tmp_path):
    path = tmp_path / "review.xlsx"
    review.export_review(path, FORQEN)
    _correct(path, "home.ai_on", "Gujarati", "AI ચાલુ છે")
    report = review.apply_review(path)
    assert report["changed"] == 1 and report["refused"] == 0
    assert review.read_catalog("gu")["home.ai_on"] == {"text": "AI ચાલુ છે", "status": "to review"}


def test_reviewing_only_gujarati_leaves_hindi_waiting_and_survives_the_next_export(temporary_catalogs, tmp_path):
    from openpyxl import load_workbook

    path = tmp_path / "review.xlsx"
    review.export_review(path, FORQEN)
    _correct(path, "home.ai_on", "Gujarati", "AI ચાલુ છે", "reviewed")
    assert review.apply_review(path, languages=("gu",))["changed"] == 1
    assert review.read_catalog("gu")["home.ai_on"]["status"] == "reviewed"
    assert review.read_catalog("hi")["home.ai_on"]["status"] == "to review"
    review.export_review(path, FORQEN)
    rows = load_workbook(path, read_only=True).active.iter_rows(values_only=True)
    assert next(r for r in rows if r[0] == "home.ai_on")[5] == "hi: to review; gu: reviewed"
    assert review.apply_review(path)["changed"] == 0  # the next round changes nothing by itself


def test_a_correction_with_a_broken_placeholder_is_refused(temporary_catalogs, tmp_path):
    path = tmp_path / "review.xlsx"
    review.export_review(path, FORQEN)
    _correct(path, "home.hello", "Hindi", "नमस्ते, {nam}")
    before = review.read_catalog("hi")["home.hello"]
    assert review.apply_review(path)["refused"] == 1
    assert review.read_catalog("hi")["home.hello"] == before


def test_exporting_and_applying_unchanged_changes_nothing(temporary_catalogs, tmp_path):
    path = tmp_path / "review.xlsx"
    review.export_review(path, FORQEN)
    before = review.read_catalog("gu")
    assert review.apply_review(path)["changed"] == 0
    assert review.read_catalog("gu") == before


# ------------------------------------------------------------------ WhatsApp messages


BEFORE = json.loads((Path(__file__).parent / "whatsapp_messages_before_languages.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("language", sorted(BEFORE))
def test_whatsapp_words_are_unchanged_byte_for_byte(language):
    for key, text in BEFORE[language].items():
        assert tr(key, lang=language) == text, key


@pytest.mark.parametrize("sender", ["en", "hi", "gu"])
def test_a_whatsapp_message_follows_the_customer_not_the_sender(sender):
    from forqen.modules.finance.reminders import Language, invoice_message

    def message(language):
        return invoice_message(language, customer="Asha", business="Traders", number="INV-1", amount_paise=1_50_000_00, due=date(2026, 11, 3), upi_id="shop@okbank")

    with in_language("en"):
        expected = {language: message(language) for language in Language}
    with in_language(sender):
        assert {language: message(language) for language in Language} == expected


# ------------------------------------------------------------------ numbers


@pytest.mark.parametrize("language", ["en", "hi", "gu"])
def test_money_keeps_latin_digits_indian_grouping_and_the_rupee_sign(language):
    from forqen.modules.finance.money import format_inr

    with in_language(language):
        assert format_inr(12_34_567_00) == "₹12,34,567"


def test_the_language_names_are_each_in_their_own_script():
    assert LANGUAGES == {"en": "English", "hi": "हिन्दी", "gu": "ગુજરાતી"}


def test_the_privacy_page_says_the_english_version_is_the_reference():
    for language, word in (("hi", "अंग्रेज़ी"), ("gu", "અંગ્રેજી")):
        assert word in tr("privacy.english_is_the_reference", lang=language)
    from forqen.frontend.pages import privacy

    assert "privacy.english_is_the_reference" in Path(privacy.__file__).read_text(encoding="utf-8")


# ------------------------------------------------------------------ layout at phone width


# Short labels sit side by side on a phone; the longest that still fits one line in the navigation and on a button.
NAV = re.compile(r'^(nav\.|main\.)')


@pytest.mark.parametrize("language", ["hi", "gu"])
def test_navigation_labels_fit_a_phone(language):
    english = review.read_catalog("en")
    catalog = review.read_catalog(language)
    long = {k: v["text"] for k, v in catalog.items() if NAV.match(k) and len(english[k]) <= 24 and len(v["text"]) > 34}
    assert long == {}


@pytest.mark.parametrize("language", ["hi", "gu"])
def test_card_titles_on_home_fit_a_phone(language):
    with in_language(language):
        for key in ("home.due_today", "home.getting_started", "home.revenue_expenses", "home.cash_receivables", "home.expense_breakdown", "home.monthly_profit", "home.total_revenue"):
            assert len(tr(key)) <= 26, key


def test_the_theme_lets_long_text_wrap_and_uses_the_bundled_fonts():
    from forqen.frontend.design.theme import stylesheet

    css = stylesheet()
    assert "overflow-wrap" in css
    assert "Noto Sans Devanagari" in css and "Noto Sans Gujarati" in css


def test_the_fonts_are_bundled_with_their_licences():
    fonts = PROJECT_ROOT / "static" / "fonts"
    for name in ("NotoSansDevanagari.ttf", "NotoSansGujarati.ttf"):
        assert (fonts / name).stat().st_size > 100_000
    assert len(list(fonts.glob("*OFL*"))) >= 2
    config = (PROJECT_ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    assert "NotoSansDevanagari.ttf" in config and "NotoSansGujarati.ttf" in config
