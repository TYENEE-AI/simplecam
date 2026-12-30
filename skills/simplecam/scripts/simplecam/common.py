import hashlib
import json
import math
import os
import tempfile
from pathlib import Path

QUESTIONS = {"make":"能造出来吗", "fit":"尺寸合适吗", "insert":"能装进去吗",
             "retain":"能固定住吗", "operate":"装好后能工作吗"}
STATES = ("pass", "warning", "unknown", "blocked")


def require(condition, why):
    if not condition:
        raise ValueError(why)


def number(x):
    return type(x) in (float, int) and math.isfinite(x)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",",":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
        f.write(body+"\n")
    os.replace(f.name, path)


def item(q, target, status, code, detail, action, **values):
    require(q in QUESTIONS and status in STATES, "unknown question/status")
    return dict(question=q, target=target, status=status, code=code,
                detail=detail, action=action, **values)


def key_by_id(rows):
    require(isinstance(rows, list), "expected array")
    table = {}
    for row in rows:
        key = row["id"]
        require(isinstance(key, str) and key.strip() and key not in table, f"missing or duplicate id {key}")
        table[key] = row
    return table
