# Reference

Start with the [README](../README.md). On Windows use `py -3` in place of `python3`.

## Explore the demo

Extract the whole download and open [MakeHuman workspace.html](../MakeHuman%20workspace.html) in your browser. Choose **Pipeline**, then **Kilnpost**. Compare the linked calls, copy an agent request or choose **Locate on map**. **Work queue** shows open tasks, **Unassigned** finds missing owners and **Verify sources** lists evidence waiting for review.

Open [MakeHuman demo.html](../MakeHuman%20demo.html) to go straight to the map. No sign-in, server or software install. Drag to rotate or scroll to zoom. Choose a category around the sphere to explore that group. Press **/** and type a question the way you would say it, for example "who at kilnpost" or "kilnpost decision", then press Return. Each connection in a record says why it exists, such as "Mentions aya@kilnpost.example". Press **Z** or the Focus button to hide everything except that record and its neighbors. The demo has 60 records and 193 connections. Contacts and internal material are fictional. The product, Compass, is invented too.

The map also has these, all built from the records themselves:

- **Sphere, Flow, Chord, Mind map** at the top (key V) change how the same records are drawn. Sphere is the 3D view. Flow is a column diagram that reads left to right, from accounts and contacts to sources, topics, briefs and tasks. Chord is a circular chart with a legend. Mind map puts the company in the middle with a branch for each record type; select a record to see its other connections as dotted lines. The calmer styles drop the star field and motion and keep every feature below. The choice is remembered in the browser. To set a team default, add "map_style" to settings.json with sphere, flow, chord or mind.
- **All, Sales, Marketing, Review** at the bottom (keys 1 to 4) show the map the way each role uses it.
- **List** (key L) is a sortable table of the same records. Use Tab and Return to navigate its labeled buttons. Choose visible columns in Filters. Back to map, the List button, any map style or Esc returns to the map.
- **Filters** (key G) combines search, team, owner, priority, stage, date, verification, kind and status. Save named views in the browser and adjust motion, labels, links, density and the drawing limit.
- **Index** holds Today, Needs evidence and Timeline. The timeline only uses dates written in the sources. Records without one are left out rather than guessed.
- On the sphere, N and P step through records and Return opens the highlighted one. F or the four corners button toggles fullscreen, and the circular arrow resets the view.

After a demo build, **preview/home.md** is the same daily home page that Context Kit writes into Notion.

[Compare three sample answers](../EXAMPLES.md) or open [the sales workflow](../agents/sales.md).

## Updates

Open **Live.command** on Mac or **Live.bat** on Windows. This opens the MakeHuman demo until you initialize a company. For your own company, complete setup with Start first. Live opens the workspace. Use Open map to explore. Before connecting, you can assign work and record source checks locally. Once connected, edit assignments in Notion. You can still record checks and decide on suggestions on the live page.

    python3 kit.py live --demo --workspace
    python3 kit.py live --workspace

Use one of those commands. Keep the terminal running. Only the live page can contact the worker. It listens on this computer and prints a private session URL. Do not share that URL. The plain HTML file works offline and its Reload file button only reads a saved snapshot.

| When | What happens |
|---|---|
| First launch and every 6 hours | Read the connected Notion database and local inbox, regenerate the map, vault and level copies. With no connection, refresh from local files only. It uploads only after kit.py auto on --publish. |
| First launch and every 24 hours | Review the current graph for possible relationships, conflicting decisions and missing evidence. Search for **Suggested** to see local tasks and follow links to the supporting records. |
| Press **Update now** | Fetch current data and look for connections immediately. |

Open the bottom-left status to see the last source update and review separately. Hover over the details for the next runs. The map and Obsidian plugin check for new builds every 15 seconds. The workspace checks every 30 seconds and offers a reload. Source changes hide suggestions whose cited evidence changed. Review results remain local and never enter the Notion sync. The newest report is in private/review.json.

**Enable model-assisted review.** The default reviewer runs local rules. To use an AI model, run a trusted local Ollama server on 127.0.0.1 port 11434 and enter the installed model name in python3 kit.py tune. Alternatively set CONTEXT_KIT_MODEL in the worker environment. Only use a local model with cloud features disabled. The client sends source titles, excerpts of up to 1,600 characters, IDs and links to that server. It checks returned citations against the selected records. Review up to 40 sources per run, prioritizing changed records and rotating the remainder. Verify suggestions before acting. Edit private/intelligence.md to customize the prompt. Leave the output format intact. A configured model error keeps the prior report and schedules a retry.

**Change the schedule.** Use python3 kit.py tune or edit refresh_hours and review_hours in private/settings.json. Both accept whole hours from 1 to 8760. For the demo use the root settings file and preview/live/intelligence.md. To attach an existing compatible MakeHuman snapshot, set CONTEXT_KIT_DEMO_SOURCE to its data source UUID and provide NOTION_TOKEN. This is an optional read-only overlay on the fictional demo files. Demo output stays in preview/live. Do not use this option for company data.

| Command after python3 kit.py | Effect |
|---|---|
| refresh | Immediate read-only rebuild, including remote corrections if connected. |
| review | Review the latest generated graph now. Run refresh first if needed. |
| status | Show previous successes, next due times in UTC and errors. |
| tick | Run due jobs once and exit. Suitable for cron and Task Scheduler. |
| update | Refresh and review now. Update.command and Update.bat run this. |
| auto on, auto off, auto | Turn background updates on or off, or show their state. Options are --publish and --trust. |
| live --open | Serve the live map and run the scheduler until stopped with Ctrl+C. |

Append --demo for the isolated example. The worker checks for due jobs every 30 seconds and retries failures after 15 minutes. Sleep or shutdown pauses work. On restart overdue jobs run once.

**In the background.** kit.py auto on installs an hourly job that runs tick: launchd on Mac, Task Scheduler on Windows, cron on Linux. When Notion is connected it saves the connection secret for that job in the Mac Keychain, encrypted for your Windows account, or on Linux in private/notion.secret, readable only by your user. kit.py auto off removes both. Mac output goes to private/update.log. macOS may block background jobs from reading Desktop, Documents or Downloads, so keep the folder somewhere else, such as your home folder.

## Your Notion home

Each upload writes one home page under the page you chose. It is meant to be where the team starts the day:

- **Today**: open tasks ordered by due date and priority
- **What changed**: records created or updated in the last changed upload, plus a view of everything edited this week
- **Sales**: each account with its contacts, latest dated note and most recent decision, linked to the evidence
- **Marketing**: recurring buyer topics and the brief that groups them
- **Company knowledge**: coverage of positioning, competitors, products, customer feedback, experiments, brand and ownership, with the areas that have no sources yet
- **Verification**: how many sources have a current check, which need a new one, and the latest checks
- **Decisions**: dated decision language to check in the sources, newest first
- **Needs evidence**: accounts with no notes or no clear decision, unlinked sources and uncovered areas
- **Ask your agent**: ready questions to paste into the AI agent your team already uses
- **Explore the map**: how to open the 3D map, which stays on your computer

Context Kit only rewrites the section between its top callout and the **Team notes** heading. Anything written under Team notes is left alone. If nothing changed, a rerun makes no writes to the page. If the page goes to the trash, the next upload creates a fresh one. Alongside the six record views, the generator requests Changed this week, Needs review, By due date, Unassigned tasks and a filtered view for each configured team.

## Assign work

Set Team, Owner, Stage, Priority, Due and Next step on any database record. Track evidence checks with Verified by and Verified on. Team and owner labels route work. Use Notion sharing to control access. See [configuration, CSV headers and recovery](operations.md) for custom teams, sales stages, review windows and saved map views.

## What goes where

| Input | Destination | Behavior |
|---|---|---|
| [Contacts CSV](../examples/contacts.csv) | private/inbox | One row per email. Name, company and role optional. First and last names, common alternate headers and comma, tab or semicolon separators supported. Account and Contact assignment columns are optional. |
| CRM deals, interviews, content inventory CSV | private/inbox/sources | One source per row with assignment fields stored separately. Include an ID or Record ID for stable updates. Use a Name, Title or Subject and mention the account or contact email. |
| [Notes](../examples/discovery.md), docs and call transcripts | Anywhere in private/inbox | UTF-8 Markdown, TXT, JSON as text, VTT or SRT. Include dates like 2026-12-01 and emails or exact account names. A standalone URL line supplies the source link. |
| Manual additions | Context Kit database in Notion | Add a Name, Kind and Context. Leave Key and Sync stamp empty. Use Notes for team annotations. Page body blocks are outside the sync. |

Only put approved information in the inbox. Export PDFs, Word files, slides or recordings to text first. Context Kit has no Slack, Gmail or CRM login of its own. An agent can collect from those tools and stage the records. Hidden files and symlinks are skipped. Limit files to 25 MB. Long text becomes 40,000-character sections. Contact CSV requires a valid email per row. Conflicting duplicates and unsupported files appear in private/report.md and block uploads until resolved.

## Record types and tools

`private/settings.json` holds `kinds`, the record types a company adds to the built-in ones. `private/stack.json` maps each tool, its scope and its fields. [ADAPT.md](../ADAPT.md) explains both, and [examples/stack](../examples/stack) is a complete sample.

- A Notion database with `"reader": "notion"` is read in place by every refresh. It needs a connection with Read content only. Page text is read when `body` is true, and again only after the page changes. If a mapped property is renamed or a scope changes, the refresh stops with an explanation and keeps the last good copy.
- `account_names` in settings.json lists the short names people use for a customer, by full account name.
- `Meeting` is built in. Its text should hold the date and the guests' email addresses, which link it to people and accounts. Its links connect it to projects and issues.
- `factories.enabled` lists the shared jobs to create on the Requests board, by file name in private/factories. `factories.level` names the access level whose page holds the board. Empty means the full workspace. Set it before the first upload. See [agents.md](agents.md#a-shared-agent-for-the-requests-board).
- Records from a tool are read-only here. Change them in that tool.
- `sync --apply` keeps one context page and database in Notion, beside the company's own boards, which are only read. Records from a tool follow that tool: status, owner, team, stage, priority, due date and next step are replaced on the next update, and a record the tool no longer lists is marked Archived. For accounts, only the fields the CRM fills in are replaced. If the CRM later empties one, clear it in Notion too.
- `hub.md` in each folder under private/shared holds an optional short section for another Notion page.
- To stop reading a tool, remove it from stack.json and delete its folder in private/items or its file in private/existing.

## Tune the system

    python3 kit.py tune

Set the number of distinct accounts required to suggest a marketing topic, the review window, active playbooks and vocabulary. The previous settings are saved in private/settings.previous.json. Adjust contact headers in private/settings.json under aliases.

Edit **private/agents/sales.md**, **marketing.md** or **audit.md** in plain language. Add an instruction file such as onboarding.md and enable it in tune. Rebuild and ask your agent to follow private/runbook.md. A new prompt adds a workflow for your agent. The deterministic importer has built-in summaries only for the original three.

For a useful test, change the marketing threshold from two accounts to three. Compare the recurring topics brief and read the excluded sources before accepting the change. Save the best examples as private checks. A keyword hit measures a mention. It cannot prove a sales objection or outcome.

## Commands

| Command after python3 kit.py | Effect |
|---|---|
| next | Say what to do next in the setup. |
| add FILES, add --approve | Read exports from any tool and show a summary, or add what was agreed. `--system`, `--as` and `--level` correct a wrong guess for the files given. |
| add --leave-out "Title" | Take a record out, waiting or added, and never read it in again. |
| add --open-name "Name" | Say that a project name found in a restricted record is no secret, after the person agreed. |
| ask "task", find "words", open KEY | Answer from the context. Add `--level Team` for the Team copy. `find` also takes `--system`, `--status` and `--page`. |
| demo | Build preview/ from the fictional dataset. Always offline. |
| init "Your company" | Create private configuration and an empty inbox. |
| run --open | Rebuild from inbox only, including map, agent runbook, report, graph.json and vault. Local only. |
| sync | Validate local field limits and print an offline record count. |
| sync --apply | Read the connected database, recompute and publish, then rebuild local outputs. |
| pull --open | Combine inbox and Notion annotations without remote writes. Use after setup. |
| share | Build one copy per access level in private/shared. Later updates keep existing copies current. Add --demo for MakeHuman. |
| sync --apply --level Team | Connect a separate Notion page for one level, then keep it in step. |
| access, access "name" --level Team, --remove | Show the sharing checklist, or record who has which level. |
| departments, departments "HR" --note "why" | Show departments, or ask for one. The admin decides with --approve or --remove, in their own terminal. |
| verify, verify KEY --by "Name" | Show the history and check it is intact, or record a check. Add --note, --on or --dispute. |
| intake, intake file.jsonl, intake --approve | Show, stage or approve records collected by an agent. |
| stack, stack --approve | Show how the company's tools are mapped and how fresh each one is, or approve that scope. |
| collected Linear --through TIME | Record that an agent finished reading a tool. |
| agent, agent --level Team | Print the MCP entry for an agent. |
| doctor | Check the setup and print a fix for anything that needs attention. Local only. |
| obsidian | Open the generated vault in Obsidian and print the steps to turn on the map plugin. Add --demo for MakeHuman. |

For unattended reruns supply NOTION_TOKEN securely in the process environment and NOTION_PARENT_ID for initial provisioning. Use one writer per workspace. The optional views depend on API availability. See the [database API](https://developers.notion.com/reference/create-database) and [query API](https://developers.notion.com/reference/query-a-data-source).

## Ownership and recovery

- Preserve **private/notion.json** and the inbox. Use a separate installation for each company. Local run ignores remote changes. Pull or sync to restore the combined view.
- Identical inputs reuse IDs and unchanged records need no writes. A manual property edit wins over future imports for that field. Notes stay separate. Restore the last synced field value to resume managed updates. Do not rename the managed properties or edit Key and Sync stamp.
- Removed or renamed files and disabled workflows can leave earlier rows in Notion. Deletion never propagates. Review obsolete rows manually. A still-present input can recreate an archived page. Source edits in Notion and native rows apply to the connected database, not other team pages.
- Views and filters are not access controls. The private folder and the main Notion database hold everything, so only admins should have them. Share the level copies with everyone else. Avoid simultaneous edits during sync. Back up before changes. A failed upload may be partial, so inspect Notion before retrying.
- Up to 10,000 Notion records and 100 outgoing links per record. The drawing limit defaults to 420 and can be set from 100 to 800. Search and List cover the entire active graph. Very large imports may be slow. Start with one team.

## Optional Obsidian view

Run python3 kit.py obsidian (add --demo for MakeHuman) to open the generated vault, or open **preview/vault** or **private/vault** as a new vault yourself. Home.md mirrors the Notion home page and Start here.md indexes linked notes. The vault is regenerated, so write your own notes elsewhere. For the embedded sphere, review the bundled [plugin](../obsidian/main.js) and enable Context Kit under Community plugins in this generated desktop vault. Run “Open team workspace” or “Open context map” from the command palette. Keep the plugin open to see updated snapshots. Alternatively open map.html in your browser. No plugin is enabled automatically.

## Development

Read the [product requirements](PRD.md) and [release checklist](operations.md#release-checklist). The checks use temporary directories, fictional data and a simulated Notion API.

    python3 -m unittest discover -s tests
    python3 kit.py showcase
    python3 tools/release.py --preview -o ../context-kit-preview.zip

The preview is for local testing. Distribute only a reviewed clean commit using the release tool. Never send a zip of the working directory.
