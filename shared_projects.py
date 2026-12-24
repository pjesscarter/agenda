"""Shared projects (Labs, prototype): see a group's projects on your own board.

One Agenda, on a machine the group already runs, is the *shared server*: it
holds only shared projects. Everyone else's Agenda connects to it with a code
made for that person (`add_person`), and shows the projects they are a member
of beside their own. This first version only reads: nothing on anyone's board is sent.

Two roles, both here, both only while the switch `shared_projects` is on:

- the shared server answers GET /api/shared/projects for a person with the
  projects they are a member of (`projects_for`), and nothing about any other
  project. That's the only route their key opens (remote_devices.MEMBER_ROUTES);
- a member's Agenda (`fetch`, `refresh`) keeps the last answer in its own
  database, so the cards still show when the server can't be reached.

People are kept apart from the owner's paired devices (`remote_devices`), whose
keys reach the whole board. They have their own table, not a mark in that one,
so that an older Agenda opening this database refuses their keys instead of
taking them for the owner's phone.

What a member is sent is the list in `_todo` and `projects_for`, nothing else:
not file paths, briefs, flags, planned days, rows, AI usage or meetings.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import features
import remote_devices

KEY = "shared_projects"
SCHEMA = 1
MAX_ANSWER_BYTES = 16 * 1024 * 1024
TIMEOUT_SECONDS = 8.0
# How often a member's Agenda asks the shared server for changes.
POLL_SECONDS = float(os.environ.get("AGENDA_SHARED_POLL_SECONDS") or 15)
DAYS_DONE_SHOWN = 14


class SharedError(ValueError):
    """Something to tell the user, in plain words."""


def migrate(conn: sqlite3.Connection) -> None:
    """Idempotent. Not part of iCloud sync."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS shared_members ("
        "project_uuid TEXT NOT NULL, person_id INTEGER NOT NULL, added_at TEXT NOT NULL, "
        "PRIMARY KEY (project_uuid, person_id))")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS shared_people ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE, "
        "created_at TEXT NOT NULL, revoked_at TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS shared_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# ---------------------------------------------------------------------------
# On the shared server
# ---------------------------------------------------------------------------

def add_person(conn: sqlite3.Connection, name: str, server: Optional[str] = None) -> dict[str, Any]:
    """Make a code for one person. Only its key's hash is stored."""
    try:
        name, token, payload = remote_devices.new_pairing(conn, name, server)
    except ValueError as exc:
        raise SharedError(str(exc))
    with conn:
        cur = conn.execute("INSERT INTO shared_people (name, token_hash, created_at) VALUES (?, ?, ?)",
                           (name, remote_devices.hash_token(token), _now()))
    return {"person": {"id": cur.lastrowid, "name": name}, "pairing": payload,
            "code": remote_devices.pairing_code(payload)}


def list_people(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [{"id": r["id"], "name": r["name"]} for r in conn.execute(
        "SELECT id, name FROM shared_people WHERE revoked_at IS NULL ORDER BY name COLLATE NOCASE, id")]


def revoke_person(conn: sqlite3.Connection, person_id: int) -> bool:
    with conn:
        cur = conn.execute("UPDATE shared_people SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                           (_now(), person_id))
    return cur.rowcount > 0


def person_for_token(conn: sqlite3.Connection, token: str) -> Optional[sqlite3.Row]:
    wanted = remote_devices.hash_token(token)
    match = None
    for row in conn.execute("SELECT * FROM shared_people WHERE revoked_at IS NULL"):
        if hmac.compare_digest(row["token_hash"], wanted):
            match = row
    return match


def serving(conn: sqlite3.Connection) -> bool:
    """Whether people may ask this Agenda: the switch is on, its Tailscale
    name is saved and somebody has a code."""
    return bool(features.effective_value(conn, KEY) and remote_devices.configured_name(conn) and list_people(conn))


def set_members(conn: sqlite3.Connection, project_id: int, person_ids: list[int]) -> list[dict[str, Any]]:
    """Replace a project's members with these people."""
    row = conn.execute("SELECT stable_uuid FROM projects WHERE id = ? AND sync_deleted_at IS NULL",
                       (project_id,)).fetchone()
    if row is None:
        raise SharedError("There's no such project.")
    if not set(person_ids) <= {p["id"] for p in list_people(conn)}:
        raise SharedError("Only people who have a code for this Agenda can be members.")
    with conn:
        conn.execute("DELETE FROM shared_members WHERE project_uuid = ?", (row["stable_uuid"],))
        conn.executemany("INSERT INTO shared_members (project_uuid, person_id, added_at) VALUES (?, ?, ?)",
                         [(row["stable_uuid"], d, _now()) for d in sorted(set(person_ids))])
    return _members(conn, row["stable_uuid"])


def _members(conn: sqlite3.Connection, project_uuid: str) -> list[dict[str, Any]]:
    return [{"id": r["id"], "name": r["name"]} for r in conn.execute(
        "SELECT p.id, p.name FROM shared_members m JOIN shared_people p ON p.id = m.person_id "
        "WHERE m.project_uuid = ? AND p.revoked_at IS NULL ORDER BY p.name COLLATE NOCASE, p.id",
        (project_uuid,))]


def _notes(raw: Optional[str]) -> list[dict[str, str]]:
    try:
        items = json.loads(raw or "[]")
    except ValueError:
        return []
    out = []
    for n in items if isinstance(items, list) else []:
        if isinstance(n, dict) and n.get("text"):
            out.append({"ts": str(n.get("ts") or ""), "author": str(n.get("author") or ""), "text": str(n["text"])})
    return out


def _todo(row: sqlite3.Row, uuids: dict[int, str]) -> dict[str, Any]:
    return {
        "stable_id": row["stable_uuid"],
        "parent": uuids.get(row["parent_id"]) if row["parent_id"] is not None else None,
        "text": row["text"],
        "owner": (row["owner"] or "").strip(),
        "deadline": row["deadline"],
        "effort": row["effort"],
        "is_blocker": bool(row["is_blocker"]),
        "in_progress": bool(row["in_progress"]),
        "awaiting_review": bool(row["awaiting_review"]),
        "for_later": bool(row["for_later"]),
        "completed": bool(row["completed"]),
        "completed_at": row["completed_at"],
        "notes": _notes(row["notes"]),
    }


def projects_for(conn: sqlite3.Connection, person_id: int) -> list[dict[str, Any]]:
    """The projects this person is a member of, and only those."""
    since = (datetime.now(timezone.utc) - timedelta(days=DAYS_DONE_SHOWN)).isoformat()
    out = []
    for p in conn.execute(
            "SELECT p.* FROM projects p JOIN shared_members m ON m.project_uuid = p.stable_uuid "
            "WHERE m.person_id = ? AND p.archived = 0 AND p.sync_deleted_at IS NULL "
            "ORDER BY p.name COLLATE NOCASE, p.id", (person_id,)).fetchall():
        rows = conn.execute(
            "SELECT * FROM todos WHERE project_id = ? AND sync_deleted_at IS NULL "
            "AND (completed = 0 OR completed_at >= ?) "
            "ORDER BY for_later, (parent_id IS NOT NULL), display_order, id",
            (p["id"], since)).fetchall()
        uuids = {r["id"]: r["stable_uuid"] for r in rows}
        out.append({
            "stable_id": p["stable_uuid"],
            "name": p["name"],
            "northstars": [str(n) for n in json.loads(p["northstars"] or "[]")],
            "notes": _notes(p["notes"]),
            "members": _members(conn, p["stable_uuid"]),
            "todos": [_todo(r, uuids) for r in rows],
        })
    return out


# ---------------------------------------------------------------------------
# On a member's Agenda
# ---------------------------------------------------------------------------

def _get(conn: sqlite3.Connection, key: str) -> Any:
    row = conn.execute("SELECT value FROM shared_state WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else None


def _set(conn: sqlite3.Connection, **values: Any) -> None:
    with conn:
        conn.executemany("INSERT INTO shared_state (key, value) VALUES (?, ?) "
                         "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                         [(k, json.dumps(v)) for k, v in values.items()])


def read_code(code: str) -> dict[str, str]:
    """A pairing code from the shared server's Settings -> where it is and the
    key to it. The address must be a Tailscale name reached over https."""
    text = "".join((code or "").split())
    try:
        data = json.loads(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))
        token, server = data["token"], data.get("mac") or "Shared server"
        host = remote_devices.normalize_ts_name(data["url"])
        if data["v"] != remote_devices.PAIRING_VERSION or not isinstance(token, str) or not token:
            raise ValueError
    except (binascii.Error, KeyError, TypeError, AttributeError, UnicodeError, ValueError):
        raise SharedError("That isn't a code from a shared Agenda. Copy the whole code and paste it again.")
    return {"host": host, "token": token, "server": str(server)[:60]}


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # the key goes nowhere else
        return None


def fetch(link: dict[str, str]) -> dict[str, Any]:
    """Ask the shared server for this member's projects. Blocking."""
    base = f"https://{link['host']}"
    headers = {"Authorization": f"Bearer {link['token']}", "Accept": "application/json"}
    # scripts/shared-demo.sh runs the "server" on this Mac, without Tailscale.
    # The request then looks as it would after `tailscale serve`, so the
    # server's own checks still decide it. Loopback only.
    demo = os.environ.get("AGENDA_SHARED_DEMO_PORT", "")
    if demo:
        base = f"http://127.0.0.1:{int(demo)}"
        headers.update({"Host": link["host"], "X-Forwarded-For": "127.0.0.1"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirects)
    try:
        with opener.open(urllib.request.Request(base + "/api/shared/projects", headers=headers),
                         timeout=TIMEOUT_SECONDS) as answer:
            raw = answer.read(MAX_ANSWER_BYTES + 1)
    except urllib.error.HTTPError as err:
        if err.code in (401, 403):
            raise SharedError("The shared server turned this code down. Ask whoever runs it if sharing is on, or for a new code.")
        raise SharedError("Shared projects aren't turned on there." if err.code == 404
                          else f"The shared server had a problem ({err.code}).")
    except (OSError, ValueError):
        raise SharedError("Can't reach the shared server. Is Tailscale on?")
    try:
        if len(raw) > MAX_ANSWER_BYTES:
            raise ValueError
        data = json.loads(raw)
        if data["schema"] != SCHEMA:
            raise SharedError("The shared server and this Agenda are on different versions.")
        if not isinstance(data["projects"], list) or not isinstance(data["me"]["name"], str):
            raise ValueError
    except SharedError:
        raise
    except (KeyError, TypeError, ValueError):
        raise SharedError("The shared server sent something Agenda couldn't read.")
    return data


def connected(conn: sqlite3.Connection) -> Optional[dict[str, str]]:
    return _get(conn, "link")


def store(conn: sqlite3.Connection, data: dict[str, Any]) -> bool:
    """Keep an answer. True if what the board shows changed."""
    digest = hashlib.sha256(json.dumps([data["me"], data["projects"]], sort_keys=True).encode()).hexdigest()
    changed = digest != _get(conn, "digest") or bool(_get(conn, "error"))
    _set(conn, me=data["me"], projects=data["projects"], digest=digest, error="", synced_at=_now())
    return changed


def connect(conn: sqlite3.Connection, link: dict[str, str], data: dict[str, Any]) -> None:
    _set(conn, link=link)
    store(conn, data)


def note_error(conn: sqlite3.Connection, message: str) -> bool:
    changed = message != (_get(conn, "error") or "")
    _set(conn, error=message)
    return changed


def disconnect(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute("DELETE FROM shared_state WHERE key != 'rows'")


def set_row(conn: sqlite3.Connection, stable_id: str, category: str) -> None:
    """Which row a shared project sits in. Each member's own choice."""
    if conn.execute("SELECT 1 FROM board_rows WHERE key = ?", (category,)).fetchone() is None:
        raise SharedError("There's no such row.")
    _set(conn, rows={**(_get(conn, "rows") or {}), stable_id: category})


def board(conn: sqlite3.Connection) -> dict[str, Any]:
    """What the page shows. Never includes the key."""
    link = connected(conn)
    if not link:
        return {"connected": False, "projects": []}
    rows = _get(conn, "rows") or {}
    return {
        "connected": True,
        "server": link["server"],
        "me": _get(conn, "me"),
        "synced_at": _get(conn, "synced_at"),
        "error": _get(conn, "error") or "",
        "projects": [{**p, "row": rows.get(p.get("stable_id"))} for p in _get(conn, "projects") or []],
    }
