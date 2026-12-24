"""Operator-scoped English Android custom to-dos; no channel actions."""
import re
import time
from datetime import datetime

from . import reader
from .android import control, guarded_tap, label, one, require, walk
from .core import DeviceBusy, check_expiry, digest, durable, locked, matching_completion, sha
from .todos import reminder_time

READ = "slack_check_todo"
CREATE = "slack_create_todo"
CLEAR = "slack_clear_todo_reminder"
COMPLETE = "slack_complete_todo"
writes = (CREATE, CLEAR, COMPLETE)
schemas = {}
for op in (READ, *writes):
    keys = ["local", "timezone"] if op == CREATE else []
    schemas[op] = dict(type="object", additionalProperties=False, required=keys,
                       properties={k:dict(type="string", minLength=1, maxLength=80) for k in keys})


def exact(nodes, text):
    return one(n for n in nodes if label(n) == text)


def selected(nodes):
    exact(control(nodes, "sk_toolbar")["children"], "To-dos")
    tabs = control(nodes, "tab_layout")["children"]
    return label(one(n for n in tabs if n.get("selected")))


def observe(d, nodes, title):
    tab = selected(nodes)
    listing = control(walk([control(nodes,"view_pager")]), "recycler_view")
    rows = list(walk([listing]))
    body = exact(rows, title)
    require(body.get("identifier") == "com.Slack:id/body" and d.visible(body))
    if tab == "Completed":
        return "completed", None, None
    require(re.fullmatch(r"Added by you [1-9][0-9]*",tab))
    i = rows.index(body)
    complete, clear, remind = rows[i+1:i+4]
    for n, key in zip((complete,clear,remind),("complete_button","clear_button","remind_button")):
        require(n.get("identifier") == "com.Slack:id/"+key and d.visible(n))
    require(label(complete) == "Complete" and label(clear) == "Clear")
    require(label(remind) in ("Edit reminder","Set reminder"))
    return ("reminded" if label(remind) == "Edit reminder" else "active"), complete, remind


def form(nodes, title):
    root = one(n for n in nodes if n.get("identifier") == "android:id/content")
    body, when, day, field, clock, close, heading, create = root["children"]
    require([label(x) for x in (body,when,field,heading)] == [title+"\n","When","Time","To-do"])
    require(label(one(close["children"])) == "Close")
    require(label(one(create["children"])) == "Create a to-do" and create.get("clickable"))
    return day, label(day), label(clock), create


def perform(d, req, grant, reserve):
    op, title = req["operation"], req["title"]
    deadline = grant["expires_at"]

    def click(resolve, commit=False):
        button = resolve(d.view())
        require(d.visible(button))
        if commit:
            reserve()
        d._todo_target = resolve
        try:
            guarded_tap(d, button, deadline)
        finally:
            del d._todo_target

    def row(nodes):
        return observe(d,nodes,title)

    if op == CREATE:
        _, day, clock, _ = form(d.view(),title)
        click(lambda nodes: form(nodes,title)[0])
        calendar = d.view()
        exact(calendar,"Cancel")
        date = label(one(n for n in calendar if n.get("checked") is True and d.visible(n)))
        local = reminder_time(day,clock,date,req["timezone"])
        require(local == req["local"])
        click(lambda nodes: exact(nodes,"Cancel"))

        def create(nodes):
            _, day2, clock2, button = form(nodes,title)
            require((day2,clock2) == (day,clock))
            require(d.adb("shell","getprop persist.sys.timezone").strip() == req["timezone"])
            require(datetime.fromisoformat(local).timestamp() > time.time()+60)
            return button
        click(create, True)
        expected = "reminded"
    elif op == CLEAR:
        def reminder(nodes):
            state, _, button = row(nodes)
            require(state == "reminded")
            return button
        click(reminder)
        click(lambda nodes: exact(nodes,"Clear reminder"), True)
        expected = "active"
    else:
        def finish(nodes):
            state, button, _ = row(nodes)
            require(op == COMPLETE and state == "active")
            return button
        click(finish, True)
        def completed(nodes):
            require(selected(nodes).startswith("Added by you ") and not any(label(n)==title for n in nodes))
            return exact(control(nodes,"tab_layout")["children"],"Completed")
        click(completed)
        expected = "completed"
    require(row(d.view())[0] == expected)
    return expected


def run(req, grant, root):
    attempted = False
    unknown = dict(status="unknown", reason="inspect_todo_do_not_retry")
    try:
        fp = digest(req,{})
        require(grant["profile"]["mode"] == "todo" and grant["id"].strip()
                and grant["digest"] == fp and "expires_at" in grant)
        with locked(root):
            pending = root / (sha(grant["id"].encode())+".pending")
            done = pending.with_suffix(".done")
            if pending.exists():
                require(pending.read_text().partition(":")[0] == fp)
                if matching_completion(pending):
                    return dict(status="confirmed", replayed=True, evidence="historical")
                return unknown
            require(not done.exists() and check_expiry(grant))

            def reserve():
                nonlocal attempted
                require(check_expiry(grant) and not attempted)
                attempted = True
                durable(pending, f"{fp}:{time.time_ns()//1000}")

            state = perform(reader.open_device(),req,grant,reserve)
            durable(done,fp)
            return dict(status="confirmed", replayed=False, state=state, evidence="visible_title")
    except DeviceBusy:
        return dict(status="not_submitted",reason="device_busy")
    except Exception:
        return unknown if attempted else dict(status="not_submitted",reason="check_approval_or_screen")
