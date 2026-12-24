"""Shared projects (Labs, shared_projects.py): who is told what, what is
never sent, and that nothing happens with the switch off. A temporary
database plays both parts; no Tailscale and no network."""
from __future__ import annotations

import base64
import json
import unittest
import urllib.error
from unittest import mock

import features
import main
import remote_devices
import shared_projects
from tests.test_remote_devices import LOCAL, TS, RemoteDevicesBase, call, remote


class SharedProjectsTests(RemoteDevicesBase):
    def setUp(self):
        super().setUp()
        with self.conn:
            for table in ("shared_members", "shared_people", "shared_state", "feature_flags", "todos", "projects"):
                self.conn.execute(f"DELETE FROM {table}")
        self._switch(True)
        remote_devices.set_configured_name(self.conn, TS)
        self.avery = shared_projects.add_person(self.conn, "Avery", "Group")
        self.blake = shared_projects.add_person(self.conn, "Blake", "Group")
        self.paper = self._project("Paper", [self.avery, self.blake])
        self.grant = self._project("Grant", [self.avery])
        self.secret = self._project("Not shared", [])

    def _switch(self, on):
        features.set_features(self.conn, {"shared_projects": on})

    def _project(self, name, members):
        row = self.conn.execute("SELECT key FROM board_rows ORDER BY position LIMIT 1").fetchone()[0]
        status, project = call("POST", "/api/projects", LOCAL, {
            "name": name, "category": row, "paths": ["/private/place"]})
        self.assertEqual(status, 201)
        if members:
            status, _ = call("PUT", f"/api/shared/members/{project['id']}", LOCAL,
                             {"person_ids": [m["person"]["id"] for m in members]})
            self.assertEqual(status, 200)
        return project

    def _ask(self, who):
        return remote("/api/shared/projects", token=who["pairing"]["token"])

    # -- off -----------------------------------------------------------------

    def test_shared_projects_off_unchanged(self):
        """Off: no route answers, nobody is asked anything, and a board that
        was connected keeps its connection for later."""
        link = shared_projects.read_code(self.avery["code"])
        shared_projects.connect(self.conn, link, self._ask(self.avery)[1])
        before = call("GET", "/api/projects", LOCAL)
        self._switch(False)
        self.assertEqual(call("GET", "/api/projects", LOCAL), before)
        self.assertFalse(main._remote_mode_on())
        self.assertEqual(self._ask(self.avery)[0], 403)
        for method, path, body in (("GET", "/api/shared/board", None), ("DELETE", "/api/shared/connection", None),
                                   ("GET", "/api/shared/people", None), ("POST", "/api/shared/people", {"name": "Casey"}),
                                   ("DELETE", f"/api/shared/people/{self.avery['person']['id']}", None),
                                   ("PUT", "/api/shared/connection", {"code": self.avery["code"]}),
                                   ("PUT", "/api/shared/rows/x", {"row": "x"}),
                                   ("PUT", f"/api/shared/members/{self.paper['id']}", {"person_ids": []})):
            with mock.patch.object(shared_projects, "fetch") as fetch:
                self.assertEqual(call(method, path, LOCAL, body)[0], 404, path)
                fetch.assert_not_called()
        self.assertEqual(shared_projects.connected(self.conn), link)

    # -- the shared server ----------------------------------------------------

    def test_each_person_gets_only_their_projects(self):
        status, avery = self._ask(self.avery)
        self.assertEqual(status, 200)
        self.assertEqual([p["name"] for p in avery["projects"]], ["Grant", "Paper"])
        _, blake = self._ask(self.blake)
        self.assertEqual([p["name"] for p in blake["projects"]], ["Paper"])
        self.assertEqual([m["name"] for m in blake["projects"][0]["members"]], ["Avery", "Blake"])
        self.assertNotIn("Grant", json.dumps(blake))
        self.assertNotIn("Not shared", json.dumps(avery))

    def test_removed_people_get_nothing(self):
        shared_projects.revoke_person(self.conn, self.blake["person"]["id"])
        self.assertEqual(self._ask(self.blake)[0], 403)
        _, avery = self._ask(self.avery)
        paper = next(p for p in avery["projects"] if p["name"] == "Paper")
        self.assertEqual([m["name"] for m in paper["members"]], ["Avery"])

    def test_private_fields_are_never_sent(self):
        _, todo = call("POST", "/api/todos", LOCAL, {"project_id": self.paper["id"], "text": "Figure"})
        status, _ = call("PATCH", f"/api/todos/{todo['id']}", LOCAL, {
            "owner": "Blake", "deadline": "2027-01-08", "deadline_set": True, "brief": "see /private/place", "flagged": True,
            "paths": ["/private/place"]})
        self.assertEqual(status, 200)
        call("POST", f"/api/todos/{todo['id']}/notes", LOCAL, {"text": "Hello"})
        _, answer = self._ask(self.blake)
        sent = answer["projects"][0]["todos"][0]
        self.assertEqual((sent["owner"], sent["deadline"], sent["notes"][0]["text"]), ("Blake", "2027-01-08", "Hello"))
        self.assertEqual(set(sent), {"stable_id", "parent", "text", "owner", "deadline", "effort", "is_blocker",
                                     "in_progress", "awaiting_review", "for_later", "completed", "completed_at", "notes"})
        self.assertEqual(set(answer["projects"][0]), {"stable_id", "name", "northstars", "notes", "members", "todos"})
        self.assertNotIn("private", json.dumps(answer))

    def test_only_a_member_may_ask(self):
        self.assertEqual(call("GET", "/api/shared/projects", LOCAL)[0], 403)
        self.assertEqual(remote("/api/shared/projects", token="wrong")[0], 403)
        token = self.blake["pairing"]["token"]
        self.assertEqual(remote("/api/shared/board", token=token)[0], 403)
        self.assertEqual(remote(f"/api/shared/members/{self.grant['id']}", method="PUT", token=token,
                                body={"person_ids": [self.blake["person"]["id"]]})[0], 403)

    def test_a_member_reaches_nothing_but_their_projects(self):
        """A member's key is not a paired phone's: the phone's routes read and
        change the whole board, projects they aren't in included."""
        _, todo = call("POST", "/api/todos", LOCAL, {"project_id": self.grant["id"], "text": "Budget"})
        uuid, revision = self.conn.execute(
            "SELECT stable_uuid, sync_revision FROM todos WHERE id = ?", (todo["id"],)).fetchone()
        edit = {"schema_version": 2, "mutation_id": "00000000-0000-4000-8000-000000000001", "device_id": "phone",
                "entity_kind": "todo", "entity_id": uuid, "operation": "scalar_edit", "base_revision": revision,
                "proposed_payload": json.dumps({"text": "Changed"})}
        text = lambda: self.conn.execute("SELECT text FROM todos WHERE id = ?", (todo["id"],)).fetchone()[0]
        phone = remote_devices.add_device(self.conn, "Pixel")["pairing"]["token"]
        member = self.blake["pairing"]["token"]
        for paired_too in (True, False):
            with self.subTest(paired_too=paired_too):
                for method, path in sorted(remote_devices.REMOTE_ROUTES) + [("GET", "/api/projects"), ("GET", "/api/shared/people")]:
                    status, answer = remote(path, method=method, token=member, body=None if method == "GET" else edit)
                    self.assertEqual((status, answer["detail"]),
                                     (403, "Members can only see the projects shared with them."), path)
                self.assertEqual(text(), "Budget")
                self.assertEqual(self._ask(self.blake)[0], 200)
            if paired_too:
                # The same edit from the owner's phone works, so the refusal above is about who asks.
                self.assertEqual(remote("/api/shared/projects", token=phone)[0], 403)
                self.assertEqual(remote("/api/sync/mutations", method="POST", token=phone, body=edit)[1]["outcome"], "accept")
                self.assertEqual(text(), "Changed")
                with self.conn:
                    self.conn.execute("UPDATE todos SET text = 'Budget' WHERE id = ?", (todo["id"],))
                    self.conn.execute("DELETE FROM remote_devices")

    def test_an_older_agenda_refuses_members(self):
        """Without shared projects' own lookup, a member's key is just wrong."""
        self.assertIsNone(remote_devices.device_for_token(self.conn, self.blake["pairing"]["token"]))
        self.assertFalse(remote_devices.enabled(self.conn))

    def test_members_must_have_a_code(self):
        status, _ = call("PUT", f"/api/shared/members/{self.paper['id']}", LOCAL, {"person_ids": [999]})
        self.assertEqual(status, 400)
        self.assertEqual(len(self._ask(self.avery)[1]["projects"]), 2)

    # -- a member's board ------------------------------------------------------

    def _connect(self, who):
        with mock.patch.object(shared_projects, "fetch", side_effect=lambda link: self._ask(who)[1]):
            return call("PUT", "/api/shared/connection", LOCAL, {"code": who["code"]})

    def test_connect_place_and_disconnect(self):
        status, board = self._connect(self.blake)
        self.assertEqual(status, 200)
        self.assertEqual((board["server"], board["me"]["name"]), ("Group", "Blake"))
        self.assertNotIn(self.blake["pairing"]["token"], json.dumps(board))
        sid = board["projects"][0]["stable_id"]
        self.assertIsNone(board["projects"][0]["row"])
        row = self.conn.execute("SELECT key FROM board_rows ORDER BY position DESC LIMIT 1").fetchone()[0]
        _, board = call("PUT", f"/api/shared/rows/{sid}", LOCAL, {"row": row})
        self.assertEqual(board["projects"][0]["row"], row)
        self.assertEqual(call("PUT", f"/api/shared/rows/{sid}", LOCAL, {"row": "nowhere"})[0], 400)
        _, board = call("DELETE", "/api/shared/connection", LOCAL)
        self.assertEqual(board, {"connected": False, "projects": []})
        self.assertIsNone(shared_projects.connected(self.conn))

    def test_a_server_that_cannot_be_reached_keeps_the_last_copy(self):
        import asyncio
        self._connect(self.blake)
        with mock.patch.object(shared_projects, "fetch", side_effect=shared_projects.SharedError("Can't reach it.")):
            asyncio.run(main._refresh_shared_projects(self.conn))
        _, board = call("GET", "/api/shared/board", LOCAL)
        self.assertEqual((board["error"], len(board["projects"])), ("Can't reach it.", 1))
        with mock.patch.object(shared_projects, "fetch", side_effect=lambda link: self._ask(self.blake)[1]):
            asyncio.run(main._refresh_shared_projects(self.conn))
        self.assertEqual(call("GET", "/api/shared/board", LOCAL)[1]["error"], "")

    def test_codes(self):
        def code(**changes):
            data = {**self.avery["pairing"], **changes}
            return base64.urlsafe_b64encode(json.dumps(data).encode()).decode()
        self.assertEqual(shared_projects.read_code(code())["host"], TS)
        for bad in ("", "hello", code(url="https://example.com"), code(url=None), code(token=""), code(token=5), code(v=2),
                    base64.urlsafe_b64encode(b"[1]").decode()):
            with self.assertRaises(shared_projects.SharedError, msg=bad):
                shared_projects.read_code(bad)

    def test_fetch_says_what_went_wrong(self):
        link = shared_projects.read_code(self.avery["code"])
        for error, words in ((urllib.error.URLError("no"), "Can't reach"),
                             (urllib.error.HTTPError("u", 403, "", {}, None), "turned this code down"),
                             (urllib.error.HTTPError("u", 302, "", {}, None), "had a problem")):
            with mock.patch("urllib.request.OpenerDirector.open", side_effect=error):
                with self.assertRaisesRegex(shared_projects.SharedError, words):
                    shared_projects.fetch(link)
        for raw in (b"<html>", b"[]", b'{"schema": 1, "me": null, "projects": []}'):
            with mock.patch("urllib.request.OpenerDirector.open") as opened:
                opened.return_value.__enter__.return_value.read.return_value = raw
                with self.assertRaisesRegex(shared_projects.SharedError, "couldn't read"):
                    shared_projects.fetch(link)


if __name__ == "__main__":
    unittest.main()
