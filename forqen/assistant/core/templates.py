"""Template answers: common questions answered by Forqen itself, from fixed tool calls, without AI.

Each module declares its own intents (`Intent` in its manifest): phrasings, the tools to call and how to write the
answer. This file only decides, conservatively, whether a question is one of them; it never names a module.

Matching works on the question as typed:
1. lower-case, straight apostrophes, common contractions expanded, polite fillers removed ("please", "can you",
   "show me"), punctuation dropped;
2. at most one unambiguous period phrase ("last month", "this financial year", ...) is taken out and later resolved
   by the shared period resolver; anything else that looks like a date ("this quarter", "in August", "2026", "Q2",
   any number) means no match;
3. blockers: comparisons, "why", conditions ("only", "except", ...), quotes and follow-up pronouns ("that", "it")
   mean no match, unless the intent says it handles comparisons or explains changes;
4. what remains must match one of the intent's phrasings in full. Exactly one intent may match.

An intent may also accept "this week" / "last week" or "in <month>" (`Intent.extra_periods`); anything more ("in
September 2026", "last year", a range) still means no match. These resolve to fixed dates (periods.py).

No match is never an error: the question simply goes to the AI (or, without AI, to the verified-figures router).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from forqen.i18n import tr

from .contracts import Intent, ModuleManifest, PeriodUse
from .phrasings import canonical_question, is_indian_script
from .periods import (
    MONTHS,
    Period,
    PeriodName,
    financial_year_label,
    named_month_period,
    resolve_period,
    span_text,
    today_period,
    week_period,
)

_CONTRACTIONS = (
    (r"\bwhat's\b", "what is"), (r"\bhow's\b", "how is"), (r"\bwho's\b", "who is"), (r"\bwhere's\b", "where is"),
    (r"\bdidn't\b", "did not"), (r"\bdoesn't\b", "does not"), (r"\bisn't\b", "is not"), (r"\baren't\b", "are not"),
    (r"\bi'm\b", "i am"), (r"\bwe're\b", "we are"), (r"\bi've\b", "i have"), (r"\bwe've\b", "we have"),
)  # fmt: skip
_FILLERS = re.compile(
    r"\b(please|kindly|can you|could you|would you|will you|tell me|show me|let me know|let me see|i want to know|"
    r"i would like to know|i'd like to know|give me|quickly|briefly)\b"
)
# One period phrase per question, each mapped to a named period of the shared resolver.
_PERIODS: tuple[tuple[str, PeriodName], ...] = (
    (r"(?:so far )?this financial year(?: so far)?|this fiscal year|financial year to date|this fy", PeriodName.THIS_FINANCIAL_YEAR),
    (r"last financial year|last fiscal year|previous financial year|last fy", PeriodName.LAST_FINANCIAL_YEAR),
    (r"(?:the )?(?:last|past) (?:3|three) months", PeriodName.LAST_3_MONTHS),
    (r"(?:the )?(?:last|past) (?:6|six) months", PeriodName.LAST_6_MONTHS),
    (r"(?:so far )?this month(?: so far)?|month to date", PeriodName.THIS_MONTH),
    (r"(?:the )?last month|(?:the )?previous month", PeriodName.LAST_MONTH),
    (r"(?:of )?all time|since the (?:start|beginning)|in total", PeriodName.ALL),
)  # fmt: skip
_PERIOD = re.compile(r"\b(?:in |for |during |over )?(?:" + "|".join(f"(?P<p{i}>{p})" for i, (p, _) in enumerate(_PERIODS)) + r")\b")
# Anything else that names a time: the template cannot honour it, so the AI must handle the question.
_OTHER_TIME = re.compile(
    r"\d|\b(quarter|week|weekly|yesterday|today|tomorrow|daily|year|years|annual|q[1-4]|fy\d*|"
    r"jan(uary)?|feb(ruary)?|march|apr(il)?|may|june?|july?|aug(ust)?|sep(t|tember)?|oct(ober)?|nov(ember)?|dec(ember)?|"
    r"diwali|season|festival|morning|evening|night|hour|since|until|till|before|after|between)\b"
)
_COMPARISON = re.compile(r"\b(compare|compared|comparing|comparison|versus|vs|than|against|relative to)\b")
_CAUSE = re.compile(r"\b(why|reason|reasons|because|cause|caused|causes|explain why)\b")
_CONDITION = re.compile(r"\b(only|except|excluding|exclude|without|apart from|other than|besides|but not|unless|if|when|where the)\b")
_WEEK = re.compile(r"\b(?:in |for |during |over )?(?P<which>this|last) week\b")
_TODAY = re.compile(r"\b(?:for |from )?today\b")
# "in 30 days", "in the next 30 days", "30 days from now": a forward-looking 30 days from today (opt-in per intent)
_NEXT_30 = re.compile(r"\b(?:in|over|during|for) (?:the next )?30 days(?: from (?:now|today))?\b|\b30 days from (?:now|today)\b")
# "in september", "in sep", "in sept"
_MONTH = re.compile(r"\b(?:in|for|during) (?P<month>" + "|".join(f"{m[:3]}(?:{m[3:]})?" for m in MONTHS) + r"|sept)\b")
_FOLLOW_UP = re.compile(r"\b(it|that|those|these|them|this one|the same|again|also|instead|more detail|in detail)\b")


@dataclass(frozen=True)
class IntentMatch:
    intent: Intent
    module: ModuleManifest
    period_name: str | None  # a PeriodName value, or None for an as-of-today intent
    stated_period: bool
    dates: Period | None = None  # a week or named month (period_name is then "custom")
    subject: str = ""  # what a subject phrasing named, passed to the intent's tools as `subject`
    extra_kind: str = ""  # "week", "month", "today" or "next_30_days", when one of those named the dates


def normalise(question: str) -> str:
    text = question.lower().replace("’", "'").replace("‘", "'")
    for pattern, replacement in _CONTRACTIONS:
        text = re.sub(pattern, replacement, text)
    text = _FILLERS.sub(" ", text)
    text = re.sub(r"[?!.,;:]+", " ", text)
    return " ".join(text.split())


def _take_period(text: str) -> tuple[str, PeriodName | None, bool]:
    """(text without the period phrase, the period, False if more than one period phrase was found)."""
    found = list(_PERIOD.finditer(text))
    if not found:
        return text, None, True
    if len(found) > 1:
        return text, None, False
    match = found[0]
    index = next(int(k[1:]) for k, v in match.groupdict().items() if v)
    rest = " ".join((text[: match.start()] + " " + text[match.end() :]).split())
    return rest, _PERIODS[index][1], True


def _take_extra_period(text: str, today: date) -> tuple[str, str, Period] | None:
    """(text without it, "week" | "month" | "today" | "next_30_days", the dates) when the question names exactly one
    such phrase."""
    found = [("week", m) for m in _WEEK.finditer(text)] + [("month", m) for m in _MONTH.finditer(text)]
    found += [("today", m) for m in _TODAY.finditer(text)]
    found += [("next_30_days", m) for m in _NEXT_30.finditer(text)]
    if len(found) != 1:
        return None
    kind, match = found[0]
    if kind == "week":
        dates = week_period(match.group("which"), today)
    elif kind == "today":
        dates = today_period(today)
    elif kind == "next_30_days":
        end = today + timedelta(days=29)
        dates = Period(today, end, f"The next 30 days ({span_text(today, end)})")
    else:
        name = match.group("month")
        dates = named_month_period(next(i for i, m in enumerate(MONTHS, 1) if m.startswith(name[:3])), today)
    return " ".join((text[: match.start()] + " " + text[match.end() :]).split()), kind, dates


def match_intent(question: str, modules, default_period: str | None = None, today: date | None = None) -> IntentMatch | None:
    """The one intent this question asks for, or None. `modules` are the registered manifests the user may use.
    `today` resolves weeks and named months (only intents that accept them); without it they never match."""
    if not question or any(q in question for q in ('"', "“", "”")):
        return None
    english = canonical_question(question)  # Hindi, Gujarati, Hinglish: only when it matches in full
    if english is not None:
        question = english
    elif is_indian_script(question):
        return None
    if (named := _match_subject(question, modules)) is not None:
        return named
    text = normalise(question)
    extra = _take_extra_period(text, today) if today is not None else None
    if extra is not None:
        return _match_extra(extra, modules)
    rest, period, single = _take_period(text)
    if not single or not rest or _OTHER_TIME.search(rest) or _CONDITION.search(rest) or _FOLLOW_UP.search(rest):
        return None
    found: list[IntentMatch] = []
    for module in modules:
        for intent in module.intents:
            if intent.extra_period_required:
                continue  # matched only with its week, month or "today" (below)
            if _COMPARISON.search(rest) and not intent.comparison:
                continue
            if _CAUSE.search(rest) and not intent.explains_causes:
                continue
            if not any(re.fullmatch(p, rest) for p in intent.phrasings):
                continue
            if intent.period is PeriodUse.NONE:
                if period is not None:
                    continue  # "who owes me money last month": an as-of-today answer cannot honour it
                found.append(IntentMatch(intent, module, None, False))
                continue
            name = (period or PeriodName(default_period or PeriodName.LAST_MONTH)).value
            if intent.period is PeriodUse.SPECIFIC and name == PeriodName.ALL.value:
                if period is not None:
                    continue  # "why did expenses go up of all time": nothing to compare it with
                name = PeriodName.LAST_MONTH.value
            found.append(IntentMatch(intent, module, name, period is not None))
    return found[0] if len(found) == 1 else None


def _match_subject(question: str, modules) -> IntentMatch | None:
    """An intent's subject phrasing. A period or a condition in the subject stops the match, as for any other question."""
    text = " ".join(question.lower().split()).rstrip("?!. ")
    for module in modules:
        for intent in module.intents:
            for pattern in intent.subject_phrasings:
                if match := re.fullmatch(pattern, text):
                    words = normalise(match["subject"])
                    if _take_period(words)[1] is not None or not _take_period(words)[2] or _CONDITION.search(words) or _FOLLOW_UP.search(words):
                        return None
                    return IntentMatch(intent, module, None, False, subject=match["subject"])
    return None


def _match_extra(extra: tuple[str, str, Period], modules) -> IntentMatch | None:
    rest, kind, dates = extra
    _, other, single = _take_period(rest)
    if not rest or other is not None or not single or _OTHER_TIME.search(rest) or _CONDITION.search(rest) or _FOLLOW_UP.search(rest):
        return None  # "in september last year", "in september 2026", "last week of august": no match
    found = [IntentMatch(intent, module, PeriodName.CUSTOM.value, True, dates, extra_kind=kind)
             for module in modules for intent in module.intents
             if kind in intent.extra_periods
             and not (_COMPARISON.search(rest) and not intent.comparison) and not (_CAUSE.search(rest) and not intent.explains_causes)
             and any(re.fullmatch(p, rest) for p in intent.phrasings)]  # fmt: skip
    return found[0] if len(found) == 1 else None


def match_opening(found: IntentMatch, today: date, coverage: tuple[date, date] | None = None) -> str:
    """The first words of the answer for a matched intent (a week or named month states its exact dates)."""
    if found.dates is None:
        return opening(found.period_name, today, coverage)
    d = found.dates
    if found.extra_kind in ("today", "next_30_days"):
        return d.label
    if found.extra_kind == "week":
        return d.label[:-1] + (tr("assistant.opening.still_in_progress") if d.note else ")")
    if d.note:  # the current month, to date
        return tr("assistant.opening.so_far_in_month", month=_month(d.start), span=span_text(d.start, d.end))
    return tr("assistant.opening.in_month", month=_month(d.start))


def _month(day: date) -> str:
    return f"{tr(f'dates.month_{day.month}')} {day.year}"


def opening(period_name: str | None, today: date, coverage: tuple[date, date] | None = None) -> str:
    """The first words of a template answer, naming the period it covers."""
    if period_name is None:
        return tr("assistant.opening.as_of", day=today.day, month=_month(today))
    period: Period = resolve_period(period_name, today)
    s, e = period.start, period.end
    match PeriodName(period_name):
        case PeriodName.LAST_MONTH:
            return tr("assistant.opening.in_month", month=_month(s))
        case PeriodName.THIS_MONTH:
            return tr("assistant.opening.so_far_this_month", first=s.day, last=e.day, month=_month(e))
        case PeriodName.LAST_3_MONTHS | PeriodName.LAST_6_MONTHS:
            months = 3 if period_name == PeriodName.LAST_3_MONTHS.value else 6
            return tr("assistant.opening.last_months", months=months, start=_month(s), end=_month(e))
        case PeriodName.THIS_FINANCIAL_YEAR:
            return tr("assistant.opening.this_fy", label=financial_year_label(s), start=f"{s.day} {_month(s)}", end=f"{e.day} {_month(e)}")
        case PeriodName.LAST_FINANCIAL_YEAR:
            return tr("assistant.opening.last_fy", label=financial_year_label(s), start=f"{s.day} {_month(s)}", end=f"{e.day} {_month(e)}")
        case _:
            if coverage:
                return tr("assistant.opening.all_records_between", start=f"{coverage[0].day} {_month(coverage[0])}", end=f"{coverage[1].day} {_month(coverage[1])}")
            return tr("assistant.opening.all_records")


__all__ = ["IntentMatch", "match_intent", "match_opening", "normalise", "opening"]
