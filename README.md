# Context Kit

Shared memory for your AI agents, whether you work alone or in a team.

![The context map for a fictional company: 60 records and 193 connections across sales, marketing and product](docs/map.jpg)

Every new agent chat starts from zero. It does not know what sales promised, what is shipping this week, or where you left a project last month. So you paste the background in again, and in a team, two agents give two answers.

Context Kit gives them one memory. Your agent reads the tools you already use, such as Notion, Google Drive, email, Linear or Jira, your CRM and your calls, and connects the records in one place on your computer. Your agents can check it before they start a task, and you can see the same records on a map. A team can also put it in Notion, so everyone's agent reads from there.

```text
Notion, Drive, email, Linear, CRM, calls, files
                    |
        your agent reads them, you approve
                    |
      Context Kit on your computer  <---  your agents
                    |
       optional, for a team: a page in Notion
         for each access level, with the map
```

## Two ways to run it

| | Good for | Start |
|---|---|---|
| **The live hub** | Several agents, or records that stay current by themselves | `python3 hub.py demo` |
| **Your own agent sets it up** | One person, or a team that wants the context in Notion | [Set up with your agent](#set-up-with-your-agent) |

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

## Set up with your agent

Give this to an agent that can run commands, such as Claude Code, Codex or Cursor:

> Set up Context Kit for me. Clone https://github.com/musharrafff/context-kit, run `python3 kit.py next` in it, and do what it says.

That is the whole setup. The agent asks what your company is called, which tools it may read, and what only a few people may see. It reads them, shows you a summary, and adds the records after you agree. Then it tries the result on something you are working on, and offers to connect your agent so it checks the context before every task.

It needs Python 3.10 or newer and nothing else. No account, no server, no Notion. Everything stays in the `private` folder on your computer.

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

**For a team**, you can put the same context on a page in your Notion, so nobody installs anything. The rest of this page describes that.

Your boards stay exactly as they are. Context Kit adds a page with a database and the map beside them, one for each access level you need. Notion's own sharing decides who opens which.

## What an agent gets

At the start of a task the agent opens the context page in Notion, searches for what the task is about and follows the connections. From "Draft the security page for marketing", in the example company, it learns:

- Lea already has a brief for that page, due on 24 December.
- The draft article says logs never hold task titles. That is not true until an engineering fix ships, and the fix is still in review.
- Ines is on that fix. Sprigline is the customer waiting for it.
- Which of this a person has checked, and which nobody has.

None of that was in the request. The fix is in Linear, the article is in the CMS and the customer is in HubSpot. The agent found it because the records are connected.

- **It connects what nobody linked.** A customer says "the alert came 14 minutes late". The ticket that fixes it never names the customer. The agent gets both, with the two quotes side by side, marked as probably related.
- **It works across the team.** Agents see who is already on something before they start it again.
- **What one agent learns, the others can use.** It can hand back a decision or a customer answer. It adds a row marked Review, which every agent can find and a person can check.
- **Answers can be checked.** Each fact has an id, a date and a link to the original, and agents are told to say when nobody has verified it.
- **Old data says so.** A bold line such as **OLD DATA - Last Updated 07/05/26** appears on old records, on a map that stopped updating and on a tool nobody has read lately.
- **It says when it does not know.** If nothing matches, the agent is told so and asked to check with a person.
- **Each agent sees only what its person may see.** It reads through that person's own Notion access. Restricted records go on a separate page.

## What the map is for

The map is on the context page in Notion, so there is no file to send around and nothing to install. Each published update replaces it. It shows people the same records and connections their agents use. Click any record to open it in Notion, or its original in the tool it came from. Open the map to see what your agents know, why two things are linked, and what is missing or wrong. Fix it once and every agent has the correction. **Copy for agent** on any record gives your own agent everything around it.

The context page in Notion also shows people today's work, open deals and missing evidence.

## Ask for a job

Beside the context there is a Requests board. Add a row, choose Call prep and the customer, and set Status to To do. A shared agent reads the records, writes a brief of under 350 words in that row, links every fact and sets Ready for review. You set Done, or write feedback and send it back.

The instructions it follows are pages in Notion, with versions, test calls and a blank template for the next job. Anyone can ask without knowing how the job is done, and one person improves it for everyone. Switch it on once in Notion AI, Claude or ChatGPT. See [docs/agents.md](docs/agents.md#a-shared-agent-for-the-requests-board).

**See an example first.** Download the folder and open [MakeHuman demo.html](MakeHuman%20demo.html) for the map or [MakeHuman workspace.html](MakeHuman%20workspace.html) for daily work. Both run offline. They show a fictional company with a Notion task board, Linear, HubSpot, a website CMS and customer calls. MakeHuman and its product, Compass, are invented and have no link to the MakeHuman 3D character project. It is a sample of the result, not something to install. To see what an agent gets, run `python3 briefs.py --demo --start "Draft the security page for marketing"`.

## Build it around your Notion

Start as above. When you want the context in Notion for the whole team, with your own record types, stages and scheduled updates, give this to the agent:

> Read ADAPT.md in [this repository] and build the same thing for [company], around the tools we already use. You may look at [Notion, Linear, HubSpot, ...]. Show me your plan before you read any records.

What happens next:

1. **It studies your setup.** Databases, fields, pipelines, the words you use, and which tool owns which fact.
2. **It shows you a plan.** Which tools and boards it wants to read, how they map, and who could see what. Nothing is read in bulk until you approve that scope.
3. **It builds your version.** Your record types, teams, stages and topics, on your map, with links back to the originals.
4. **It adds a context page to your Notion.** Your boards stay the place where work happens.
5. **It puts one shared job on a board.** Anyone adds a request for a call brief, a shared agent drafts it from the context, and a person checks it. One person switches that agent on.
6. **Everyone's agent sets itself up.** The admin shares the page with a Notion group and sends one message. Each person connects Notion to the agent they already use and pastes the message. The agent asks what they want help with, saves the rule it needs, and offers a copy of the map on their computer that it keeps up to date.
7. **It schedules the upkeep** on an admin's computer. A daily job reads what changed, another looks for connections across teams, and a weekly one proposes improvements.

The full brief is in [ADAPT.md](ADAPT.md). The daily and weekly prompts are in [agents/jobs](agents/jobs).

You approve the scope, type any secrets yourself, and confirm new connections. A person does those, never the agent.

## Install by hand

For a small team without an existing setup, or to try it with a few files. Needs Python 3.10 or newer and nothing else.

Mac or Linux:

    curl -fsSL https://raw.githubusercontent.com/musharrafff/context-kit/main/install.sh | sh

Windows PowerShell:

    irm https://raw.githubusercontent.com/musharrafff/context-kit/main/install.ps1 | iex

Prefer not to pipe a script? Choose **Code**, then **Download ZIP**, unpack it and double-click **Start.command** or **Start.bat**. Run the same command later to upgrade. It never touches your private folder.

Setup asks for your company name, opens a folder for your files, shows a preview on your computer and then offers to connect Notion. Nothing is uploaded until you approve it.

## How it stays up to date

Two parts work together. The engine runs on its own once you turn it on with `python3 kit.py auto on`. It runs on the computer of whoever is the admin, such as a founder or team lead, using the system's scheduler, so no window has to stay open. Only one computer should run it. To hand it over, see [Running it for a team](docs/operations.md). Your agent covers the tools that need a connector.

| When | What happens |
|---|---|
| Every 6 hours | Rereads your Notion boards and files, then rebuilds the map, workspace, Obsidian vault and the copy for each access level. |
| Every day, your agent | Reads new calls, issues, deals and pages since its last run, then updates Notion and the map. |
| Every day, your agent | Looks for connections between teams that no keyword would find, and proposes up to five. |
| Every week, your agent | Checks how well the setup fits the business and proposes changes to you. |
| Every 24 hours | Looks for connections, conflicts and gaps. They appear as Suggested until a person confirms or dismisses them. |
| Any time | Click **Update now** on the live page, or double-click **Update.command** or **Update.bat**. |

If the computer was asleep, it catches up within an hour of waking. Two choices are yours:

- **Writing to Notion.** Your own boards are only ever read. `python3 kit.py auto on --publish` lets each scheduled update write to the context page and replace its map. Without it, Notion changes only when you run `python3 kit.py sync --apply`.
- **Letting records in without review.** New records from your agent wait for a person. `python3 kit.py auto on --trust linear,hubspot` lets those tools in directly.

`python3 kit.py stack` shows every connected tool and whether it is up to date. Turn everything off with `python3 kit.py auto off`.

## Who can see what

There are three levels to start with: Everyone, Team and Leadership. Rename them or add more in private/settings.json. New records start at Team.

1. **Set a record's level.** Put files in an inbox folder named after the level, write `Access: Leadership` near the top of a note, use the Access column in Notion, or add a rule such as "anything that mentions pricing exceptions is Leadership". If two disagree, the stricter one wins.
2. **Build the copies.** `python3 kit.py share` makes one folder per level with its own map, workspace, vault and agent access. Topics, briefs and counts are worked out again from what that level may see, so they do not hint at anything above it.
3. **Connect Notion per level.** `python3 kit.py sync --apply --level Team` makes a separate Notion page for that level, with its own database and map. Work done there flows back to the full workspace.
4. **Keep the list of people.** `python3 kit.py access "kim@example.com" --level Team` records who has what and prints a checklist of folders and pages to share.
5. **Share with groups, not people.** Make one Notion group per level and share each page with its group, or put it in a teamspace that has the same members. A new hire joins the group and has the right page. Someone who leaves loses it.

**Departments, if you need them.** Levels stack, so Leadership sees all of Team. If HR and Sales must not see each other's records, add departments. Your agent can ask for one, but only you can add it, by typing its name in your own terminal with `python3 kit.py departments --approve`. Each department gets its own copy and Notion page with Team's records plus its own. You decide whether Leadership sees them too. Leave this out and nothing changes.

**Passwords and keys stay out.** The kit removes the ones it recognizes from every record before saving it, keeps the rest, and tells the admin which record to clean up. Agents may not add them. If someone needs one, share it yourself in a password manager. No filter recognizes everything, so replace any secret that was pasted into a tool.

**Records never open up on their own.** Reading one again never shows it to more people. Only the admin can, with `kit.py intake --approve --lower KEY`.

You do the sharing itself in Notion and your file storage. Context Kit prepares separate copies and never changes who has access. A filter or view is not a permission, which is why each level gets its own copy.

## Verification

Open a source on the live map or workspace, read the original, then choose **Mark as verified** or **Dispute**. Notion's Verified by and Verified on columns work too.

- Every check stays in the history with a name, date and note. The history also appears in Notion.
- A check expires after 90 days. If the source changes, it asks for a new check.
- Agents see whether a source is checked, and are told to say so when it is not. They cannot verify anything themselves.
- The log is chained, so `python3 kit.py verify` tells you if a past entry was edited.

## The map

Four views of the same records: **Sphere**, **Flow**, **Chord** and **Mind map**. The tabs below show it the way each team or a reviewer uses it. Press **/** to search in plain words, **L** for a list, **Z** to focus on one record. Every connection says why it exists.

## More

- [ADAPT.md](ADAPT.md): the brief for the agent that builds your version
- [Agents](docs/agents.md): connect an agent, what each tool does, sharing findings
- [Reference](docs/reference.md): inputs, commands, tuning, map controls, recovery
- [Running it for a team](docs/operations.md): custom teams and stages, CSV columns, release checklist
- [Example answers](EXAMPLES.md) and [product requirements](docs/PRD.md)

If something looks wrong, run `python3 kit.py doctor`. It explains each problem in plain language.

Built around the ideas in Notion's [A New Shape for Work](https://www.notion.com/a-new-shape-for-work). Independent and open source under the [MIT License](LICENSE).
