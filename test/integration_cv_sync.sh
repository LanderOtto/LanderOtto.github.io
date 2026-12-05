#!/usr/bin/env bash
set -euo pipefail

# The committed _data/cv.yml intentionally has NO Publications section (author
# names are not tracked in the repo); bin/update_cv_publications.py inserts it
# at deploy time. This test exercises the insertion against a temp copy.

tmp="$(mktemp -d)"
cleanup() {
  rm -rf "${tmp}"
}
trap cleanup EXIT

pip3 install -q pybtex

cp _data/cv.yml "${tmp}/cv.yml"
cp _data/cv.yml "${tmp}/cv.yml.orig"

python3 bin/update_cv_publications.py --cv "${tmp}/cv.yml"
cp "${tmp}/cv.yml" "${tmp}/cv.yml.after1"
# idempotent: a second run must leave the copy byte-identical
python3 bin/update_cv_publications.py --cv "${tmp}/cv.yml"
cmp "${tmp}/cv.yml" "${tmp}/cv.yml.after1"
# and the copy must differ from the original (which has no Publications)
if cmp -s "${tmp}/cv.yml" "${tmp}/cv.yml.orig"; then
  echo "expected the temp copy to gain a Publications section" >&2
  exit 1
fi

python3 - "${tmp}/cv.yml" "${tmp}/cv.yml.orig" <<'PY'
import re
import sys
import yaml

cv_path, orig_path = sys.argv[1], sys.argv[2]
cv = yaml.safe_load(open(cv_path))["cv"]
orig = yaml.safe_load(open(orig_path))["cv"]

pubs = cv["sections"]["Publications"]
assert len(pubs) == 11, f"expected 11 publications, got {len(pubs)}"
for entry in pubs:
    assert set(entry) <= {"title", "authors", "journal", "date", "doi", "url"}, set(entry)
    assert "title" in entry and "authors" in entry
assert "Publications" not in orig["sections"]
assert set(cv["sections"]) == set(orig["sections"]) | {"Publications"}
for key, value in orig["sections"].items():
    assert cv["sections"][key] == value, f"section drifted: {key}"

# byte-level: the copy is the original with only the Publications block
# inserted before the Skills section anchor
orig_text = open(orig_path).read()
copy_text = open(cv_path).read()
anchor = re.search(r"(?m)^    Skills:", orig_text)
assert anchor, "expected a '    Skills:' section in _data/cv.yml"
inserted = re.search(r"(?ms)^    Publications:.*?(?=^    Skills:)", copy_text)
assert inserted, "Publications block missing right before '    Skills:' in the copy"
assert copy_text == orig_text[: anchor.start()] + inserted.group(0) + orig_text[anchor.start() :]
PY

echo "cv sync integration checks passed"
