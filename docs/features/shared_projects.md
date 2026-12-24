# Shared projects

## What it does

Shows the projects your group shares beside your own, each as a card marked
**Shared** with its members. Todos you're responsible for, and ones nobody
has taken, are in the card's main list. Other people's are under **Others…**,
with their name. Click a todo to read its notes and see who wrote them.

The shared projects live in one extra Agenda that your group runs on a
computer that's always on, and reaches over Tailscale. You only see projects
you're a member of.

This is an early version to try the idea. You can look at shared projects but
not change them, and nothing on your board is sent anywhere. Your Agenda asks
the group's Agenda for changes every 15 seconds. If it can't be reached, the
cards stay and say so.

## How to turn it on

Open **Settings › Labs** and switch on **Shared projects**. A **Shared
projects** section appears in Settings: paste the code you were given and
click **Connect**. The switch is for the whole board on this Mac.

A shared card starts in your first row. To move it, click the button at the
top of the card and choose a row. It moves only for you.

## Turning it off

Switch it off in the same place. The cards go away and your Agenda stops
asking the group's Agenda for anything. Your connection is kept, so the cards
come back if you switch it on again. **Disconnect** forgets the connection and
the shared projects.

## Agent appendix

- **Setting key:** `shared_projects` (in `FEATURES`, `features.py`)
- **Kind and default:** `bool`, default `False`
- **Scope:** `board`. **Stage:** `labs`
- **Reading it:** `agendaFeature('shared_projects')` in `static/index.html`;
  `features.effective_value(conn, 'shared_projects')` on the server
- **Status:** a prototype to agree the design with. Not built: editing,
  adding notes, sharing a project from a board, choosing members on screen,
  the iPhone, and storing the key in the Keychain.
- **Try it:** `scripts/shared-demo.sh` runs a shared server and two people's
  boards on this Mac, with example data and without Tailscale.
- **Two roles:** the *shared server* is an ordinary Agenda with the switch
  on, a Tailscale name saved, and one code per person (`POST
  /api/shared/people`; no screen for it yet). A *member's* Agenda connects
  with that code. People aren't paired devices: a paired device is the
  owner's own phone and reaches the whole board.
- **API, shared server:** `GET /api/shared/projects` (on
  `remote_devices.MEMBER_ROUTES`; 403 without a member's key) →
  `{schema, me, projects}`; `PUT /api/shared/members/{project_id}
  {"person_ids": […]}` sets a project's members; `GET`/`POST
  /api/shared/people` and `DELETE /api/shared/people/{id}` list, add and
  remove people (all local only).
- **API, member (all local only):** `GET /api/shared/board`, `PUT
  /api/shared/connection {"code"}`, `DELETE /api/shared/connection`, `PUT
  /api/shared/rows/{stable_id} {"row"}`. All are 404 with the switch off.
- **Network request:** while the switch is on and connected, `GET
  https://<the server's ts.net name>/api/shared/projects` every
  `POLL_SECONDS`, with the member's key and nothing from the board. Only
  https to a ts.net name; redirects aren't followed.
- **What a member is sent:** a todo's title, owner, deadline, effort, status,
  place and notes; a project's name, northstars, notes and members. Never
  paths, briefs, flags, planned days, rows, AI usage or meetings.
- **Files touched:** `shared_projects.py`, `static/shared_projects.js`,
  `static/index.html`, `main.py`, `db.py`, `remote_devices.py`,
  `features.py`, `mac/Agenda/scripts/assemble-app.sh`,
  `scripts/shared-demo.sh`, `scripts/shared_demo.py`,
  `tests/test_shared_projects.py`
- **Data it stores:** `shared_people` (key hashes only) and `shared_members`
  (shared server) and `shared_state`
  (member: the connection with its key, the last answer, chosen rows).
  None is part of iCloud sync. The key is in the database, and so in its
  backups; a finished version should use the Keychain.
- **Invariants:** a member is never told about a project they aren't in, and
  their key opens no route but `GET /api/shared/projects`. An older Agenda
  opening the same database refuses their key. Text from the server is shown only as text. The key never reaches the
  page. With the switch off, nothing is asked, shown or answered.
- **Off test:** `test_shared_projects_off_unchanged` in
  `tests/test_shared_projects.py`
- **Tutorial:** none: A prototype to agree the design with; it needs a second Agenda to show anything.
