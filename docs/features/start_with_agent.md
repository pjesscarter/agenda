# Start with Claude or Codex

## What it does

Adds a **Start with agent…** button to each todo's notes. It opens a short
form, already filled in, where you choose:

- **Agent:** Claude, Claude in Terminal, Claude in VS Code, or Codex. Only
  the ones installed on this Mac are listed.
- **Folder:** where the agent should work, taken from the todo or its
  project. If there's none, type one, and Agenda can save it to the project.
- **How to start:** make a plan and wait for your go-ahead, or start right
  away.
- **Instructions:** anything the todo doesn't say.

**Start** opens the agent's own app with the first message written. You read
it there and send it. **Show prompt** shows the exact message beforehand, and
**Copy prompt** lets you paste it into any other agent.

Claude in VS Code takes two clicks: **Open the folder**, then **Open the
chat** once VS Code shows it. The first time, VS Code asks whether to allow
the link. The Claude app asks you to confirm the folder each time.

The message names the todo and tells the agent to read the rest from Agenda,
so connect your agent first, under **Agent tools (MCP)** in Settings. Agenda
itself sends nothing over the internet. Once you press send, the message and
whatever the agent reads go to the company that runs it (Anthropic or
OpenAI).

## How to turn it on

Open **Settings** and switch on **Start with Claude or Codex** under
**Labs**. The choice is shared by every window on this Mac.

## Turning it off

Switch it off in the same place. The button goes away and Agenda is exactly
as it was. Folders and notes you saved stay.

## Agent appendix

- **Setting key:** `start_with_agent` (in `FEATURES`, `features.py`)
- **Kind and default:** `bool`, default `False`
- **Scope:** `board` (stored in the `feature_flags` table)
- **Stage:** `labs`
- **Reading it:** `agendaFeature('start_with_agent')` in `static/index.html`;
  `features.effective_value(conn, 'start_with_agent')` in `main.py`
- **API:** `GET /api/todos/<id>/agent-start` (choices),
  `POST /api/todos/<id>/agent-start/prompt` (the message; opens nothing),
  `POST /api/todos/<id>/agent-start` (opens the app). All are 404 while the
  switch is off.
- **Files touched:** `agent_start.py` (new), `main.py`, `features.py`,
  `static/index.html`, `static/tutorial/tutorial.json`,
  `mac/Agenda/scripts/assemble-app.sh` (bundles `agent_start.py`),
  `tests/test_agent_start.py`, `tests/browser/tutorial_walkthrough.mjs`
- **Data it stores:** nothing new in the database. The last agent, the last
  folder per project and the note checkbox are in `localStorage`, key
  `agenda.agentStart`.
- **Invariants:** the server writes the message and the link, accepts only
  agents in `AGENTS` and folders that exist, and runs macOS `open` with an
  argument list, never a shell. Agenda never sends the message and never
  marks the todo running: the agent does that when it begins.
- **Off test:** `test_start_with_agent_off_unchanged` in
  `tests/test_agent_start.py`
- **Tutorial:** `web:start-with-agent`
