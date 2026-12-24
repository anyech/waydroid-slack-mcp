"""Experimental operator-positioned List item edit. No discovery or sharing."""
import time

from . import reader
from .android import guarded_tap, label, one, require
from .core import check_expiry, digest, durable, locked, matching_completion, sha


def editor(nodes, value):
    for key in ("Name", "Cancel"):
        one(n for n in nodes if label(n) == key)
    field = one(n for n in nodes if n.get("focused"))
    require(field["type"] == "android.widget.MultiAutoCompleteTextView" and field.get("text") == value)
    return one(n for n in nodes if label(n) == "Done")


def rename(req, grant, state):
    unknown = dict(status="unknown", reason="inspect_list_do_not_retry")
    reserved = False
    try:
        fp = digest(req, {})
        require(grant["profile"]["mode"] == req["operation"] and grant["id"].strip()
                and grant["digest"] == fp and "expires_at" in grant)
        with locked(state):
            pending = state / (sha(grant["id"].encode()) + ".pending")
            done = pending.with_suffix(".done")
            if pending.exists():
                require(pending.read_text().partition(":")[0] == fp)
                if matching_completion(pending):
                    return dict(status="confirmed", replayed=True, evidence="historical")
                return unknown
            require(not done.exists() and check_expiry(grant))
            device = reader.open_device()
            old, new = req["old"], req["new"]
            title, _ = reader.item_detail(device, req, old)
            guarded_tap(device, title, grant["expires_at"])
            nodes = device.view()
            if not any(n.get("focused") for n in nodes):
                for key in ("Name", "Cancel", "Done"):
                    one(n for n in nodes if label(n) == key)
                field = one(n for n in nodes if n.get("type") == "android.widget.MultiAutoCompleteTextView")
                require(device.visible(field) and field.get("text") == old)
                guarded_tap(device, field, grant["expires_at"])
                nodes = device.view()
            editor(nodes, old)
            require(check_expiry(grant))
            reserved = True
            durable(pending, f"{fp}:{time.time_ns() // 1000}")
            steps = [(old, "input keyevent KEYCODE_MOVE_END")]
            prefix = old
            if len(new) == len(old):
                steps.append((old, "input keyevent KEYCODE_DEL"))
                prefix = old[:-1]
            steps.append((prefix, "input text " + new[len(prefix):]))
            for expected, command in steps:
                editor(device.view(), expected)
                require(check_expiry(grant))
                device.adb("shell", command)
            button = editor(device.view(), new)
            require(device.visible(button))
            device._list_editor_check = lambda nodes: editor(nodes, new)
            try:
                guarded_tap(device, button, grant["expires_at"])
            finally:
                del device._list_editor_check
            reader.item_detail(device, req, new)
            durable(done, fp)
            return dict(status="confirmed", evidence="item_detail", replayed=False)
    except Exception:
        if reserved:
            return unknown
        return dict(status="not_submitted", reason="check_approval_or_item")
