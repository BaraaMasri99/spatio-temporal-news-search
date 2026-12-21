"""Find and normalize time expressions (SCRUMIR-9).

First find a date or period, such as "February 22" or "last year".
Then extend it when words before it specify a range, such as "the week ended".
For overlapping matches, keep the first, then the longest.

Date rules:
- Weeks start Monday and end Sunday. "Week ended D" includes D and the six days before it.
- The first/last week of a month is its first/last seven days.
- If the year is missing, use the date closest to the reference date.
  Last/next force the past/future. Words such as "will" favor future dates.
  Without a future hint, a quarter or half-year normally refers to the past.
- A weekday refers to its most recent occurrence, or a future one after a future hint.
- Early/mid/late means days 1-10, 11-20, 21-end, with value 5, 15 or 25.
- Fiscal years use calendar years. "1986/87" covers both years.
- Count "a year earlier" and "previous year" from the reference date.
- Ignore vague or impossible dates.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Callable, Optional, Union

# Default reference date for relative dates (the last publication date in the collection).
DEFAULT_QUERY_REFERENCE = "1987-10-20"

# Create a dictionary of lowercase month names and their numbers (January = 1).
_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
# Add short month names to the dictionary (jan = 1, feb = 2). name[:3] first 3 chars
_MONTHS.update({name[:3]: i for name, i in list(_MONTHS.items())})
# Also accept "sept" as an abbreviation for September.
_MONTHS["sept"] = 9
# starting with Monday at index 0.
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
# Create a dictionary that converts number words to integers (one = 1).
_NUMBERS = {word: i for i, word in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), start=1)}
# -1 means the last part.
_ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
             "fourth": 4, "4th": 4, "last": -1, "final": -1}
# Map each season to the month in which it starts.
_SEASONS = {"spring": 3, "summer": 6, "autumn": 9, "winter": 12}  # first month

# Regex Patterns
_BLOCKS = {
    "MONTH": r"(?:(?:january|february|march|april|may|june|july|august|september|october|november"
             r"|december)\b|(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b(?:\.(?=_\d))?)",
    "WEEKDAY": "(?:" + "|".join(_WEEKDAYS) + ")",
    "YEAR": r"(?:19|20)\d\d",
    "DAY": r"(?:3[01]|[12]\d|0?[1-9])",
    "NUM": r"(?:(?<![\d.,])\d{1,2}|" + "|".join(_NUMBERS) + ")",
    "ORD": "(?:" + "|".join(_ORDINALS) + ")",
    "SEASON": "(?:" + "|".join(_SEASONS) + ")",
    "UNIT": r"(?:day|week|month|mth|quarter|qtr|half|year|decade)",
    # fiscal year period used by a government
    "FISCAL": r"(?:(?:fiscal|financial|calendar)_)?",
    # The number just read is a quantity ("March 12.5", "1950 tonnes"), not a date.
    "NOTQTY": r"(?![\d%]|[.,/-]\d|(?:_|-)?(?:pct|percent|mln|billion|bln|dlrs?|cts?|tonnes?|tons?|lots?"
              r"|bags|bales|barrels|bpd|shares|stg|yen|marks|francs|points|stores|people|workers)\b)",
}


def _rx(pattern: str) -> re.Pattern:

    for _ in range(2):  # blocks may contain "_" but not other blocks
        # Replace names such as <MONTH> with their regex from _BLOCKS.
        pattern = re.sub(r"<([A-Z]+)>", lambda m: _BLOCKS[m.group(1)], pattern)
    # Allow spaces and tabs within a line and ignore uppercase/lowercase differences.
    return re.compile(pattern.replace("_", r"[^\S\n]+"), re.I)

# frozen=True to prevent modifying the object's attributes after creation.
@dataclass(frozen=True)
class _Span:
    """store information about a time expression"""
    start: date
    end: date
    unit: str  # day, week, month, quarter, year or range
    pos: int = 0
    stop: int = 0
    value: str = ""  # only when it differs from the default for the unit
    implicit_year: bool = False

    def as_dict(self, text: str) -> dict:
        """Build the dictionary that will be stored in Elasticsearch."""
        # Use the saved value, or format it as a year, month or day.
        value = self.value or {
            "month": self.start.isoformat()[:7], # "1987-03"
            "year": self.start.isoformat()[:4], # "1987"
        }.get(self.unit, self.start.isoformat())
        # Return the time expression as a dictionary
        return {"text": text[self.pos:self.stop], "value": value,
                "start": self.start.isoformat(), "end": self.end.isoformat()}


@dataclass(frozen=True)
class _Context:
    """Keep the text, reference date and whether this is a search query."""
    text: str
    ref: date
    is_query: bool  # a query's whole text is a time, so "may" must be the month

    def future_cue(self, pos: int) -> bool:
        """Check nearby words for hints about a future date."""
        # Search up to 60 characters before the expression for words like "will".
        return bool(_FUTURE_CUE.search(self.text[max(0, pos - 60):pos]))


_FUTURE_CUE = re.compile(r"\b(?:will|would|scheduled|expect(?:s|ed)?|plans?|planned|due|(?:is|are) to|by|until)\b"
                         r"[^.\n]*\Z", re.I)
_BIAS = timedelta(days=90)  # Look 90 days ahead to help choose the year for future dates.


# A base rule returns a span, _SKIP (not a time expression) or _INVALID (a time
# expression that cannot be resolved, so its parts must not be matched either).
_SKIP, _INVALID = "skip", "invalid"
#_Result means the result can be either a Span or a string."
_Result = Union[_Span, str]


# --- calendar helpers 

def _add_months(day: date, months: int) -> date:
    """Move a date by a number of months. Use the last day if needed."""
    # Convert the year and month into total months, then add the given months.
    index = day.year * 12 + day.month - 1 + months
    # Divide the total number of months into a year and a month index.
    year, month = divmod(index, 12)
    # Return the new date, using the last day if the month is shorter.
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def _add(day: date, count: int, unit: str) -> date:
    """Move a date forward or backward by the given time unit."""
    if unit in ("day", "week"):
        return day + timedelta(days=count * (7 if unit == "week" else 1))
    # Convert longer time units to a number of months (a year has 12 months).
    return _add_months(day, count * {"month": 1, "quarter": 3, "half": 6, "year": 12, "decade": 120}[unit])


def _period(day: date, unit: str) -> _Span:
    """Find the calendar period containing the given date."""
    if unit == "day":
        return _Span(day, day, unit)
    if unit == "week":
        # Subtract the weekday number to find Monday of the current week.
        start = day - timedelta(days=day.weekday())
    elif unit == "month":
        start = day.replace(day=1)
    elif unit in ("quarter", "half"):
        size = 3 if unit == "quarter" else 6
        # Find the first month of the quarter or half-year containing this date.
        start = date(day.year, (day.month - 1) // size * size + 1, 1)
    else:
        # For a decade, round the year down to the nearest multiple of ten.
        start = date(day.year // 10 * 10 if unit == "decade" else day.year, 1, 1)
    # Find the last day by subtracting one day from the next period.
    return _Span(start, _add(start, 1, unit) - timedelta(days=1), unit)


def _months(year: int, first_month: int, count: int, unit: str = "range") -> _Span:
    # Find the start and end dates of a period covering a given number of months.
    start = date(year, first_month, 1)
    return _Span(start, _add_months(start, count) - timedelta(days=1), unit)


def _unit(word: str) -> str:
    """Convert short unit names such as qtr and mth to full words."""
    word = word.lower()
    # Use the full unit name for known abbreviations; otherwise keep the original word.
    return {"qtr": "quarter", "mth": "month"}.get(word, word)


def _number(word: Optional[str]) -> int:
    """Convert a number word or digits to a number. Use 1 if missing."""
    if not word:
        return 1
    # Look up a number word or convert digits directly to an integer.
    return _NUMBERS.get(word.lower()) or int(word)


def _pick_year(ref: date, make: Callable[[int], _Span], direction: str = "",
               bias: timedelta = timedelta(0)) -> _Span:
    # Choose the best year when the year is missing from the text.
    options = []
    # Try the previous, current and next year as possible dates.
    for year in (ref.year - 1, ref.year, ref.year + 1):
        try:
            options.append(make(year))
        except ValueError:  # 29 February
            continue
    if direction == "this":
        # Keep dates that start in the current year.
        options = [s for s in options if s.start.year == ref.year]
    elif direction == "next":
        # Keep the first period that starts after the reference date.
        options = [s for s in options if s.start > ref][:1]
    elif direction:
        # Keep the latest period that has already ended.
        options = [s for s in options if s.end < ref][-1:]
    if not options:
        raise ValueError("no valid year")
    # Compare how close the center of each date range is to the reference date.
    best = min(options, key=lambda s: abs((s.start - ref - bias).days + (s.end - ref - bias).days))
    # Mark the year as inferred so later rules know it was missing from the text.
    return replace(best, implicit_year=True)


def _relative_year(word: str, ref: date) -> int:
    # Get the previous, current, or next year.
    return ref.year + {"last": -1, "this": 0, "next": 1}[word.lower()]


# --- base rules 

# Words before e.g may that show that an ambiguous "May", "Mar" or "Dec" is a month.
_MONTH_CUE = _rx(r"(?:\b(?:in|of|since|until|till|by|from|for|during|before|after|through|early|late|mid"
                 r"|end|to|and|or|between)(?:_|-)|[a-z][/-])\Z")
# "December and January 1987", "March to June 1985": the year also covers the first month.
# when two months share the same year.
_SHARED_YEAR = _rx(r"(?:[ ]?[-/][ ]?|_(?:to|and|or|through|until)_)(<MONTH>)(?:_<DAY>)?,?_(<YEAR>)\b")


def _month_is_plausible(ctx: _Context, word: str, pos: int, last_or_next: bool) -> bool:
    """Decide whether a month name with no day or year really is a month."""
    if ctx.is_query or last_or_next:
        return True
    if word[0].islower() or word == "DEC":  # "may rise"; Digital Equipment
        return False
    if word.lower() == "may" or len(word) <= 3 or word.lower() == "sept":
        return bool(_MONTH_CUE.search(ctx.text[max(0, pos - 12):pos]))
    return True


def _month_date(ctx: _Context, m: re.Match) -> _Result:
    """Extract the month, days, year, and direction from the matched text.

    Use a written year if present. Otherwise use the reference date and nearby words.
    Skip matches that are quantities rather than dates.
    """
    # Copy the named regex groups into a dictionary (month, day, year, etc.).
    g = m.groupdict()
    word = g["month"].rstrip(".")
    month = _MONTHS[word.lower()]
    direction = (g.get("dir") or "").lower()
    # Accept either a numeric day or a spelled-out day.
    day_word, year_word = g.get("day") or g.get("wordday"), g.get("year")
    first = _number(day_word) if day_word else None
    # If there is no second day, both ends refer to the same date.
    second = int(g["day2"]) if g.get("day2") else first

    # Skip expressions that look like dates but are actually words or quantities.
    if m.re is _DAY_FIRST:
        if not (year_word or g.get("suffix") or ctx.is_query) and word.lower() == "may" and word != "May":
            return _SKIP  # "ALL 12 MAY SELL"
        if g.get("day0"):
            first = int(g["day0"])
    elif not (first or year_word or g.get("rel")):
        if not _month_is_plausible(ctx, word, m.start("month"), direction in ("last", "next")):
            return _SKIP
    if g.get("wordday") and re.search(r"\bin\s+\Z", ctx.text[max(0, m.start() - 5):m.start()], re.I):
        return _SKIP  # "in March three ships"; the plain month rule still applies

    def make(year: int) -> _Span:
        if first is None:
            return _months(year, month, 1, "month")
        start, end = date(year, month, first), date(year, month, second)
        if end < start:
            raise ValueError("reversed range")
        return _Span(start, end, "day" if start == end else "range")

    if year_word:
        return make(int(year_word))
    if g.get("rel"):
        return make(_relative_year(g["rel"], ctx.ref))
    shared = _SHARED_YEAR.match(ctx.text, m.end())
    if shared and not direction:
        year = int(shared.group(2))
        # Handle a range crossing New Year, such as December to January 1987.
        return make(year - 1 if month > _MONTHS[shared.group(1).lower().rstrip(".")] else year)
    return _pick_year(ctx.ref, make, direction, _BIAS if ctx.future_cue(m.start()) else timedelta(0))


# Match month-first dates such as "February 22", optionally followed by a year.
_MONTH_FIRST = _rx(
    r"\b(?:<WEEKDAY>,?_)?(?:(?P<dir>last|next|this)_)?(?P<month><MONTH>)"
    r"(?:_(?P<day><DAY>)(?:st|nd|rd|th)?"
    r"(?:(?:-|/|_(?:to|through|and)_)(?P<day2><DAY>)(?:st|nd|rd|th)?)?<NOTQTY>\b)?"
    r"(?:,?_(?:of_)?(?P<year><YEAR>)<NOTQTY>\b|_(?:of_)?(?P<rel>last|this|next)_year\b)?")
# Match a month followed by a number word, such as "May one".
_WORD_DAY = _rx(r"\b(?P<month><MONTH>)_(?P<wordday>" + "|".join(list(_NUMBERS)[:10]) + r")\b<NOTQTY>"
                r"(?:,?_(?P<year><YEAR>)\b)?")  # wire style: "record May one"
# Match day-first dates and ranges such as "12-15 March".
_DAY_FIRST = _rx(
    r"(?<![\w.,/-])(?:<WEEKDAY>,?_)?(?:(?P<day0><DAY>)(?:-|_to_))?(?P<day><DAY>)(?P<suffix>st|nd|rd|th)?"
    r"_(?:of_)?(?P<month><MONTH>)(?:,?_(?P<year><YEAR>)<NOTQTY>\b|(?!_\d))")

# m is a regex match object that stores information about the matched text.
def _day_first(ctx: _Context, m: re.Match) -> _Result:
    """Handle dates such as 12 March and ranges such as 12-15 March. If the year is missing, we use _pick_year()."""
    # Handle date ranges like 12-15 March, and use _month_date for single dates like 12 March.
    if m["day0"]:
        # Reuse _month_date: day0 is the start and day is the end.
        month, year = _MONTHS[m["month"].lower().rstrip(".")], m["year"]
        make = lambda y: _Span(date(y, month, int(m["day0"])), date(y, month, int(m["day"])), "range")
        return make(int(year)) if year else _pick_year(ctx.ref, make)
    return _month_date(ctx, m)


def _iso(ctx: _Context, m: re.Match) -> _Result:
    """Handle ISO dates, allowing YYYY-MM only in queries."""
    year, month, day = int(m[1]), int(m[2]), m[3]
    if day:
        return _period(date(year, month, int(day)), "day")
    return _months(year, month, 1, "month") if ctx.is_query else _SKIP

# Check for words before a number that suggest it is a year.
_YEAR_CUE = _rx(r"(?:\b(?:in|since|of|year|until|due|by|end|early|late|mid|before|after|during|base|through)"
                r"|=)(?:_|-)\Z")


def _year(ctx: _Context, m: re.Match) -> _Result:
    """Read a year, decade or range of years. Ignore numbers that are not dates."""
    year = int(m["year"])
    if m["decade"]:
        return _period(date(year, 1, 1), "decade") if year % 10 == 0 else _SKIP
    if m["year2"]:
        last = int(m["year2"])
        if last < 100:
            # Expand a two-digit end year (1986/87 becomes 1986 to 1987).
            last += year // 100 * 100 + (100 if last < year % 100 else 0)
        if not 0 < last - year <= (2 if m["sep"] == "/" else 20):
            return _SKIP
        return _months(year, 1, 12 * (last - year + 1))
    # Get up to 12 characters before the date to check its context.
    before = ctx.text[max(0, m.start() - 12):m.start()]
    if not (ctx.is_query or m["fiscal"] or _YEAR_CUE.search(before)):
        # # Ignore numbers that are not real years.
        number_next = re.match(r"[^\S\n]+\d", ctx.text[m.end():m.end() + 4])
        if not 1970 <= year <= 1999 or re.search(r"\d\s+\Z", before) or number_next:
            return _SKIP
    return _months(year, 1, 12, "year")


def _relative_day(ctx: _Context, m: re.Match) -> _Result:
    """Use the reference date to find today, yesterday or tomorrow."""
    # Yesterday is one day back, tomorrow is one day ahead, and today is zero.
    shift = {"yesterday": -1, "tomorrow": 1}.get(m[1].lower(), 0)
    return _period(ctx.ref + timedelta(days=shift), "day")


def _weekday(ctx: _Context, m: re.Match) -> _Result:
    """Find the date of a weekday or weekend using the reference date."""
    direction, name = (m["dir"] or "").lower(), m["name"].lower()
    # Saturday has index 5, so use it as the start of the weekend.
    target = 5 if name == "weekend" else _WEEKDAYS.index(name)
    if m["week"]:
        monday = _period(ctx.ref, "week").start + timedelta(weeks={"last": -1, "this": 0, "next": 1}[m["week"].lower()])
        day = monday + timedelta(days=target)
        return _Span(day, day + timedelta(days=1), "range") if name == "weekend" else _period(day, "day")
    if not direction and ctx.future_cue(m.start()):
        direction = "this"
    if direction in ("this", "next", "coming"):
        # Find how many days to move forward to the requested weekday.
        ahead = (target - ctx.ref.weekday()) % 7
        day = ctx.ref + timedelta(days=ahead or (0 if direction == "this" else 7))
    else:
        # Find how many days to move backward to the requested weekday.
        back = (ctx.ref.weekday() - target) % 7
        day = ctx.ref - timedelta(days=back or (7 if direction else 0))
    if name == "weekend":
        return _Span(day, day + timedelta(days=1), "range")
    return _period(day, "day")


def _relative_unit(ctx: _Context, m: re.Match) -> _Result:
    """'Find the date range for the last, current, or next time period."""
    unit = _unit(m["unit"])
    # Move one period ahead for next/coming or back for previous/last.
    shift = {"this": 0, "current": 0, "next": 1, "coming": 1}.get(m["dir"].lower(), -1)
    return _period(_add(_period(ctx.ref, unit).start, shift, unit), unit)

# m["dir"] Get the time direction, like last, this, or next.
def _rolling(ctx: _Context, m: re.Match) -> _Result:
    """'data range for the past two weeks', 'next five years': counted from the reference date."""
    unit, count = _unit(m["unit"]), _number(m["num"])
    if m["dir"].lower() in ("next", "coming"):  
        return _Span(ctx.ref, _add(ctx.ref, count, unit), "range")
    return _Span(_add(ctx.ref, -count, unit), ctx.ref, "range")


def _ago(ctx: _Context, m: re.Match) -> _Result:
    """'two weeks ago', 'a year earlier', 'year-ago': the calendar unit back then."""
    unit = _unit(m["unit"])
    return _period(_add(ctx.ref, -_number(m["num"]), unit), unit)


def _part_of_year(ctx: _Context, m: re.Match) -> _Result:
    """'first quarter', '1986 fourth qtr', 'last year's second half'."""
    # A quarter contains three months and a half-year contains six months.
    number, size = _ORDINALS[m["ord"].lower()], 3 if _unit(m["unit"]) == "quarter" else 6
    if number * size > 12:
        # Skip periods that go beyond one year.
        return _SKIP
    unit = "quarter" if size == 3 else "range"
    # Create a function that builds the requested part of any given year.
    make = lambda year: _months(year, (number - 1) * size + 1, size, unit)
    if m["year"]:
        return make(int(m["year"]))
    if m["rel"]:
        return make(_relative_year(m["rel"], ctx.ref))
    return _pick_year(ctx.ref, make, bias=_BIAS if ctx.future_cue(m.start()) else -_BIAS)


def _first_months(ctx: _Context, m: re.Match) -> _Result:
    """Find the first N months of the current or previous year."""
    count = _number(m["num"])
    if count > 12:
        return _SKIP
    span = _months(ctx.ref.year, 1, count)
    # Use this year's period if it ends within 31 days of the reference or earlier.
    return span if span.end <= ctx.ref + timedelta(days=31) else _months(ctx.ref.year - 1, 1, count)


def _month_quarter(ctx: _Context, m: re.Match) -> _Result:
    """'the March quarter': the three months ending in March.
    find the three-month period ending in a given month.
    """
    month = _MONTHS[m["month"].lower().rstrip(".")] # march -> 3
    # Get the last day of the given month.
    def make(year: int) -> _Span:
        end = _months(year, month, 1).end
        # Go back two months from the first day of the ending month.
        return _Span(_add_months(end.replace(day=1), -2), end, "quarter")
    return make(int(m["year"])) if m["year"] else _pick_year(ctx.ref, make)


def _season(ctx: _Context, m: re.Match) -> _Result:
    """Find the three months of the named season."""
    make = lambda year: _months(year, _SEASONS[m["season"].lower()], 3)
    return make(int(m["year"])) if m["year"] else _pick_year(ctx.ref, make, m["dir"].lower())


def _edge_of_the_unit(ctx: _Context, m: re.Match) -> _Result:
    """'end of the year', 'later in the month'."""
    return _narrow(m["edge"], _period(ctx.ref, _unit(m["unit"])), ctx.ref)


def _year_end(ctx: _Context, m: re.Match) -> _Result:
    """Find December 31 of the written or closest year."""
    make = lambda year: _period(date(year, 12, 31), "day")
    year = m["before"] or m["after"]
    return make(int(year)) if year else _pick_year(ctx.ref, make)


# "Early in 1988" narrows the period, but "beginning in 1988" does not.
_EDGE = (r"(?:early|earlier|late|later|mid)(?=-|_(?!of_))|(?:mid|end)(?=-|_(?!in_))"
         r"|(?:middle|beginning|start)(?=_of_)")
# Each pair contains a regex to find an expression and a function to resolve it.
_RULES: list[tuple[re.Pattern, Callable[[_Context, re.Match], _Result]]] = [
    (_MONTH_FIRST, _month_date),
    (_WORD_DAY, _month_date),
    (_DAY_FIRST, _day_first),
    (_rx(r"(?<![\w.,/-])(<YEAR>)-(0[1-9]|1[0-2])(?:-(<DAY>))?(?![\w/-])"), _iso),
    (_rx(r"(?<![\d.,/$])(?<!\d-)\b(?P<fiscal>(?:fiscal|financial|calendar)_(?:year_)?)?(?P<year><YEAR>)"
         r"(?:(?P<decade>s)\b|(?P<sep>[/-])(?P<year2><YEAR>|\d\d)\b|\b)<NOTQTY>"), _year),
    (_rx(r"(?<!USA )\b(today|tonight|yesterday|tomorrow)\b"), _relative_day),
    (_rx(r"\b(?:(?P<dir>last|this|next|coming)_)?(?P<name><WEEKDAY>|weekend)\b"
         r"(?:_(?:of_)?(?P<week>last|this|next)_week\b)?"), _weekday),
    (_rx(r"\b(?P<dir>last|previous|prior|preceding|this|current|next|coming)_<FISCAL>"
         r"(?P<unit>week|month|quarter|qtr|year|decade)\b"), _relative_unit),
    (_rx(r"\b(?P<dir>last|past|previous|preceding|next|coming)_(?P<num><NUM>)_(?P<unit><UNIT>)s?\b"), _rolling),
    (_rx(r"\b(?P<dir>past)_(?P<num>)(?P<unit>week|month|quarter|year|decade)\b"), _rolling),
    (_rx(r"\b(?P<num><NUM>)_(?P<unit>day|week|month|year|decade)s?_ago\b"), _ago),
    (_rx(r"\b(?:an?_)?(?P<num>)(?P<unit>week|month|year|decade)(?:_|-)(?:ago|earlier|before(?=[.,]))\b"), _ago),
    (_rx(r"\b(?:(?:(?P<rel>last|this|next)_year|(?P<year><YEAR>))(?:'s)?_)?"
         r"(?P<ord>first|second|third|fourth|1st|2nd|3rd|4th)(?:_|-)(?P<unit>quarter|qtr|half)\b"), _part_of_year),
    (_rx(r"\bfirst_(?P<num><NUM>)_(?:month|mth)s\b"), _first_months),
    (_rx(r"\b(?P<month><MONTH>)_(?:quarter|qtr)\b(?:_(?:of_)?(?P<year><YEAR>)\b)?"), _month_quarter),
    (_rx(r"\b(?P<dir>last|this|next)_(?P<season><SEASON>)\b(?P<year>)"), _season),
    (_rx(r"\b(?P<season><SEASON>)_(?:of_)?(?P<year><YEAR>)\b"), _season),
    (_rx(rf"\b(?P<edge>{_EDGE})_(?:of|in)_the_<FISCAL>(?P<unit>week|month|quarter|year|decade)\b"), _edge_of_the_unit),
    (_rx(r"\b(?:(?P<before><YEAR>)_)?year-end\b(?:_(?P<after><YEAR>)\b)?"), _year_end),
]


# --- prefix rules

# Find words before a date that change it into a longer period, such as "week ended".
_ENDED_PREFIX = _rx(r"\b(?:the_)?(?:<ORD>_)?<FISCAL>(?:(?P<num><NUM>)_)?(?P<unit><UNIT>)(?P<plural>s)?"
                    r"_(?P<verb>ended|ending|ends|to)_(?:on_)?\Z")
_PART_PREFIX = _rx(r"\b(?:the_)?(?P<ord><ORD>)(?:_|-)(?:(?P<num><NUM>)_)?(?P<unit><UNIT>)s?_"
                   r"(?P<of>(?:of|in)_)?(?:the_)?\Z")
_EDGE_PREFIX = _rx(rf"\b(?P<edge>{_EDGE})(?:-|_(?:(?:of|in)_)?(?:the_)?)\Z")


def _narrow(edge: str, span: _Span, ref: date) -> _Span:
    """Find the early, middle, late or end part of a period."""
    edge = {"beginning": "early", "start": "early", "middle": "mid"}.get(edge.lower(), edge.lower())
    if edge == "end":
        return _Span(span.end, span.end, "day")
    if edge in ("earlier", "later") and span.start <= ref <= span.end:
        return _Span(span.start, ref, "range") if edge == "earlier" else _Span(ref, span.end, "range")
    # Divide the period into three parts: early, middle and late.
    third = {"early": 0, "earlier": 0, "mid": 1, "late": 2, "later": 2}[edge]
    if span.unit == "year":
        return _months(span.start.year, third * 4 + 1, 4)
    if span.unit == "decade":
        first, count = ((0, 3), (3, 4), (7, 3))[third]
        return _months(span.start.year + first, 1, count * 12)
    # A month uses ten-day parts; other periods use one third of their length.
    size = 10 if span.unit == "month" else ((span.end - span.start).days + 1) // 3
    start = span.start + timedelta(days=third * size)
    end = span.end if third == 2 else start + timedelta(days=size - 1)
    # The handout normalises "early January" to 5 January.
    value = span.start.replace(day=third * 10 + 5).isoformat() if span.unit == "month" else ""
    return _Span(start, end, "range", value=value)


def _ended(m: re.Match, span: _Span, ref: date) -> Optional[_Span]:
    """'week ended', 'nine months to', 'fiscal year ending' + a date or month."""
    unit = _unit(m["unit"])
    if span.unit not in ("day", "month") or (m["plural"] and not m["num"]):
        return None
    if span.unit == "month" and unit in ("day", "week"):
        return None
    end = span.end
    # Get the matched verb (regex discover) in lowercase.
    if m["verb"].lower() == "ending" and unit == "year" and span.implicit_year and (ref - end).days > 31:
        end = _add_months(end + timedelta(days=1), 12) - timedelta(days=1)  # still ahead
    # Count backward from the day after the end to include the end date itself.
    return _Span(_add(end + timedelta(days=1), -_number(m["num"]), unit), end, "range")


def _part(m: re.Match, span: _Span) -> Optional[_Span]:
    """'first quarter of', 'last week of', 'first nine months of' + a period."""
    unit, number, count = _unit(m["unit"]), _ORDINALS[m["ord"].lower()], _number(m["num"])
    if span.unit not in ("month", "quarter", "year") or unit in ("year", "decade"):
        return None
    if not m["of"] and unit not in ("quarter", "half"):
        return None
    if unit == "half" and span.unit == "month":
        unit, count = "day", 15
    after = span.end + timedelta(days=1)
    if number == -1:
        # Count backward from the end for phrases such as "last week of March".
        start, end = _add(after, -count, unit), span.end
    else:
        # Count forward from the start for phrases such as "second week of March".
        start = _add(span.start, (number - 1) * count, unit)
        end = _add(start, count, unit) - timedelta(days=1)
        if number == 2 and _unit(m["unit"]) == "half":
            end = span.end
    if start < span.start or end > span.end:
        return None
    return _Span(start, end, unit if unit in ("week", "month", "quarter") and count == 1 else "range")


def _extend(ctx: _Context, span: _Span) -> _Span:
    """Extend a matched date using the words before it. the week ended February 22"""
    while True:
        # Look at up to 60 characters before the matched date for prefixes.
        offset = max(0, span.pos - 60)
        before = ctx.text[offset:span.pos]
        for pattern, apply in (
            (_ENDED_PREFIX, lambda m: _ended(m, span, ctx.ref)),
            (_PART_PREFIX, lambda m: _part(m, span)),
            (_EDGE_PREFIX, lambda m: None if span.unit == "day" else _narrow(m["edge"], span, ctx.ref)),
        ):
            match = pattern.search(before)
            wider = apply(match) if match else None
            if wider:
                # Store the wider date range and update its starting text position.
                span = replace(wider, pos=offset + match.start(), stop=span.stop)
                break
        else:
            return span


# --- public functions 

def _scan(text: str, reference_date: str, is_query: bool) -> tuple[list[_Span], bool]:
    """Find the time expressions in text order and flag impossible dates."""
    # Keep the date part of the reference and share it with every rule.
    ctx = _Context(text, date.fromisoformat(reference_date[:10]), is_query)
    found: list[tuple[int, int, Optional[_Span]]] = []
    # Resolve base expressions, then apply prefixes such as "the week ended".
    for pattern, rule in _RULES:
        for match in pattern.finditer(text):
            try:
                result = rule(ctx, match)
                if isinstance(result, _Span):
                    result = _extend(ctx, replace(result, pos=match.start(), stop=match.end()))
            except (ValueError, OverflowError):  # no such calendar date
                result = _INVALID
            if isinstance(result, _Span):
                found.append((result.pos, result.stop, result))
            elif result == _INVALID:
                found.append((match.start(), match.end(), None))
    # Earliest start wins; for equal starts prefer the longest span and then a valid match.
    # Invalid spans still reserve their text, preventing an impossible date from matching in parts.
    found.sort(key=lambda item: (item[0], -item[1], item[2] is None))
    spans, covered, invalid = [], 0, False
    for pos, stop, span in found:
        # Skip matches that overlap text already covered by another match.
        if pos < covered:
            continue
        covered = stop
        if span:
            spans.append(span)
        else:
            invalid = True
    return spans, invalid


def extract_temporal(text: str, reference_date: str) -> list[dict]:
    """Return a list of dictionaries with text, value, start and end.

    The reference date is the article's publication date.
    Keep a year as YYYY, a month as YYYY-MM and a day as YYYY-MM-DD.
    For other ranges, value is the start date. Both bounds are included.
    """
    # Convert each resolved expression into a dictionary for indexing.
    return [span.as_dict(text) for span in _scan(text, reference_date, False)[0]]


def extract_article_temporal(article: dict) -> list[dict]:
    """Find times in the title and body using the article's publication date."""
    return extract_temporal(f"{article['title']}\n{article['content']}", article["date"])


def normalize_query_time(text: str, reference_date: Optional[str] = None) -> Optional[dict]:
    """Return the query's start and end dates using the same rules as articles.

    If several dates are found, cover the whole range.
    Return None for an impossible or unknown date.
    """
    # In a query field, "1987 February" denotes one month, not two separate expressions.
    year_first = _rx(r"(?P<year><YEAR>)_(?P<month><MONTH>)").fullmatch(text.strip())
    if year_first:
        text = f"{year_first['month']} {year_first['year']}"
    spans, invalid = _scan(text, reference_date or DEFAULT_QUERY_REFERENCE, True)
    if invalid or not spans:
        return None
    # Combine all matched dates using the earliest start and latest end.
    return {"start": min(s.start for s in spans).isoformat(),
            "end": max(s.end for s in spans).isoformat()}
