# Put the context in Notion

Optional. Use this when a team already lives in Notion and wants everyone's agent to read the context there, with nothing to install. For agents that share one memory and keep it current by themselves, use [the live hub](hub.md).

Your boards stay exactly as they are. Context Kit adds a page with a database and the map beside them, one for each access level you need. Notion's own sharing decides who opens which.

At the start of a task an agent opens that page, searches for what the task is about and follows the connections. It reads through its person's own Notion access. When it learns something the team needs, it adds a row marked Review, which every agent can find and a person can check.

## Build it around your setup

Set up Context Kit [with your agent](../README.md#set-up-with-your-agent) first. Then give it this:

> Read ADAPT.md in [this repository] and build the same thing for [company], around the tools we already use. You may look at [Notion, Linear, HubSpot, ...]. Show me your plan before you read any records.

What happens next:

1. **It studies your setup.** Databases, fields, pipelines, the words you use, and which tool owns which fact.
2. **It shows you a plan.** Which tools and boards it wants to read, how they map, and who could see what. Nothing is read in bulk until you approve that scope.
3. **It builds your version.** Your record types, teams, stages and topics, on your map, with links back to the originals.
4. **It adds a context page to your Notion.** Your boards stay the place where work happens.
5. **It puts one shared job on a board.** Anyone adds a request for a call brief, a shared agent drafts it from the context, and a person checks it. One person switches that agent on.
6. **Everyone's agent sets itself up.** The admin shares the page with a Notion group and sends one message. Each person connects Notion to the agent they already use and pastes the message. The agent asks what they want help with, saves the rule it needs, and offers a copy of the map on their computer that it keeps up to date.
7. **It schedules the upkeep** on an admin's computer. A daily job reads what changed, another looks for connections across teams, and a weekly one proposes improvements.

The full brief is in [ADAPT.md](../ADAPT.md). The daily and weekly prompts are in [agents/jobs](../agents/jobs).

You approve the scope, type any secrets yourself, and confirm new connections. A person does those, never the agent.

For a small team without an existing setup, [install by hand](../README.md#install-by-hand). Setup offers to connect Notion after the preview.

## The map

The map is on the context page in Notion, so there is no file to send around and nothing to install. Each published update replaces it. It shows people the same records and connections their agents use. Click any record to open it in Notion, or its original in the tool it came from. Open the map to see what your agents know, why two things are linked, and what is missing or wrong. Fix it once and every agent has the correction. **Copy for agent** on any record gives your own agent everything around it.

The context page in Notion also shows people today's work, open deals and missing evidence.

## Ask for a job

Beside the context there is a Requests board. Add a row, choose Call prep and the customer, and set Status to To do. A shared agent reads the records, writes a brief of under 350 words in that row, links every fact and sets Ready for review. You set Done, or write feedback and send it back.

The instructions it follows are pages in Notion, with versions, test calls and a blank template for the next job. Anyone can ask without knowing how the job is done, and one person improves it for everyone. Switch it on once in Notion AI, Claude or ChatGPT. See [docs/agents.md](agents.md#a-shared-agent-for-the-requests-board).

## How it stays up to date

Two parts work together. The engine runs on its own once you turn it on with `python3 kit.py auto on`. It runs on the computer of whoever is the admin, such as a founder or team lead, using the system's scheduler, so no window has to stay open. Only one computer should run it. To hand it over, see [Running it for a team](operations.md). Your agent covers the tools that need a connector.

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
