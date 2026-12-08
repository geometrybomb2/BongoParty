"""Persist local interface and desktop-pet preferences."""
import hashlib
import json
from pathlib import Path
import uuid


def load(path):
    try:
        value = json.loads(Path(path).read_text("utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, values):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def position_key(player, own_id):
    if player["id"] == own_id:
        return "self"
    return "peer-" + hashlib.sha256(player["nick"].encode("utf-8")).hexdigest()


def position(positions, key):
    if not isinstance(positions, dict):
        return None
    value = positions.get(key)
    if (isinstance(value, list) and len(value) == 2 and
            all(type(item) is int and -50000 <= item <= 50000 for item in value)):
        return value
    return None


def integer(values, key, default, minimum, maximum):
    value = values.get(key)
    return value if type(value) is int and minimum <= value <= maximum else default


def boolean(values, key, default):
    value = values.get(key)
    return value if type(value) is bool else default


def string(values, key, default, limit):
    value = values.get(key)
    return value if isinstance(value, str) and len(value) <= limit else default
