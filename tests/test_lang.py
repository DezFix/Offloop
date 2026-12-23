"""У каждой надписи есть английский перевод."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
CYRILLIC = re.compile("[А-Яа-яЁё]")


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def words():
    return {json.loads(k): json.loads(v) for k, v in re.findall(r'^  ("(?:[^"\\]|\\.)*"): (".*"),$', read("offloop/web/lang.js"), re.M)}


def test_everything_is_translated():
    used = {json.loads(k) for k in re.findall(r'\bL\(("(?:[^"\\]|\\.)*")\)', read("offloop/web/app.js"))}
    for file in ("offloop/app.py", "offloop/google.py", "offloop/update.py"):
        used |= {t for t in re.findall(r'(?:error\(\d+, "\w+", |Trouble\(|error = (?:None, )?\(?|else )"([^"]+)"', read(file)) if CYRILLIC.search(t)}
    known = words()
    assert len(used) > 250 and used - known.keys() == set()
    assert [v for v in known.values() if CYRILLIC.search(v) and v != "Русский"] == []


def test_no_text_without_translation():
    for n, line in enumerate(read("offloop/web/app.js").splitlines(), 1):
        code = re.sub(r"(^|\s)//.*", "", re.sub(r'\bL\("(?:[^"\\]|\\.)*"\)', "", line))
        assert not CYRILLIC.search(code) or "console.info" in line or '"Русский"' in line, f"app.js:{n}"
