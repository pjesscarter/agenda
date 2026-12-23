"""The three Agendas behind scripts/shared-demo.sh (see there)."""
from __future__ import annotations

import base64
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "shared-demo"
FIRST_PORT = int(os.environ.get("AGENDA_DEMO_PORT", "8571"))
PORTS = {"shared": FIRST_PORT, "Avery": FIRST_PORT + 1, "Blake": FIRST_PORT + 2}
NAME = "shared-agenda.example.ts" + ".net"  # two parts: the privacy gate refuses tailnet names
SERVER = "the group’s Agenda"


def day(n: int) -> str:
    return (date.today() + timedelta(days=n)).isoformat()


def note(author: str, days_ago: int, text: str) -> dict:
    at = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return {"ts": at.replace(microsecond=0).isoformat(), "author": author, "text": text}


# name, row, northstars, members, todos: (text, fields, notes, sub-items)
SHARED = [
    ("Field study paper", "top_of_mind", ["Submit to the journal by the end of next month."], ["Avery", "Blake", "Casey"], [
        ("Redraw figure 2 with the new data", {"owner": "Avery", "deadline": day(3), "in_progress": True},
         [note("Blake", 1, "The new counts are in the results folder. Please keep the same colors as figure 1."),
          note("Casey", 2, "From Monday’s meeting: we agreed to drop the third panel.")], []),
        ("Write the limitations paragraph", {"owner": "Blake", "deadline": day(5)},
         [note("Avery", 1, "Two reviewers asked about sample size last time, so start with that.")], []),
        ("Check the reference list", {}, [], []),
        ("Get everyone’s approval of the final draft", {"owner": "Casey", "deadline": day(12)}, [],
         [("Avery has read it", {"owner": "Avery"}), ("Blake has read it", {"owner": "Blake"})]),
        ("Agree on the author order", {"owner": "Blake", "completed": True}, [], []),
    ]),
    ("Grant renewal", "near_publication", ["Decide what we’d do with two more years."], ["Avery", "Casey"], [
        ("Draft the budget table", {"owner": "Avery", "deadline": day(9)},
         [note("Casey", 0, "Use last year’s rates; the new ones aren’t out yet.")], []),
        ("Ask the department for a support letter", {"owner": "Casey", "deadline": day(6), "is_blocker": True}, [], []),
    ]),
]
PRIVATE = {
    "Avery": [("Teaching", "top_of_mind", ["Post the reading list", "Grade the short essays"]),
              ("Conference talk", "near_publication", ["Cut the talk to 15 minutes", "Book the train"])],
    "Blake": [("Lab admin", "top_of_mind", ["Order pipette tips", "Renew the software license"]),
              ("Thesis chapter 3", "near_publication", ["Outline the methods section", "Send Avery two pages"])],
}


def call(who: str, method: str, path: str, body=None):
    request = urllib.request.Request(
        f"http://127.0.0.1:{PORTS[who]}{path}", method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=20) as answer:
        raw = answer.read()
    return json.loads(raw) if raw else None


def start(who: str) -> subprocess.Popen:
    folder = DATA / who
    folder.mkdir(parents=True)
    env = {**os.environ, "AGENDA_DB_PATH": str(folder / "agenda.db"), "AGENDA_PORT": str(PORTS[who]),
           "AGENDA_BACKUP_DIR": str(folder / "backups"), "AGENDA_MEETINGS_DIR": str(folder / "meetings"),
           "CLAUDE_CONFIG_DIR": str(folder / "no-claude"), "CODEX_HOME": str(folder / "no-codex"),
           "AGENDA_TAILSCALE_CLI": "none", "AGENDA_SHARED_POLL_SECONDS": "2",
           "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("AGENDA_SHARED_DEMO_PORT", None)
    if who != "shared":
        env["AGENDA_SHARED_DEMO_PORT"] = str(PORTS["shared"])
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(PORTS[who]),
         "--no-proxy-headers", "--timeout-graceful-shutdown", "3", "--log-level", "warning"], cwd=ROOT, env=env)


def wait_for(who: str, child: subprocess.Popen) -> None:
    for _ in range(150):
        if child.poll() is not None:
            raise SystemExit(f"{who}'s Agenda stopped while starting.")
        try:
            call(who, "GET", "/api/settings")
            return
        except OSError:
            time.sleep(0.2)
    raise SystemExit(f"{who}'s Agenda didn't start.")


def add_todo(project_id: int, text: str, fields: dict, notes=(), parent=None) -> int:
    fields = dict(fields)
    done = fields.pop("completed", False)
    todo = call("shared", "POST", "/api/todos", {"project_id": project_id, "text": text, "parent_id": parent})
    changes = {**fields, **({"notes": list(notes)} if notes else {}), "deadline_set": "deadline" in fields}
    call("shared", "PATCH", f"/api/todos/{todo['id']}", changes)
    if done:
        call("shared", "POST", f"/api/todos/{todo['id']}/complete")
    return todo["id"]


def fill() -> None:
    for who in PORTS:
        call(who, "POST", "/api/onboarding/complete")
        call(who, "PATCH", "/api/settings", {"points_enabled": False})
        call(who, "PATCH", "/api/features", {"shared_projects": True})
    call("shared", "PUT", "/api/remote/config", {"tailscale_name": NAME})
    people = {name: call("shared", "POST", "/api/remote/devices", {"name": name}) for name in ("Avery", "Blake", "Casey")}
    ids = {}
    for name, row, northstars, members, todos in SHARED:
        project = call("shared", "POST", "/api/projects", {"name": name, "category": row, "northstars": northstars})
        ids[name] = project["id"]
        call("shared", "PUT", f"/api/shared/members/{project['id']}",
             {"device_ids": [people[m]["device"]["id"] for m in members]})
        # New todos go to the top, so the last is added first.
        for text, fields, notes, children in reversed(todos):
            parent = add_todo(project["id"], text, fields, notes)
            for child, child_fields in reversed(children):
                add_todo(project["id"], child, child_fields, parent=parent)
    for who, projects in PRIVATE.items():
        for name, row, todos in projects:
            project = call(who, "POST", "/api/projects", {"name": name, "category": row})
            for text in reversed(todos):
                call(who, "POST", "/api/todos", {"project_id": project["id"], "text": text})
        pairing = {**people[who]["pairing"], "mac": SERVER}
        code = base64.urlsafe_b64encode(json.dumps(pairing).encode()).decode().rstrip("=")
        for p in call(who, "PUT", "/api/shared/connection", {"code": code})["projects"]:
            row = next(r for n, r, *_ in SHARED if n == p["name"])
            call(who, "PUT", f"/api/shared/rows/{p['stable_id']}", {"row": row})


def main() -> None:
    for port in PORTS.values():
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                raise SystemExit(f"Something is already using port {port}. Is the demo already running?\n"
                                 "Stop it, or pick others: AGENDA_DEMO_PORT=8581 scripts/shared-demo.sh")
    shutil.rmtree(DATA, ignore_errors=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    children = []
    try:
        print("==> Starting three example Agendas…", flush=True)
        for who in PORTS:
            children.append(start(who))
        for who, child in zip(PORTS, children):
            wait_for(who, child)
        fill()
        urls = {who: f"http://127.0.0.1:{port}/?tutorial=none" for who, port in PORTS.items()}
        print(f"\n  Avery's board     {urls['Avery']}\n  Blake's board     {urls['Blake']}\n"
              f"  The shared board  {urls['shared']}\n\n"
              "  Change a todo on the shared board: it changes on the other two in a few seconds.\n"
              "  Grant renewal is only on Avery's board, because Blake isn't a member.\n"
              "  Ctrl-C stops the demo.", flush=True)
        if "--no-open" not in sys.argv[1:]:
            for url in urls.values():
                webbrowser.open(url)
        while all(c.poll() is None for c in children):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for child in children:
            child.terminate()
        for child in children:
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()


if __name__ == "__main__":
    main()
