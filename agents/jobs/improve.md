# Weekly tune-up for [company]

Make the engine fit the business better, with evidence. Propose changes. Apply them only after the admin says yes.

1. Read `private/discovery.md` and `private/improvements.md` if they exist. Run `python3 kit.py doctor` and `python3 kit.py stack`.
2. Measure and write down:
   - Records per type and per tool, and the share with no connections.
   - Topics that match over a third of all sources, which are too broad, and topics that matched nothing for a month.
   - Suggestions confirmed and dismissed since last week.
   - Sources that are unchecked, disputed or expired behind this week's decisions.
   - Tools that were stale at any point.
3. Look at the work done this week. Which new product, campaign, competitor, segment or phrase came up that the model has no place for? Did the company add a board, a pipeline stage or a tool?
4. Pick five real questions the team asked recently. Include two tasks people gave their agents, the way their agent would do it. Answer from the context page in Notion only. Note where the answer was missing, stale or hard to find.
5. If there is a Requests board, read Feedback and Needs info on this week's requests. When the same correction appears twice, copy the job's Production page, raise Version, set Testing, make that one change and run the test cases on both versions. Show the owner the two results. Only a person sets Production.
6. Propose at most three changes, each with the problem, an example record, the exact edit and how to tell if it helped. Typical ones: a topic's phrases, a new record type, a missing field mapping, a playbook step, a default view.
7. After approval, copy `private/settings.json` and `private/agents` to a dated backup, make the change, rebuild, and ask the same five questions again. Undo it if the answers got worse.
8. Add the date, change, before and after to `private/improvements.md`.

Changing what is read from a tool also needs `python3 kit.py stack --approve` from the admin.
