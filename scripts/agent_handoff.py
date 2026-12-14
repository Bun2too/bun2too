#!/usr/bin/env python3
"""Handoffs between the lead agents and the owner, recorded in the shared task queue.

A wait on someone else is never only a line in your own pane: record it, push it, close it
(docs/agents/collaboration.md, "Handoffs"). Records live under the task they belong to in
~/.agent-hub/TASKS.md:

  - NEEDS: <to> from <from> <UTC>: <what>
  - HANDED: <to> <UTC> for <from> (asked <UTC>): <what> -> <result>

Commands:
  agent_handoff.py ask <from> <to> <task> "<what>"   record NEEDS under <task>, then tell <to>
  agent_handoff.py done <me> <task> "<result>"       close your open handoffs on <task>, tell who asked
  agent_handoff.py inbox <me>                        open handoffs to you, and your tasks whose blockers are done
  agent_handoff.py released <me> <task>              after marking <task> [x]: hand each task it unblocks to its owner

People: claude, codex, antigravity (or agy) and owner. The owner has no herdr pane, so a handoff to
the owner is recorded only: say it in your reply as well.
inbox only reads, so it works where the queue is read-only, such as an agent's sandbox. The other
commands write and stop with exit 3 there: post the handoff on the PR or in your reply instead.
Exit codes: 0 done; 1 nothing to do or the task is not in the queue; 2 usage; 3 the queue can't be
written from here; 4 recorded, but a push failed (agent-tell.sh printed why: follow its fallback; the
record stays for the next inbox check).
Environment: AGENT_HUB (default ~/.agent-hub), AGENT_TELL (default agent-tell.sh beside this file).
Standard library only; runs on Python 3.9 and later.
"""

from __future__ import annotations

import contextlib
import datetime
import fcntl
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

PEOPLE = {"claude": "claude", "codex": "codex", "antigravity": "antigravity", "agy": "antigravity", "owner": "owner"}
TITLE = re.compile(r"^- \[( |x)\] \*\*([A-Z][A-Z0-9]*-\d+):")
NEEDS = re.compile(r"^  - NEEDS: (\w+) from (\w+) (\S+): (.*)$")
KEY = re.compile(r"\b[A-Z][A-Z0-9]*-\d+\b")


class Usage(Exception):
    pass


class ReadOnly(Exception):
    pass


@dataclass
class Task:
    key: str
    done: bool
    start: int  # index of the title line
    end: int  # index after the task's last line
    owner: str | None = None
    blockers: set[str] = field(default_factory=set)  # keys named in its BLOCKED notes
    blocked: bool = False


def hub() -> Path:
    return Path(os.environ.get("AGENT_HUB", Path.home() / ".agent-hub"))


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def person(name: str) -> str:
    if name not in PEOPLE:
        raise Usage(f"unknown person {name!r}: use claude, codex, antigravity (agy) or owner")
    return PEOPLE[name]


def parse(lines: list[str]) -> dict[str, Task]:
    tasks: dict[str, Task] = {}
    current: Task | None = None
    for i, line in enumerate(lines):
        title = TITLE.match(line)
        if title or line.startswith("- ") or line.startswith("#"):
            current = None
        if title:
            current = tasks[title.group(2)] = Task(title.group(2), title.group(1) == "x", i, i + 1)
            continue
        if current is None or not line.startswith("  "):
            if line.strip():
                current = None
            continue
        current.end = i + 1
        if line.startswith("  - **Owner:**"):
            words = line.split("**Owner:**", 1)[1].split()
            current.owner = words[0] if words else None
        elif line.startswith("  - BLOCKED:"):
            current.blocked = True
            current.blockers |= set(KEY.findall(line)) - {current.key}
    return tasks


@contextlib.contextmanager
def queue() -> Iterator[list[str]]:
    """The queue's lines, under a lock; whatever the caller leaves in the list is written back atomically."""
    path = hub() / "TASKS.md"
    try:
        lock = open(hub() / ".tasks.lock", "w")
    except OSError as error:
        raise ReadOnly(f"can't write {hub()} from here ({error.strerror})") from None
    with lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        lines = path.read_text(encoding="utf-8").splitlines()
        before = list(lines)
        yield lines
        if lines != before:
            fd, tmp = tempfile.mkstemp(dir=hub(), prefix=".TASKS.", suffix=".md")
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                out.write("\n".join(lines) + "\n")
            os.replace(tmp, path)


def read_queue() -> list[str]:
    """The queue's lines, without the lock: writers replace the file atomically, so a read sees a whole queue."""
    return (hub() / "TASKS.md").read_text(encoding="utf-8").splitlines()


def tell(to: str, message: str) -> bool:
    """Push a message to another agent's pane. The owner has no pane: nothing is pushed."""
    if to == "owner":
        print("recorded for the owner (no pane): say it in your reply too")
        return True
    script = os.environ.get("AGENT_TELL", str(Path(__file__).resolve().with_name("agent-tell.sh")))
    return subprocess.run([script, to, message], check=False).returncode == 0


def ask(frm: str, to: str, key: str, what: str) -> int:
    frm, to = person(frm), person(to)
    if frm == to:
        raise Usage("a handoff goes to someone else")
    what = " ".join(what.split())
    if not what:
        raise Usage("say what you need")
    with queue() as lines:
        task = parse(lines).get(key)
        if task is None:
            print(f"{key} is not in the queue: add its entry first, or anchor the handoff on its ticket", file=sys.stderr)
            return 1
        stamp = now()
        for line in lines[task.start : task.end]:
            match = NEEDS.match(line)
            if match and (match.group(1), match.group(2), match.group(4)) == (to, frm, what):
                stamp = match.group(3)
                print(f"already open since {stamp}: reminding {to}")
                break
        else:
            lines.insert(task.end, f"  - NEEDS: {to} from {frm} {stamp}: {what}")
            print(f"recorded under {key}: NEEDS {to} from {frm}")
    script = "agent_handoff.py"
    message = f'Handoff from {frm} on {key}: {what} (TASKS.md, since {stamp}). When done: {script} done {to} {key} "<result>"'
    return 0 if tell(to, message) else 4


def done(me: str, key: str, result: str) -> int:
    me = person(me)
    result = " ".join(result.split())
    if not result:
        raise Usage("say what you did")
    closed: list[tuple[str, str]] = []
    with queue() as lines:
        task = parse(lines).get(key)
        if task is None:
            print(f"{key} is not in the queue", file=sys.stderr)
            return 1
        stamp = now()
        for i in range(task.start, task.end):
            match = NEEDS.match(lines[i])
            if match and match.group(1) == me:
                frm, asked, what = match.group(2), match.group(3), match.group(4)
                lines[i] = f"  - HANDED: {me} {stamp} for {frm} (asked {asked}): {what} -> {result}"
                closed.append((frm, what))
    if not closed:
        print(f"no open handoff to {me} on {key}", file=sys.stderr)
        return 1
    ok = True
    for frm, what in closed:
        print(f"closed: {what}")
        if frm != me:
            ok = tell(frm, f"{me} finished your handoff on {key}: {what} -> {result}") and ok
    return 0 if ok else 4


def inbox(me: str) -> int:
    me = person(me)
    lines = read_queue()
    tasks = parse(lines)
    waiting = []
    for task in tasks.values():
        for line in lines[task.start : task.end]:
            match = NEEDS.match(line)
            if match and match.group(1) == me:
                waiting.append((match.group(3), task.key, match.group(2), match.group(4)))
    ready = [
        task
        for task in tasks.values()
        if not task.done and task.owner == me and task.blocked and unblocked(task, tasks)
    ]
    for stamp, key, frm, what in sorted(waiting):
        print(f"NEEDS {key} from {frm} since {stamp}: {what}")
    for task in ready:
        print(f"UNBLOCKED {task.key}: {', '.join(sorted(task.blockers))} done; update its BLOCKED note and start it")
    if not waiting and not ready:
        print(f"nothing waiting on {me}")
    return 0


def unblocked(task: Task, tasks: dict[str, Task]) -> bool:
    """Every key its BLOCKED notes name is a done task in this queue. A note naming no task, or a
    ticket kept outside the queue, never counts: only a person can clear that."""
    return bool(task.blockers) and all(key in tasks and tasks[key].done for key in task.blockers)


def released(me: str, key: str) -> int:
    me = person(me)
    tasks = parse(read_queue())
    finished = tasks.get(key)
    if finished is None or not finished.done:
        print(f"{key} is not a done task in the queue: mark it [x] first", file=sys.stderr)
        return 1
    status = 0
    for task in tasks.values():
        if task.done or key not in task.blockers:
            continue
        if not unblocked(task, tasks):
            waiting = sorted(k for k in task.blockers if k not in tasks or not tasks[k].done)
            print(f"{task.key} still waits on {', '.join(waiting)}")
            continue
        owner = person(task.owner) if task.owner in PEOPLE else "owner"
        if owner == me:
            print(f"{task.key} is yours and unblocked: update its BLOCKED note and start it")
            continue
        what = f"{key} is done, so nothing in the queue blocks {task.key} now: update its BLOCKED note and start it"
        status = max(status, ask(me, owner, task.key, what))
    return status


COMMANDS = {"ask": (ask, 4), "done": (done, 3), "inbox": (inbox, 1), "released": (released, 2)}


def main(argv: list[str]) -> int:
    try:
        if not argv or argv[0] not in COMMANDS or len(argv) - 1 != COMMANDS[argv[0]][1]:
            raise Usage("usage: see the top of scripts/agent_handoff.py")
        command, _ = COMMANDS[argv[0]]
        return int(command(*argv[1:]))
    except Usage as error:
        print(f"agent_handoff: {error}", file=sys.stderr)
        return 2
    except ReadOnly as error:
        print(f"agent_handoff: {error}. Nothing recorded: post it on the PR or in your reply.", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
