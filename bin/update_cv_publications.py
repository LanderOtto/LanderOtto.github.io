#!/usr/bin/env python3
"""Regenerate the `Publications:` section of _data/cv.yml from the bibliography.

The .bib already drives the site's /publications/ page; the CV's hand-maintained
publications list drifted and used rendercv-invalid keys (publisher/releaseDate)
that rendercv silently drops. This script rewrites only that one section; the
rest of cv.yml is preserved byte for byte.
"""

import argparse
import codecs
import re
import sys
from pathlib import Path

import latexcodec  # noqa: F401  (registers the "ulatex" codec; it is a pybtex dependency)
import pybtex.database
from pybtex.exceptions import PybtexError

OWNER = "Alberto Mulone"
OWNER_LAST = "Mulone"

REPO_ROOT = Path(__file__).resolve().parent.parent
BIB_PATH = REPO_ROOT / "_bibliography" / "papers.bib"
CV_PATH = REPO_ROOT / "_data" / "cv.yml"

FRONT_MATTER_RE = re.compile(r"\A---\n.*?\n?---\n", re.DOTALL)
# Section headings are 4-space indented lines, e.g. "    Skills:".
SECTION_RE = re.compile(r"^    [A-Z][A-Za-z ]+:$", re.MULTILINE)
PUBLICATIONS_LINE = "    Publications:"
MONTHS = {
    name: number
    for number, name in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
    )
}


def strip_front_matter(text: str) -> str:
    """Drop a leading ``---\\n...\\n---\\n`` front-matter block, if any."""
    return FRONT_MATTER_RE.sub("", text, count=1)


def load_bib(path: Path) -> pybtex.database.BibliographyData:
    with open(path, encoding="utf-8") as f:
        return pybtex.database.parse_string(strip_front_matter(f.read()), "bibtex")


def tex_to_plain(value: str) -> str:
    r"""pybtex value -> plain Unicode text, trimmed.

    pybtex < 0.26 stores bib fields as RichText (converted via to_unicode());
    0.26+ stores plain str with LaTeX escapes still in it. Decode the escapes,
    drop field-level {...} groups, and fold the one accent class (\'{\i} left
    as \'ı) that the ulatex codec does not combine.
    """
    if value is None:
        return ""
    if not isinstance(value, str):
        value = value.to_unicode()
    text = codecs.decode(value, "ulatex")
    text = text.replace("{", "").replace("}", "")
    text = re.sub(r"\\'([\u0131i])", "í", text)
    return text.strip()


def normalize_persons(entry: pybtex.database.Entry) -> list[str]:
    """Author names as "First Middle von Last" strings; [] when absent."""
    names = []
    for person in entry.persons.get("author", []):
        parts = person.first_names + person.middle_names + person.prelast_names + person.last_names
        names.append(tex_to_plain(" ".join(parts)))
    return names


def include_entry(names: list[str]) -> bool:
    """Keep entries with the owner among the authors (by last name)."""
    return any(name.split()[-1].lower() == OWNER_LAST.lower() for name in names)


def month_number(month: str | None) -> int | None:
    """Case-insensitive 3-letter month name -> 1..12, else None."""
    if not month:
        return None
    return MONTHS.get(str(month).strip("{}").strip().lower()[:3])


def rendercv_entry(entry: pybtex.database.Entry) -> dict:
    """Map a bib entry to a rendercv 2.3 PublicationEntry dict."""
    fields = entry.fields
    authors = [
        f"**{name}**" if name == OWNER else name for name in normalize_persons(entry)
    ]
    result = {"title": tex_to_plain(fields.get("title")), "authors": authors}
    journal = tex_to_plain(fields.get("journal") or fields.get("booktitle"))
    if journal:
        result["journal"] = journal
    year = tex_to_plain(fields.get("year") or "")
    if year:
        month = month_number(fields.get("month"))
        result["date"] = f"{year}-{month:02d}" if month else year
    doi = tex_to_plain(fields.get("doi") or "")
    if doi.startswith("10."):
        result["doi"] = doi  # rendercv ignores url when doi is set
    else:
        url = tex_to_plain(fields.get("html") or "")
        if url:
            result["url"] = url
    return result


def sort_key(entry: pybtex.database.Entry, index: int) -> tuple[int, int, int]:
    """(year, month, -bib order); reverse sort descends year/month but keeps
    bib order on exact (year, month) ties."""
    year = int(tex_to_plain(entry.fields.get("year") or "0"))
    return (year, month_number(entry.fields.get("month")) or 0, -index)


def format_block(rendercv_entries: list[dict]) -> str:
    """YAML body for the section (trailing newline, 6/8/10-space indents)."""

    def esc(value: str) -> str:
        return value.replace("\\", "\\\\").replace('"', '\\"')

    def author_scalar(name: str) -> str:
        # YAML plain scalars cannot start with these characters; the bolded
        # owner name starts with "*" and must therefore be quoted.
        if name[:1] in "*&!|>'\"%@`":
            return f'"{esc(name)}"'
        return name

    lines = []
    for entry in rendercv_entries:
        lines.append(f'      - title: "{esc(entry["title"])}"')
        lines.append("        authors:")
        lines.extend(f"          - {author_scalar(name)}" for name in entry["authors"])
        for key in ("journal", "date", "doi", "url"):
            if key in entry:
                lines.append(f'        {key}: "{esc(entry[key])}"')
    return "\n".join(lines) + "\n"


def splice_section(cv_text: str, block: str) -> str:
    """Return cv_text with the Publications block spliced in.

    Replaces an existing ``Publications:`` section body; otherwise inserts a
    new section before ``Skills:``, before the first section key sorting after
    ``Publications:``, or after the last section. Bytes outside the spliced
    region are never touched; the committed cv.yml intentionally carries no
    Publications section (author names are not tracked), so inserts are the
    deploy-time norm.
    """
    spans = [m.span() for m in SECTION_RE.finditer(cv_text)]
    keys = [cv_text[start:end].strip()[:-1] for start, end in spans]
    pubs = [i for i, key in enumerate(keys) if key == "Publications"]
    section = PUBLICATIONS_LINE + "\n" + block
    if len(pubs) > 1:
        raise ValueError("_data/cv.yml must not contain more than one '    Publications:' section")
    if pubs:
        start = spans[pubs[0]][0]
        end = spans[pubs[0] + 1][0] if pubs[0] + 1 < len(spans) else len(cv_text)
        return cv_text[:start] + section + cv_text[end:]
    if not spans:
        raise ValueError(
            "_data/cv.yml has no 4-space-indented section to anchor the new Publications section"
        )
    if "Skills" in keys:
        start = spans[keys.index("Skills")][0]
        return cv_text[:start] + section + cv_text[start:]
    for start, key in zip((span[0] for span in spans), keys):
        if key > "Publications":
            return cv_text[:start] + section + cv_text[start:]
    if cv_text.endswith("\n"):
        return cv_text + "\n" + section
    return cv_text + "\n\n" + section


def write_if_changed(path: Path, text: str) -> bool:
    """Write only when the content differs; return whether it changed."""
    if path.read_text(encoding="utf-8") == text:
        return False
    path.write_text(text, encoding="utf-8")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Regenerate the Publications section of _data/cv.yml from "
            "_bibliography/papers.bib"
        )
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit 1 if the section would change instead of writing it",
    )
    parser.add_argument(
        "--cv",
        default=CV_PATH,
        type=Path,
        help="path to the CV yaml file (default: _data/cv.yml)",
    )
    parser.add_argument(
        "--bib",
        default=BIB_PATH,
        type=Path,
        help="path to the bibliography file (default: _bibliography/papers.bib)",
    )
    args = parser.parse_args(argv)

    try:
        bibliography = load_bib(args.bib)
        cv_text = args.cv.read_text(encoding="utf-8")

        selected = [
            (sort_key(entry, index), entry)
            for index, entry in enumerate(bibliography.entries.values())
            if include_entry(normalize_persons(entry))
        ]
        selected.sort(key=lambda pair: pair[0], reverse=True)
        block = format_block([rendercv_entry(entry) for _, entry in selected])
        new_cv = splice_section(cv_text, block)
    except (PybtexError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if new_cv == cv_text:
        return 0
    if args.check:
        print(f"{args.cv} is out of date: run bin/update_cv_publications.py")
        return 1
    write_if_changed(args.cv, new_cv)
    print(f"updated Publications section in {args.cv} ({len(selected)} entries)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
