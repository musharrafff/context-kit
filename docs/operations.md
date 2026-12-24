# Run Context Kit for one team

## First hour

1. Extract the entire download. Open [MakeHuman workspace.html](../MakeHuman%20workspace.html) in a browser. Choose Pipeline, open Kilnpost and follow its decision. Compare the discovery call with the decision. Both plants needed nudges that work offline. The retention question was resolved. Locate the same record on the map.
2. For your own workspace, install Python 3.10+ from [python.org](https://www.python.org/downloads/) if needed. Double-click Start.command on Mac or Start.bat on Windows. Use a fresh, writable folder outside shared storage. Pressing Return at the company prompt opens the bundled example.
3. Copy only approved exports to the inbox. Check names, links and source text in the preview. Fix warnings. Decline the upload if anyone with access to the destination should be excluded. Start can be reopened later.
4. To experiment locally, choose Live.command or Live.bat. Select a work item, set an owner, team, due date and next step, and save locally. Tasks can be marked In progress, Blocked, Done or Cancelled. Use All records to reopen a closed task. Overdue shows open tasks before the local calendar day. Changes persist in assignments.json beside the generated graph. The demo worker has its own preview/live folder. Stop the worker before starting an import.
5. To connect, run Start, follow the connection steps and confirm the destination. Only the chosen parent should be shared with the integration. Check the URL shown after the read-only preflight. A token belongs in the hidden prompt or an approved secret store. Never paste it into chat.
6. Once connected, edit task Status, Team, Owner, Stage, Priority, Due, Next step, Verified by and Verified on in the Context Kit database. Refresh locally to see the result. The first import seeds these properties for new rows. Existing values, including intentionally empty ones, belong to the team.

The generated home links to the database. Notes below Team notes and the Notes property on each record are for your observations. Keep the original callout, divider and Team notes heading intact. An explicit upload recomputes the home. Scheduled refresh only reads Notion unless you turned on publishing. The private folder and its vault contain everything. Give people the copies in private/shared instead. Filters and role names never change permissions.

## Customize your workflow

Back up private/settings.json. Edit its workspace section, keeping all four keys when replacing the defaults. Example for an enterprise motion:

```json
{
  "teams": ["Account executives", "Growth", "Operations"],
  "stages": ["New", "Discovery", "Technical review", "Pilot", "Won", "Lost"],
  "priorities": ["P0", "P1", "P2"],
  "routing": {
    "Account": "Account executives",
    "Contact": "Account executives",
    "Source": "Operations",
    "Topic": "Growth",
    "sales": "Account executives",
    "marketing": "Growth",
    "audit": "Operations"
  }
}
```

Each list accepts 1 to 30 unique names up to 80 characters without commas. List order controls stage and priority sorting. Routing keys match record kinds or built-in playbooks. Every destination must exist in teams. Routing supplies defaults, never guesses individual people. Owner and Verified by are plain-text labels. Use a consistent spelling. They do not invite users, send notifications or enforce access.

A new Notion database receives the configured choices. Existing column choices and views are preserved. New teams get a filtered view on the next approved sync if the views API is available. Renaming a team in the configuration does not migrate existing records. Update their Team property in Notion. Use the exact Team filter for a custom queue. Sales, Marketing and Review are broader lenses that also show related evidence.

**CSV mapping.** In contacts.csv use Account Owner, Account Team, Account Stage, Account Priority, Account Due and Account Next step. Use Contact instead of Account to assign the individual contact record. The ordinary Role header is the contact's job title. In a CRM CSV under inbox/sources use unprefixed headers and a stable ID. Assignment columns stay separate from evidence. Keep each field on one line. Use YYYY-MM-DD dates and provide Verified by and Verified on together only after a real check.

**Review.** Check dates expire after review_days. The indicator describes a recorded review at generation time. It cannot establish factual accuracy. Changes to a locally edited record's title, type, status, body or links invalidate its saved local check. For imported and Notion-maintained checks, update or clear the verification after a material change. A source without an owner or a decision is a reason to investigate. The timeline shows explicit past and present dates in source text. Dates and decision keywords can refer to unrelated events. Read the underlying note.

**Map.** Press G for filters. Combine a role, team, owner, status, stage, priority, check and dates. Save a named view with its layout and sort. Under List columns choose the fields worth comparing. Under Display preferences choose motion, labels, link visibility, density and the number of records drawn. List and search cover records beyond the drawing limit. Saved views contain filter values in browser storage for this origin and company. Avoid saving sensitive searches on shared devices. Storage may be unavailable in a sandbox, and a new live port can start a fresh session. Use the Clear filters control when a saved filter no longer matches.

## Set up access levels

Edit the access section of private/settings.json. List levels from the widest audience to the most restricted.

```json
{
  "levels": ["Everyone", "Team", "Leadership"],
  "default": "Team",
  "rules": [
    {"level": "Leadership", "match": ["pricing exception", "board"]},
    {"level": "Leadership", "kind": "Account", "match": ["Blue Oak"]}
  ]
}
```

A record gets the strictest level that applies to it: its inbox folder, an `Access:` line in the first eight lines of a note, an Access column in a CSV under inbox/sources, Contact Access or Account Access in contacts.csv, the Access column in Notion, and any matching rule. Restricting an account also restricts its people and every note that names it. An unknown level counts as the most restricted and shows up as an import warning.

A project name that only restricted notes introduce, as in "Project Juniper", restricts every note and work item that uses it. Names of customers, people and projects that already have a record at the default level are left alone. If a word is so common that a tenth of the wider records use it, nothing is hidden and `kit.py doctor` asks you to decide. `python3 kit.py access` lists the names. To open one, add it to `"open_names": ["Juniper"]` in the access section. In a connected workspace also lower Access on those rows in Notion, because a level there is never lowered for you.

Run `python3 kit.py share`, open each folder in private/shared and read it as that audience would. Then connect a Notion page per level with `sync --apply --level`. Keep those pages in separate places. A page inside another inherits its audience, and Context Kit refuses that layout when it can see it.

**Departments.** `python3 kit.py departments "HR" --note "why"` asks for one and changes nothing. `departments --approve` decides on each request and works only in a terminal with a person typing. `departments "HR" --remove` takes one away: its records become Admin only, never visible to more people. After that, unshare and delete its Notion page and shared folder.

- A department sees every record up to the default level, plus its own. The top level sees them only if you said so.
- When two departments restrict the same record, or a department and a level above the default do, no copy has it. It stays in the full workspace as Admin only, and `python3 kit.py access` counts these.
- One person can hold a level and departments: `python3 kit.py access "name" --level "Leadership, HR"`. Share both pages with them.
- Whoever can open the private folder or the main Notion database sees every department. The terminal check stops an agent from adding one by accident or on its own idea. It is not a lock against a program that imitates a person typing.

What moves between the main database and a level database:

- Team, Owner, Stage, Priority, Due, Next step, Verified by, Verified on and task Status go both ways. If both sides changed, the main database wins.
- New rows people add in a level database join the full workspace at that level.
- Notes stay where they were written. So do edits to Name or Context in a level database.
- A record that a level may no longer see is emptied and moved to the trash there. Notion keeps page history, so delete it from the trash if it was sensitive.

**Moving the updates to another admin's computer.** On the old one run `python3 kit.py auto off`. Move the whole folder, including `private`, over a channel only admins can open, and delete the old copy. On the new one run `python3 kit.py auto on --publish` and enter the Notion secret. Never leave both running, because they would overwrite each other's records.

Share each level's page with one Notion group, not with people one by one. A teamspace with the same members works too. Joining or leaving the group is then the only change to make in Notion.

When someone changes role, run `python3 kit.py access "name" --level ...`, then move them to the other Notion group and change your file storage. Folders someone already downloaded stay with them.

## Recovery

| Symptom | Action |
|---|---|
| No workspace or stale plugin files | Rebuild with Start. Decline upload to keep the preview local. On an existing connection use pull. |
| Saving an assignment failed | Reload the workspace after an update. Recheck the record before saving. Connected installs require edits in Notion. |
| Missing records | Clear filters. Check report.md, the inbox and matching Keys. A local-only run ignores Notion changes. |
| Missing filtered views | Open the database. Check the connection and schema before the next approved sync. View links fall back to the full database. |
| Setup or sync stopped | Preserve private/notion.json. Inspect partial writes and any interrupted home blocks before retrying. Restore missing markers and column types. Never recreate state by guessing IDs. |
| Refresh failed | Check status and the last update time. Resolve connection or input errors and refresh again. Do not use an upload as a refresh. |

Back up the private folder with the same access controls as the originals. Keep drafts outside the inbox. The vault is regenerated. Do not use it as your personal notebook. Close Live to stop serving the local snapshot. Rotate any exposed token and restart any worker whose URL was shared.

## Release checklist

Run the offline tests, regenerate both HTML examples with `python3 kit.py showcase`, then test a working-tree preview using `python3 tools/release.py --preview -o ../context-kit-preview.zip`. Unpack into a new directory and run the demo, the [agent checks](agents.md) and the suite there. A preview is for local review only.

Before release, verify the platform launchers, keyboard and assistive technology, plugin loading and a restricted test Notion connection. Review all tracked changes, including workflows, tests and embedded demo records. For distribution, use `python3 tools/release.py --reviewed FULL_COMMIT_ID -o ../context-kit.zip` from a clean reviewed commit, substituting its complete hash. This runs git archive against the public manifest and rejects unsafe files. Inspect the resulting archive. Automated leak checks cannot identify every confidential string. Keep working folders out of releases.
