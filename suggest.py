"""Suggested instructions for Start with agent (Labs switch suggest_instructions).

Asks a small model in Ollama, on this Mac, for a sentence or two the user
might want to tell the agent. It only drafts: static/index.html shows the
text in grey, and it counts only once the user accepts it.

Talks to 127.0.0.1 and nowhere else. http.client follows no redirects and
reads no proxy settings, and models Ollama runs in its cloud are left out.
"""
from __future__ import annotations

import http.client
import json
import os
import re
from pathlib import Path
from typing import Any, Optional

HOST, PORT = "127.0.0.1", 11434
PREFERRED = "gemma4:e4b"
MAX_TYPED = 1000
MAX_LENGTH = 300
MAX_FILES = 20
MAX_SCANNED = 2000
SKIP_FOLDERS = {"node_modules", "__pycache__", "venv", "build", "dist", "renv"}
FILE_NAME = re.compile(r"(?<![\w@/.:-])[\w~./-]*[A-Za-z_]\w*\.[A-Za-z][A-Za-z0-9]{0,5}\b(?!\.\w)")
COMMON = {w[:5] for w in ("data", "file", "files", "with", "from", "this", "that", "into", "full", "code", "note", "notes",
                         "test", "tests", "final", "draft", "paper", "check", "update", "review")}
SAYS_NOTHING = {w[:5] for w in (
    "start", "begin", "work", "produce", "create", "make", "complete", "finish", "finished", "provide", "deliver", "task",
    "project", "version", "updated", "revised", "resulting", "results", "output", "document", "report", "current",
    "existing", "then", "using", "based")}
NOT_FILES = {"e.g", "i.e", "a.m", "p.m", "u.s", "u.k", "ph.d"}

SYSTEM = (
    "You help someone write a short instruction to a coding or research assistant about one task on their "
    "to-do list. Write as that person, speaking to the assistant: one or two plain sentences, at most 40 "
    "words, saying where to start and what to produce. Use only the facts given. Don't invent requirements, "
    "deadlines, people or files, don't ask questions, and don't repeat the task's title. Name a file only if "
    "it's in the list and clearly belongs to this task. Reply with the instruction alone.")


class Unavailable(Exception):
    """Ollama isn't running, is too slow, or gave no usable answer."""


def _ask(method: str, path: str, body: Optional[dict[str, Any]] = None, timeout: float = 3) -> dict[str, Any]:
    conn = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    try:
        conn.request(method, path, json.dumps(body) if body is not None else None,
                     {"Content-Type": "application/json"})
        response = conn.getresponse()
        raw = response.read(4_000_000)
        if response.status != 200:
            raise Unavailable(f"Ollama answered {response.status}")
        answer = json.loads(raw)
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise Unavailable(str(error)) from error
    if not isinstance(answer, dict):
        raise Unavailable("unexpected answer from Ollama")
    return answer


def models() -> list[str]:
    """Installed models that run on this Mac, smallest first. Empty without Ollama."""
    try:
        listed = _ask("GET", "/api/tags").get("models")
    except Unavailable:
        return []
    found = []
    for m in listed if isinstance(listed, list) else []:
        name = m.get("name") if isinstance(m, dict) else None
        if not isinstance(name, str) or m.get("remote_host") or m.get("remote_model") or name.endswith("cloud"):
            continue
        if "completion" not in (m.get("capabilities") or ["completion"]):
            continue
        found.append((m.get("size") or 0, name))
    return [name for _, name in sorted(found)]


def default_model(installed: list[str]) -> Optional[str]:
    return PREFERRED if PREFERRED in installed else installed[0] if installed else None


def file_names(folder: Optional[Path]) -> list[str]:
    """Names in the folder and one level down. Never opens a file."""
    if folder is None:
        return []
    names: list[str] = []
    seen = 0

    def scan(where: Path, prefix: str) -> list[os.DirEntry]:
        nonlocal seen
        inner = []
        try:
            with os.scandir(where) as entries:
                for entry in entries:
                    seen += 1
                    if seen > MAX_SCANNED:
                        break
                    if entry.name.startswith(".") or entry.name in SKIP_FOLDERS:
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        inner.append(entry)
                    else:
                        names.append(prefix + entry.name)
        except OSError:
            pass
        return sorted(inner, key=lambda e: e.name)

    for sub in scan(folder, ""):
        scan(Path(sub.path), sub.name + "/")
    return sorted(names, key=lambda n: (n.count("/"), n.lower()))


def _words(text: str) -> set[str]:
    split = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return {w.lower()[:5] for w in re.findall(r"[^\W\d_]{4,}", split)} - COMMON


def related_files(names: list[str], about: str) -> list[str]:
    """The files that share a word with the todo. Given every name, small
    models start from whichever one comes first."""
    words, spoken = _words(about), about.lower()
    return [n for n in names if n.rsplit("/", 1)[-1].lower() in spoken
            or words & _words(n.rsplit("/", 1)[-1].rsplit(".", 1)[0])][:MAX_FILES]


def _only_restates(text: str, todo: dict[str, Any], project: dict[str, Any]) -> bool:
    """True when a draft adds nothing to the title, which the agent gets anyway."""
    return not (_words(text) - _words(todo["text"]) - _words(project["name"]) - SAYS_NOTHING)


def _about(todo: dict[str, Any]) -> str:
    notes = [n.get("text", "") if isinstance(n, dict) else str(n) for n in (todo.get("notes") or [])[:3]]
    return "\n".join([todo["text"], todo.get("brief") or "", *notes])


def _facts(todo: dict[str, Any], project: dict[str, Any], nearby: list[str], files: list[str]) -> str:
    lines = [f'Task: {todo["text"][:400]}', f'Project: {project["name"][:200]}']
    for goal in (project.get("northstars") or [])[:3]:
        lines.append(f"Project goal: {str(goal)[:300]}")
    if todo.get("brief"):
        lines.append(f'Brief: {todo["brief"][:600]}')
    for note in (todo.get("notes") or [])[:3]:
        text = note.get("text", "") if isinstance(note, dict) else str(note)
        lines.append(f"Note on the task: {text[:500]}")
    if nearby:
        lines.append("Other tasks in the project, for context only: " + "; ".join(t[:100] for t in nearby[:8]))
    if files:
        lines.append("Files that may belong to the task: " + ", ".join(files))
    return "\n".join(lines)


def _drop_invented_files(text: str, known: str) -> str:
    """Leave out every sentence that names a file nobody mentioned."""
    known = known.lower()
    kept = []
    for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'])", text):
        named = [n for n in FILE_NAME.findall(sentence) if n.lower() not in NOT_FILES]
        if all(re.search(rf"(?<![\w-]){re.escape(n.lower())}(?![\w-])", known) for n in named):
            kept.append(sentence)
    return " ".join(kept)


def clean(answer: Any, *, typed: str, known: str) -> str:
    text = re.sub(r"<think>.*?(</think>|$)", "", answer if isinstance(answer, str) else "", flags=re.S)
    text = " ".join(text.split()).strip("\"“”`* ")
    space = " " if typed and not typed[-1].isspace() and text[:1] not in ",.;:!?)" else ""
    if typed:
        flat = " ".join(typed.split())
        if text.lower().startswith(flat.lower()):
            rest = text[len(flat):]
            if not rest[:1].isspace():
                space = ""  # the typed text stopped inside a word
            text = rest.strip()
        elif text.lower().split()[:2] == flat.lower().split()[:2]:
            return ""  # started the sentence over in other words
    text = _drop_invented_files(text, known + "\n" + typed)
    if len(text) > MAX_LENGTH:
        cut = text[:MAX_LENGTH]
        text = cut[:cut.rfind(". ") + 1] if ". " in cut else ""
    return space + text if text else ""


def suggest(model: str, todo: dict[str, Any], project: dict[str, Any], nearby: list[str],
            folder: Optional[Path], typed: str = "") -> str:
    """A draft instruction, or the rest of the sentence the user is typing.
    Empty when the model has nothing usable to say."""
    files = related_files(file_names(folder), _about(todo))
    facts = _facts(todo, project, nearby, files)
    ask = facts + "\n\nInstruction:"
    if typed.strip():
        ask = (facts + f"\n\nThe person has typed this much of the instruction:\n{typed}\n\n"
               "Write the whole instruction: their exact words first, then finish it in at most 20 more words.")
    answer = _ask("POST", "/api/generate", {
        "model": model, "system": SYSTEM, "prompt": ask, "stream": False, "think": False,
        "options": {"temperature": 0.2, "num_predict": 120 + len(typed) // 3, "num_ctx": 8192},
    }, timeout=30)
    text = clean(answer.get("response"), typed=typed, known=facts)
    return "" if not typed.strip() and _only_restates(text, todo, project) else text
