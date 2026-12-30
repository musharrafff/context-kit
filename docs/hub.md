# The live hub

One program that gives all your agents the same memory, checked on every call. It needs Python 3.10 or newer and nothing else.

```text
Files, any JSON API, or a push from an agent
                  |
         records, with levels
                  |
   python3 hub.py  <--->  your agents (MCP, one key each)
                  |
          your screen in the browser
```

## Try it

```bash
python3 hub.py demo
```

A fictional company opens in your browser, with 551 records from nine tools. You can also double-click `Hub.command` on a Mac or `Hub.bat` on Windows. `demo --fresh` starts it over.

## Use it for your company

```bash
python3 hub.py up
```

The page asks for a name, your levels and a colour. Then connect a source under Settings:

| Source | What it does |
|---|---|
| A folder | One folder per tool, such as `linear/issues.json`. JSON, JSON Lines, CSV, Markdown, HTML and text. Read again within two seconds of a change |
| An address that answers with JSON | Read every few minutes. Follows the next page the way GitHub gives it |
| A push | `POST /push/TOOL` with a list of records and the key of an agent that may add records |
| An agent | One that is connected to your tools can hand records over with `add_records` |

A key for an address never goes in the settings. Set an environment variable and write `Bearer $LINEAR_KEY`.

If a source suddenly misses more than half of its records, nothing is taken out and the screen says so.

## Connect an agent

Settings, Connect an agent, or:

```bash
python3 hub.py agent add "Ava's Claude" --level Team
```

You get a line to paste for Claude Code, Cursor, VS Code and others. The key is shown once. Remove the agent and its key stops at once.

| Tool | For |
|---|---|
| `start_work` | What is known about a task, and who else is on it |
| `search`, `read` | Finding and reading records |
| `query` | One read-only SELECT, to list, count or compare |
| `remember` | Saving a fact, with the exact words that show it |
| `add_tasks`, `claim_task`, `finish_task` | Splitting work without doing it twice |
| `whats_new` | What changed since last time |

## What the program enforces

These do not depend on an agent following instructions.

- **Levels.** Every answer is worked out from records the agent may see. SQL runs on a copy that holds nothing else.
- **Facts.** The quote has to be in the record. Only those who may read every source see the fact. When a source changes so that the quote is gone, the fact says so.
- **Tasks.** One agent holds a task, for a limited time. A late result is refused. After four failed tries a person has to look.
- **Secrets.** Passwords and keys it recognises are left out when records are read. It knows common shapes, not every one.
- **The log.** It can be added to, not edited.

Levels for new records are a good guess: what looks like it belongs to leadership, HR or legal starts at the top level. Check them under Records. Restricting one works from the next question on.

## Make it yours

Name, colour, house rules for agents and how long an agent may hold a task are under Settings. Everything is also in `private/hub.json`. Record types, field names and levels are in `private/settings.json`, as [reference.md](reference.md) describes.

`agent_model` and `agent_budget` in `hub.json` set the model and the most one agent started from the screen may cost, in dollars.

## Running it for a team

It listens on your computer only. To let others connect, run it on a machine that stays on, with `--host 0.0.0.0`, behind something that adds HTTPS. Keys travel with every call, so do not skip that. Back up the `private` folder while the program is stopped.

`python3 hub.py check` says whether the database is intact, levels hold and sources are read.

## Size

Measured on one Mac with fictional records and three levels. The 100 agents ran as scripts, each calling every 5 to 15 seconds while records kept changing.

| | 8,000 records | 50,000 records |
|---|---|---|
| First import | 5 s | 36 s |
| Ready after a restart | 7 s | 46 s |
| A search, a read or a query | under 0.02 s | under 0.05 s |
| `start_work` | 0.01 to 0.3 s | 0.07 to 0.3 s, up to 2 s the first time for the busiest customer |
| With 100 agents, 95% of `start_work` calls | not measured at this pace | under 2.4 s |
| A change, until another agent finds it | 0.5 to 1 s | 6 to 11 s |
| Closing off a record | 0.6 s | 1.3 s |
| Memory | 0.4 GB | 2 to 2.4 GB |

Agents that call every second or two are fine at 8,000 records. At 50,000 they wait: half of the `start_work` calls took over a second and a few took 20.

## Limits

- One program on one machine. If that machine is off, agents have no memory until it is back. It keeps everything and starts again where it was.
- Every record is held in memory. Beyond 50,000 records it has not been tried.
- It has been tried over a network address on one computer, not between two computers or behind HTTPS.
- Agents from other tools connect through the same standard, MCP. Claude Code is the one it was tried with.
- `Run a Claude agent` needs Claude Code on the same computer and uses its account.
