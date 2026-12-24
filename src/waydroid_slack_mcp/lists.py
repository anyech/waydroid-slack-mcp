"""Offline validation of a proposed table. No device or account access."""
import json
import unicodedata
from datetime import date


def require(ok):
    if not ok:
        raise ValueError("invalid_list_request")


def unique(items):
    obj = dict(items)
    require(len(obj) == len(items))
    return obj


def name(value):
    require(isinstance(value, str) and value and value.isprintable() and value == value.strip())
    return unicodedata.normalize("NFKC", value).casefold()


def preview(stream):
    packet = json.load(stream, object_pairs_hook=unique)
    require(isinstance(packet, dict) and packet.keys() == {"name", "fields", "rows"})
    name(packet["name"])
    fields, rows = packet["fields"], packet["rows"]
    require(isinstance(fields, list) and 1 <= len(fields) <= 50 and isinstance(rows, list))
    schema = {}
    seen = set()
    for field in fields:
        require(isinstance(field, dict))
        key, kind = field.get("name"), field.get("type")
        normalized = name(key)
        require(normalized not in seen)
        seen.add(normalized)
        require(kind in ("text", "date", "select", "multi_select"))
        options = None
        if kind in ("select", "multi_select"):
            require(field.keys() == {"name", "type", "options"})
            options = field["options"]
            require(isinstance(options, list) and options)
            require(len({name(option) for option in options}) == len(options))
        else:
            require(field.keys() == {"name", "type"})
        schema[key] = kind, options
    for row in rows:
        require(isinstance(row, dict) and row and row.keys() <= schema.keys())
        for key, value in row.items():
            kind, options = schema[key]
            if kind == "multi_select":
                require(isinstance(value, list) and all(v in options for v in value))
                require(len(set(value)) == len(value))
            else:
                require(isinstance(value, str))
                if kind == "date":
                    require(date.fromisoformat(value).isoformat() == value)
                elif kind == "select":
                    require(value in options)
    return dict(fields=len(fields), rows=len(rows), submitted=False, device_checked=False)
