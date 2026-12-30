# Context Kit

Shared memory for your AI agents, whether you work alone or in a team.

![The context map for a fictional company: 60 records and 193 connections across sales, marketing and product](docs/map.jpg)

Every new agent chat starts from zero. It does not know what sales promised, what is shipping this week, or where you left a project last month. So you paste the background in again, and in a team, two agents give two answers.

Context Kit gives them one memory. It brings the records from the tools you already use, such as your CRM, issue tracker, docs, email and calls, into one place on your computer and connects them. Your agents check it before a task and save what they learn. You see the same records on a map.

```text
CRM, issues, docs, email, calls, files
                  |
     Context Kit on your computer  <--->  your agents
                  |
        your screen in the browser
```

## Two ways to run it

| | Good for | Start |
|---|---|---|
| **The live hub** | Several agents that share one memory and split the work | `python3 hub.py demo` |
| **Your own agent sets it up** | One person, who wants an agent to do the reading | [Set up with your agent](#set-up-with-your-agent) |

Both need Python 3.10 or newer and nothing else, and keep everything in the `private` folder on the computer that runs them. When an agent asks something, the records it gets back go to that agent's AI provider.

## The live hub

One program that all your agents connect to. Try it with a fictional company:

```bash
python3 hub.py demo
```

Then start your own:

1. Run `python3 hub.py up`. Your browser opens. Enter your company name and keep the suggested levels.
2. Make a folder for exports with one folder in it for each tool, such as `exports/hubspot`. Under Settings, Add a source, paste its full path. Changes to the files are read by themselves.
3. Under Records, search as Team and restrict what Team should not see. The first sorting is a guess.
4. Under Settings, Connect an agent, pick a level and paste the line you get into your agent.

What the program enforces, whatever an agent does:

- **Each agent has its own key** and gets answers only from records at its level.
- **A saved fact needs exact words from a record.**
- **A task goes to one agent.** If that agent disappears, another gets it, and a late result is refused.

It has been measured with 50,000 records and 100 scripted agents on one Mac. It has not been tried between two computers or behind HTTPS yet. [docs/hub.md](docs/hub.md) has the numbers, the limits and the rest.

## What an agent gets

At the start of a task the agent asks what is known about it. From "Draft the security page for marketing", in one of the example companies, it learns:

- Lea already has a brief for that page, due on 24 December.
- The draft article says logs never hold task titles. That is not true until an engineering fix ships, and the fix is still in review.
- Ines is on that fix. Sprigline is the customer waiting for it.
- Which of this a person has checked, and which nobody has.

None of that was in the request. The fix is in the issue tracker, the article is in the CMS and the customer is in the CRM. The agent found it because the records are connected.

- **It connects what nobody linked.** A customer says "the alert came 14 minutes late". The ticket that fixes it never names the customer. The agent gets both, with the two quotes side by side, marked as probably related.
- **It works across the team.** Agents see who is already on something before they start it again.
- **What one agent learns, the others can use.** It saves a decision or a customer answer, and a person can check it.
- **Answers can be checked.** Records come with an id, dates and a link to the original where there is one, and agents are told to say when nobody has verified them.
- **Old data says so.** A bold line such as **OLD DATA - Last Updated 07/05/26** appears on records that are out of date.
- **It says when it does not know.** If nothing matches, the agent is told so and asked to check with a person.

**See it first.** `python3 hub.py demo` starts the hub with a fictional company. Or download the folder and open [MakeHuman demo.html](MakeHuman%20demo.html) for the map or [MakeHuman workspace.html](MakeHuman%20workspace.html) for daily work. Both run offline. They show a fictional company with a task board, issues, a CRM, a website and customer calls. MakeHuman and its product, Compass, are invented and have no link to the MakeHuman 3D character project. It is a sample of the result, not something to install. To see what an agent gets, run `python3 briefs.py --demo --start "Draft the security page for marketing"`.

## Set up with your agent

Give this to an agent that can run commands, such as Claude Code, Codex or Cursor:

> Set up Context Kit for me. Clone https://github.com/musharrafff/context-kit, run `python3 kit.py next` in it, and do what it says.

That is the whole setup. The agent asks what your company is called, which tools it may read, and what only a few people may see. It reads them, shows you a summary, and adds the records after you agree. Then it tries the result on something you are working on, and offers to connect your agent so it checks the context before every task.

It needs Python 3.10 or newer and nothing else. No account and no server. Everything stays in the `private` folder on your computer.

What it runs, if you prefer to do it yourself:

| Command | What it does |
|---|---|
| `python3 kit.py init "Company name"` | Creates your private folder |
| `python3 kit.py add FILES` | Reads exports or API results from any tool, works out what each one is, and shows a summary. JSON, JSON Lines, CSV, Markdown, HTML and text all work, with any field names |
| `python3 kit.py add --approve` | Adds them and builds the map |
| `python3 kit.py ask "Prepare the Oak renewal"` | Tells an agent what the company knows about a task |
| `python3 kit.py find "words"` | Searches everything, with the passage that matches. `--system gmail` keeps to one tool, `--status Applied` to one status, and `--page 2` shows more |
| `python3 kit.py open KEY` | Shows one record in full |
| `python3 kit.py add --leave-out "Title"` | Takes a record out and keeps it out |
| `python3 kit.py add --open-name "Name"` | Says a project name is no secret, when a restricted record made the kit treat it as one |
| `python3 kit.py next` | Says what to do next, at any point |

**What you get is a snapshot.** It does not change until your tools are read again. Ask your agent to do that when you need it, or let it set up a daily refresh, which it offers at the end. Reading the same records again updates them.

Put each tool in a folder with its name, such as `linear/issues.json`. Whatever looks like it belongs to leadership, HR or legal is kept from the Team copy until you say otherwise. A document that names the only people who may read it is pointed out, so you can leave it out. These are good guesses, not a guarantee: read the summary before you say yes.

`python3 kit.py auto on` rereads your files every 6 hours. [Running it for a team](docs/operations.md) and the [reference](docs/reference.md) cover the rest.

## Install by hand

The same setup without an agent, for trying it with a few files.

Mac or Linux:

    curl -fsSL https://raw.githubusercontent.com/musharrafff/context-kit/main/install.sh | sh

Windows PowerShell:

    irm https://raw.githubusercontent.com/musharrafff/context-kit/main/install.ps1 | iex

Prefer not to pipe a script? Choose **Code**, then **Download ZIP**, unpack it and double-click **Start.command** or **Start.bat**. Run the same command later to upgrade. It never touches your private folder.

Setup asks for your company name, opens a folder for your files and shows a preview on your computer. Nothing is uploaded unless you approve it.

## Who can see what

There are three levels to start with: Everyone, Team and Leadership. You can rename them or add more. What looks like it belongs to leadership, HR or legal starts at the top level. That is a guess, so check it.

- **In the hub**, each agent's key has a level, and every answer is worked out only from records at that level.
- **Without the hub**, `python3 kit.py share` makes one folder per level, each with its own map. Topics and counts are worked out again from what that level may see. You decide who gets which folder.
- **Passwords and keys stay out.** The ones it recognizes are removed from every record before saving. No filter recognizes everything, so replace any secret that was pasted into a tool.

## The map

Four views of the same records: **Sphere**, **Flow**, **Chord** and **Mind map**. The tabs below show it the way each team or a reviewer uses it. Press **/** to search in plain words, **L** for a list, **Z** to focus on one record. Every connection says why it exists.

## More

- [The live hub](docs/hub.md): sources, agents, size and limits
- [Agents](docs/agents.md): connect an agent without the hub, what each tool does, sharing findings
- [Reference](docs/reference.md): inputs, commands, tuning, map controls, recovery
- [Running it for a team](docs/operations.md): custom teams and stages, departments, CSV columns, release checklist
- [Put the context in Notion](docs/notion.md): optional, for a team that works there
- [Example answers](EXAMPLES.md) and [product requirements](docs/PRD.md)

If something looks wrong, run `python3 kit.py doctor`, or `python3 hub.py check` for the hub. Both explain each problem in plain language.

Built around the ideas in Notion's [A New Shape for Work](https://www.notion.com/a-new-shape-for-work). Independent and open source under the [MIT License](LICENSE).
