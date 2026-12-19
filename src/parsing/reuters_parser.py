"""Parse the Reuters-21578 SGML collection into one dict per article (SCRUMIR-8).

The SGML is malformed in places, so this parser uses tolerant regular
expressions on each <REUTERS> ... </REUTERS> block instead of a strict
SGML/XML parser. Tags are located on the raw text first; only then are
HTML entities (such as &lt; and &#3;) decoded inside each field, so a
decoded "<" inside a body can never be mistaken for a tag.

Usage from the repository root:

    python -m src.parsing.reuters_parser

writes data/processed/articles.jsonl and data/processed/parse_report.json
and prints the article count and the missing-field counts.
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path
from typing import Iterator, Optional

RAW_DIR = Path("data/raw/reuters-21578")
OUTPUT_DIR = Path("data/processed")

MONTHS = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}

# Stop at a closing tag, the next Reuters block, or EOF so a missing close tag cannot swallow the collection.
_ARTICLE_RE = re.compile(r"<REUTERS\b([^>]*)>(.*?)(?=</REUTERS>|<REUTERS\b|\Z)", re.S)
_NEWID_RE = re.compile(r'NEWID\s*=\s*"(\d+)"')
_TEXT_RE = re.compile(r"<TEXT\b([^>]*)>(.*?)(?:</TEXT>|\Z)", re.S)
_TEXT_TYPE_RE = re.compile(r'TYPE\s*=\s*"(\w+)"')
_D_RE = re.compile(r"<D>(.*?)</D>", re.S)
_DATE_RE = re.compile(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})\s+(\d+):(\d{2}):(\d{2})")
# Control characters from the wire service (&#2;, &#3;, &#127; ...); keep \t and \n.
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
# Bodies end with a "Reuter" sign-off line; it is not article content.
_SIGNOFF_RE = re.compile(r"\s*\bREUTER\b\s*$", re.I)
_BRIEF_PLACEHOLDER = "blah blah blah."


def _tag(block: str, name: str) -> Optional[str]:
    """Return the raw inner text of the first <name>...</name>, or None.

    A missing closing tag is tolerated: the field then ends at the next
    tag (other than the <D> list items) or at the end of the block.
    """
    match = re.search(rf"<{name}>(.*?)(?:</{name}>|(?=</?(?!D>)[A-Z]+\b)|\Z)", block, re.S)
    return match.group(1) if match else None


def _decode(raw: str) -> str:
    """Decode HTML entities and drop wire-service control characters."""
    return _CONTROL_RE.sub("", html.unescape(raw))


def _one_line(raw: Optional[str]) -> str:
    """Decode and collapse all whitespace to single spaces (titles, datelines)."""
    if raw is None:
        return ""
    return " ".join(_decode(raw).split())


def _paragraphs(text: str) -> str:
    """Join wrapped lines into paragraphs.

    Reuters bodies are hard-wrapped; a new paragraph starts on a line
    indented with spaces. Paragraphs are separated by a single "\\n".
    """
    paragraphs: list[str] = []
    for line in text.split("\n"):
        if line.startswith(" ") and line.strip():
            paragraphs.append(line.strip())
        elif line.strip():
            if paragraphs:
                paragraphs[-1] = f"{paragraphs[-1]} {line.strip()}"
            else:
                paragraphs.append(line.strip())
    return "\n".join(" ".join(p.split()) for p in paragraphs)


def _lines(text: str) -> str:
    """Keep line structure (for UNPROC tables); strip lines and drop blanks."""
    return "\n".join(" ".join(line.split()) for line in text.split("\n") if line.strip())


def parse_date(raw: Optional[str]) -> tuple[str, Optional[str]]:
    """Convert '26-FEB-1987 15:01:01.79' to '1987-02-26T15:01:01'.

    Trailing junk after the time is ignored. No timezone is added because
    the source gives none. Returns (date, problem); problem is None when
    the date parsed cleanly, otherwise a short note for the report. An
    impossible time keeps the source day and uses 00:00:00. An unparseable
    date returns ("", note).
    """
    if raw is None:
        return "", "missing"
    match = _DATE_RE.search(_decode(raw))
    if not match:
        return "", f"unparseable: {raw.strip()!r}"
    day, mon, year, hour, minute, second = match.groups()
    month = MONTHS.get(mon.upper())
    if month is None:
        return "", f"unknown month: {raw.strip()!r}"
    date = f"{int(year):04d}-{month:02d}-{int(day):02d}"
    if int(hour) > 23 or int(minute) > 59 or int(second) > 59:
        return f"{date}T00:00:00", f"invalid time, set to 00:00:00: {raw.strip()!r}"
    return f"{date}T{int(hour):02d}:{minute}:{second}", None


def _name_case(name: str) -> str:
    """Title-case names written mostly in capitals ("TED d'AFFLISIO").

    Normally cased names such as "MacKenzie" are left untouched.
    """
    upper = sum(ch.isupper() for ch in name)
    lower = sum(ch.islower() for ch in name)
    return name.title() if upper > lower else name


def parse_authors(raw: Optional[str]) -> list[dict]:
    """Parse '    By Jane Arraf, Reuters' into author dicts.

    Handles 'BY', 'by', two authors joined by 'and', and a missing or
    trailing ', Reuters.' affiliation. The last word is the last name and
    the rest is the first name. Email is always None: the source has none.
    """
    if raw is None:
        return []
    text = _one_line(raw)
    text = re.sub(r"^by\s+", "", text, flags=re.I)
    # Affiliation, also with a missing comma or a typo ("Reuters", "Reuter", "Reutersd").
    text = re.sub(r"[,\s]+reuters?\w?\.?\s*$", "", text, flags=re.I)
    authors = []
    for name in re.split(r"\s+and\s+", text, flags=re.I):
        parts = _name_case(name.strip(" ,.")).split()
        if not parts:
            continue
        authors.append({
            "first_name": " ".join(parts[:-1]),
            "last_name": parts[-1],
            "email": None,
        })
    return authors


def _parse_text(raw_text: str, text_type: str) -> tuple[str, str, str]:
    """Return (title, dateline, content) from the inner part of <TEXT>."""
    title = _one_line(_tag(raw_text, "TITLE"))
    dateline = _one_line(_tag(raw_text, "DATELINE")).rstrip(" -")

    body = _tag(raw_text, "BODY")
    if body is not None:
        content = _paragraphs(_SIGNOFF_RE.sub("", _decode(body)))
    elif text_type == "UNPROC":
        # UNPROC articles have no TITLE/BODY tags; the whole text is the content.
        content = _lines(_SIGNOFF_RE.sub("", _decode(raw_text)))
    else:
        # BRIEF articles hold only a headline and the placeholder "Blah blah blah."
        rest = re.sub(r"<TITLE>.*?(?:</TITLE>|\Z)|<DATELINE>.*?(?:</DATELINE>|\Z)", "", raw_text, flags=re.S)
        rest = " ".join(_SIGNOFF_RE.sub("", _decode(rest)).replace("*", " ").split())
        content = "" if rest.lower() == _BRIEF_PLACEHOLDER else rest
    return title, dateline, content


def parse_article(block_attrs: str, block: str) -> tuple[dict, dict]:
    """Parse one <REUTERS> block. Returns (article, notes) for the report."""
    newid = _NEWID_RE.search(block_attrs)
    text_match = _TEXT_RE.search(block)
    text_type = "NORM"
    raw_text = ""
    if text_match:
        type_match = _TEXT_TYPE_RE.search(text_match.group(1))
        text_type = type_match.group(1).upper() if type_match else "NORM"
        raw_text = text_match.group(2)

    title, dateline, content = _parse_text(raw_text, text_type)
    date, date_problem = parse_date(_tag(block, "DATE"))

    article = {
        "id": newid.group(1) if newid else "",
        "title": title,
        "content": content,
        "date": date,
        "dateline": dateline,
        "places": [_one_line(d) for d in _D_RE.findall(_tag(block, "PLACES") or "")],
        "topics": [_one_line(d) for d in _D_RE.findall(_tag(block, "TOPICS") or "")],
        "authors": parse_authors(_tag(raw_text, "AUTHOR")),
    }
    return article, {"text_type": text_type, "date_problem": date_problem}


def new_stats() -> dict:
    """Return an empty statistics dict for parse_reuters to fill."""
    return {
        "files": 0,
        "articles": 0,
        "text_types": {"NORM": 0, "BRIEF": 0, "UNPROC": 0},
        "missing_title": 0,
        "missing_content": 0,
        "missing_dateline": 0,
        "missing_date": 0,
        "missing_places": 0,
        "missing_topics": 0,
        "with_authors": 0,
        "missing_id": 0,
        "date_problems": [],
    }


def parse_reuters(directory: Path, stats: Optional[dict] = None) -> Iterator[dict]:
    """Yield one article dict per <REUTERS> element in reut2-*.sgm files.

    Files are read as latin-1 in name order. Pass a dict from new_stats()
    as `stats` to collect the counts for the report; they are complete
    once the iterator is exhausted.
    """
    if stats is None:
        stats = new_stats()
    for path in sorted(Path(directory).glob("reut2-*.sgm")):
        stats["files"] += 1
        # Read one SGML file at a time with the source encoding. Decode entities later inside fields.
        raw = path.read_text(encoding="latin-1")
        for match in _ARTICLE_RE.finditer(raw):
            article, notes = parse_article(match.group(1), match.group(2))
            stats["articles"] += 1
            stats["text_types"][notes["text_type"]] = stats["text_types"].get(notes["text_type"], 0) + 1
            stats["missing_title"] += not article["title"]
            stats["missing_content"] += not article["content"]
            stats["missing_dateline"] += not article["dateline"]
            stats["missing_date"] += not article["date"]
            stats["missing_places"] += not article["places"]
            stats["missing_topics"] += not article["topics"]
            stats["with_authors"] += bool(article["authors"])
            stats["missing_id"] += not article["id"]
            if notes["date_problem"]:
                stats["date_problems"].append({"id": article["id"], "problem": notes["date_problem"]})
            yield article


def main(raw_dir: Path = RAW_DIR, output_dir: Path = OUTPUT_DIR) -> dict:
    """Parse the collection, write JSONL plus a report, and print the counts."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stats = new_stats()
    with open(output_dir / "articles.jsonl", "w", encoding="utf-8") as out:
        for article in parse_reuters(raw_dir, stats):
            out.write(json.dumps(article, ensure_ascii=False) + "\n")
    with open(output_dir / "parse_report.json", "w", encoding="utf-8") as out:
        json.dump(stats, out, indent=2)
    print(json.dumps({k: v for k, v in stats.items() if k != "date_problems"}, indent=2))
    for problem in stats["date_problems"]:
        print(f"date note, article {problem['id']}: {problem['problem']}")
    return stats


if __name__ == "__main__":
    main(*(Path(arg) for arg in sys.argv[1:3]))
