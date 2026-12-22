# Context Kit product requirements

Context Kit is a blueprint. A company's own agent rebuilds the example around the tools that company already uses. The example shows the result and the engine does the repeatable parts.

The main user is an agent. On a team of a dozen people everyone works with their own, and each starts without knowing what the others know. Context Kit is the memory they share. It lives in the company's Notion, the map is drawn from it, and an admin's computer keeps it current. People use the map, workspace and Notion section to see, correct and add to it.

## Who starts here

A founder has an export and a handful of calls. Sales needs to know the last agreed step before a meeting. Marketing needs to distinguish repeated buyer questions from a single internal memo. Operations needs a queue with accountable people and deadlines. An agent needs the smallest useful packet of evidence and the same rules for missing or conflicting facts as a human.

## Release scope

| Problem | Product decision | Acceptance check |
|---|---|---|
| A new team cannot tell what will leave its computer | Offline example, launcher, local scan, destination check and final confirmation. Invalidate approval if inputs change. | Declining the final prompt performs zero remote writes. Warnings block the upload. |
| Nobody knows who follows up | One team, owner, stage, priority, due date and next step per record. Seed from approved inputs. Treat existing Notion fields as human owned. | An employee can clear an assignment in Notion. A subsequent pull keeps it cleared. |
| Companies already run on Notion, an issue tracker, a CRM and a CMS | An agent maps those tools and an admin approves the scope. Work stays where it is and each record links back. | No write reaches a company database. A changed scope stops reading until it is approved. |
| A graph takes too long to scan | A daily work queue, pipeline by stage, marketing themes and evidence review. Open a record, read source text, follow a map link or copy an agent request. | Each view drills down to a record. Sorting and filtering are keyboard accessible. |
| A draft can be mistaken for a checked fact | Explicit reviewer and check date, expiry window, source links, local review suggestions and separate gaps. | Undated, future and incomplete checks never count as current. No inferred owner, verified fact or sale from keyword matches. |
| People lose corrections | Local edits survive rebuilds. Once connected, make assignments in Notion. Only explicit sync writes remotely. | Concurrent edits fail safely. Reruns preserve notes. A scheduled refresh uploads only after the admin turns on publishing. |
| Every agent on a team starts from zero | One context page in Notion with the connected records and a note that tells agents how to use it. For local agents one call, `start_work`, returns the accounts, work, evidence, people, changes and gaps for a task described in plain words. | "Draft the security page" surfaces the unshipped logging fix, its owner and the waiting customer in under 14,000 characters. An unrelated task returns nothing. |
| The same brief is written five ways by five people | One Requests board, one set of instructions in Notion with versions and test cases, one shared agent, a person who approves. Call prep ships ready and a template covers the next job. | A request becomes a cited draft without anyone explaining the job. Team edits to the instructions survive every sync. The agent never sets Done. |
| What one agent learns stays in one chat | `share_finding` holds it for approval at that copy's access level. | It reaches other agents only after approval. A record above the level cannot be cited. |
| An agent spends its budget on unrelated notes | Read-only retrieval by record or search, stable Keys, bounded excerpts and open questions. | Archived material is excluded. Test the Kilnpost objection against its later decision. |
| A large or busy map overwhelms staff | Four layouts plus List, role and record filters, saved preferences and clear navigation. | A narrow screen and a keyboard user can still find and open records. |
| People at different levels need different information | One separate copy per level for the map, workspace, vault, agent and Notion. The strictest signal wins and unknown levels lock down. | No restricted title, text, Key or count appears in a lower copy. A record that becomes restricted leaves the lower Notion database on the next sync. |
| A map file goes stale on every computer it was sent to | The map is an HTML block on each level's Notion page, replaced by each publish. A local copy is optional and refreshed by the person's own agent. | Opening the page shows the last published records. An unchanged update uploads nothing. A refused upload does not stop the records. |
| A check has no memory | Append-only history with name, date, result and note. Content changes ask for a new check. | An edited log entry is detected. Agents cannot record a check. |
| Context goes stale | One background job, one Update now button, optional agent collection | An overdue update runs after sleep. A failed update keeps the last good copy. |
| Distribution can leak a working folder | Explicit package contents, offline demo, isolated test suite and release checks | A clean extracted package can run the demo and tests. No private workspace, tokens or live links. |

## Operating boundary

The private folder and main Notion database belong to admins. Each access level gets a separate copy, rebuilt only from records it may see. The sharing settings of Notion and the file storage are the actual gate, and people set those. Context Kit has no sign-in of its own and cannot stop someone from passing on a copy they already have. Roles only route work.

This release runs locally with Python 3.10+ and the standard library. Agents read snapshots and may stage records or suggestions. Background updates read by default. Writing to Notion in the background needs an explicit choice by the admin. Cloud hosting, an identity provider and CRM writeback are outside scope.

## Launch criteria

Test with temporary workspaces and a simulated Notion adapter, including interrupted updates, stale inputs, missing evidence and a second identical sync. Exercise the generated HTML in a browser and test the release archive in isolation. Before rolling out to customers, validate a restricted throwaway Notion workspace, Windows and macOS launchers, Obsidian embedding and assistive technology on target devices. Record manual results separately from automated checks.
