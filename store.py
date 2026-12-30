"""The shared memory behind hub.py. One SQLite file, standard library only.

Four things live here and nowhere else: who may connect, what agents learned, who is working on what,
and a log of everything that happened. Company records stay in the private folder, where the importer
puts them. This file keeps their versions, so a change can be seen and dated.

Rules the code below enforces, not the instructions an agent reads:
- An agent sees a fact only if it may see every record the fact is built on.
- A fact needs a quote that is really in the record it cites.
- A task is held for a limited time under a ticket. A late result with an old ticket is refused.
- The log can be added to, never edited.
"""
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time

SCHEMA = """
create table if not exists agent(id integer primary key, name text unique not null, level text not null, token text unique not null,
  made real not null, seen real, off integer not null default 0, temporary integer not null default 0);
create table if not exists version(id integer primary key, record text not null, at real not null, hash text not null, level text not null, change text not null, fields text not null);
create index if not exists version_record on version(record, id);
create table if not exists held(record text primary key, level text not null, at real not null);
create table if not exists read_from(source text not null, key text not null, primary key(source, key));
create table if not exists source_state(name text primary key, at real, ok integer, note text, records integer, mark text);
create table if not exists fact(id integer primary key, claim text not null, level text not null, agent text not null, at real not null,
  state text not null default 'current', replaced_by integer, checked_by text, checked_at real);
create table if not exists proof(fact integer not null references fact(id), record text not null, quote text not null, primary key(fact, record));
create table if not exists task(id integer primary key, title text not null, detail text not null default '', level text not null, agent text not null, at real not null,
  batch text not null default '', needs text not null default '[]', state text not null default 'open', holder text, ticket integer not null default 0, until real,
  result text, result_level text, done_at real);
create index if not exists task_state on task(state, id);
create table if not exists event(id integer primary key, at real not null, kind text not null, agent text not null default '', level text not null default '', subject text not null default '', data text not null default '{}');
create trigger if not exists event_keep before update on event begin select raise(abort, 'The log cannot be edited.'); end;
create trigger if not exists event_stay before delete on event begin select raise(abort, 'The log cannot be edited.'); end;
"""
TRIES = 4  # Agents that may fail or vanish on one task before a person has to look.


def digest(text):
    return sha256(text.encode()).hexdigest()


def flat(text):
    """Text as people compare it: one space, plain quotes and dashes, no case."""
    text = re.sub(r"[‘’‚′]", "'", re.sub(r"[“”„″]", '"', re.sub(r"[‐-―−]", "-", str(text))))
    return " ".join(text.casefold().split())


def quoted(quote, body):
    """The quote is in the text. An agent sees passages joined by …, so each piece has to be there."""
    body, pieces = flat(body), [p.strip(" .\"'") for p in re.split(r"…|\.\.\.", flat(quote))]
    pieces = [p for p in pieces if p]
    return bool(pieces) and sum(map(len, pieces)) >= 8 and all(p in body for p in pieces)


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock, self.learned, self.last = threading.RLock(), 0, None  # learned grows with every change to a fact.
        self.db = sqlite3.connect(str(path), timeout=30, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        for line in ("pragma journal_mode=wal", "pragma synchronous=full", "pragma foreign_keys=on"):
            self.db.execute(line)
        self.db.executescript(SCHEMA)
        try:
            Path(path).chmod(0o600)
        except OSError:
            pass

    def close(self):
        with self.lock:
            self.db.close()

    @contextmanager
    def write(self):
        """All of it or none of it, also when the program is killed halfway."""
        with self.lock:
            self.db.execute("begin immediate")
            try:
                yield self.db
            except BaseException:
                self.db.execute("rollback")
                raise
            self.db.execute("commit")

    def rows(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        return next(iter(self.rows(sql, args)), None)

    def log(self, kind, agent="", level="", subject="", **data):
        with self.lock:
            return self.db.execute("insert into event(at,kind,agent,level,subject,data) values(?,?,?,?,?,?)",
                                   (time.time(), kind, agent, level, str(subject)[:300], json.dumps(data, ensure_ascii=False))).lastrowid

    # Agents

    def add_agent(self, name, level, temporary=False):
        """Returns the token once. Only a hash of it is kept."""
        name = " ".join(str(name).split())
        if not 1 <= len(name) <= 60 or not name.isprintable():
            raise ValueError("Give the agent a name of up to 60 characters.")
        if self.one("select id from agent where name=? and off=0", (name,)):
            raise ValueError(f"There is already an agent called {name}. Remove it first, or pick another name.")
        token = "ctx-" + secrets.token_urlsafe(24)
        with self.write() as db:
            db.execute("update agent set name=name||' (removed '||id||')' where name=? and off=1", (name,))
            db.execute("insert into agent(name,level,token,made,temporary) values(?,?,?,?,?)", (name, level, digest(token), time.time(), int(temporary)))
            self.log("agent.added", name, level)
        return token

    def remove_agent(self, name):
        with self.write() as db:
            if not db.execute("update agent set off=1 where name=? and off=0", (name,)).rowcount:
                raise ValueError(f"No agent called {name}.")
            # Whatever it held is free for others at once.
            db.execute("update task set state='open',holder=null,until=null where state='held' and holder=?", (name,))
            self.log("agent.removed", name)

    def move_agent(self, name, level):
        with self.write() as db:
            if not db.execute("update agent set level=? where name=? and off=0", (level, name)).rowcount:
                raise ValueError(f"No agent called {name}.")
            self.log("agent.level", name, level)

    def who(self, token):
        """The agent behind a token, looked up on every call, so removing one works at once."""
        if not token:
            return None
        found = self.one("select id,name,level,temporary from agent where token=? and off=0", (digest(token),))
        if found:
            with self.lock:
                self.db.execute("update agent set seen=? where id=? and coalesce(seen,0)<?", (time.time(), found["id"], time.time() - 2))
        return found

    # Versions of records

    def versions(self, nodes):
        """Keep what changed since the last build. Returns the number of changes."""
        keep = ("title", "status", "owner", "due", "stage", "priority", "next_step", "access")
        if self.last is None:
            self.last = {r["record"]: (r["hash"], r["level"], r["change"], r["fields"], None) for r in self.rows("select record,hash,level,change,fields from version where id in (select max(id) from version group by record)")}
        first, now, fresh, gone = not self.last, time.time(), [], []
        for n in nodes:
            old, seen = self.last.get(n["id"]), (*(n.get(k) for k in keep), n.get("body"))
            if old and old[4] == seen and old[2] != "removed":
                continue  # Word for word what it was, so there is nothing to work out.
            fields = {k: str(n.get(k) or "") for k in keep}
            fields["body"] = digest(str(n.get("body") or ""))[:16]
            mark = digest(json.dumps(fields, sort_keys=True))
            if old and old[0] == mark and old[2] != "removed":
                self.last[n["id"]] = (*old[:4], seen)
                continue
            change = "new" if not old or old[2] == "removed" else "changed"
            fresh.append((n, change, old, fields, mark, seen))
        here = {n["id"] for n in nodes}
        gone = [(i, old) for i, old in self.last.items() if i not in here and old[2] != "removed"]
        with self.write() as db:
            for n, change, old, fields, mark, _ in fresh:
                db.execute("insert into version(record,at,hash,level,change,fields) values(?,?,?,?,?,?)",
                           (n["id"], now, mark, n["access"], change, json.dumps(fields, ensure_ascii=False)))
                if not first:
                    was = json.loads(old[3]) if change == "changed" else {}
                    self.log("record." + change, level=n["access"], subject=n["title"], record=n["id"], system=n.get("system", ""),
                             fields=[k for k in fields if was and was.get(k) != fields[k]])
            for ident, old in gone:
                db.execute("insert into version(record,at,hash,level,change,fields) values(?,?,?,?,?,?)", (ident, now, old[0], old[1], "removed", old[3]))
                self.log("record.removed", level=old[1], subject=json.loads(old[3]).get("title", ""), record=ident)
            if first and fresh:
                self.log("record.first", subject=f"{len(fresh)} records read")
        for n, change, _, fields, mark, seen in fresh:  # Only once it is safely written.
            self.last[n["id"]] = mark, n["access"], change, json.dumps(fields, ensure_ascii=False), seen
        for ident, old in gone:
            self.last[ident] = old[0], old[1], "removed", old[3], None
        return len(fresh) + len(gone)

    def changes(self, since, levels, records):
        """What changed in records this reader may see now. A value from when a record was more restricted stays out."""
        out = []
        # One answer from the database, not hundreds, so a busy hub does not make this wait in line for each row.
        found = self.one(f"""select json_group_array(json_object('id',id,'record',record,'at',at,'level',level,'change',change,'fields',fields,'old',
            (select json_object('level',o.level,'fields',o.fields) from version o where o.record=v.record and o.id<v.id order by o.id desc limit 1))) found
            from (select * from version where id>? and level in ({','.join('?' * len(levels))}) order by id limit 2000) v""", (since, *levels))["found"]
        for r in json.loads(found):
            if r["change"] != "removed" and r["record"] not in records:
                continue
            fields, line = json.loads(r["fields"]), dict(cursor=r["id"], key=r["record"], change=r["change"], title=records.get(r["record"], {}).get("title") or fields["title"], at=day(r["at"]))
            old = json.loads(r["old"]) if isinstance(r["old"], str) else r["old"]
            if r["change"] == "changed" and old and old["level"] in levels:
                was = json.loads(old["fields"])
                line["fields"] = {k: ("text edited" if k == "body" else f"{was.get(k) or 'empty'} -> {v or 'empty'}") for k, v in fields.items() if was.get(k) != v and k != "access"}
            out.append(line)
        return out

    # Facts

    def remember(self, agent, level, claim, proof, bodies, replaces=None, levels=()):
        """proof is [(record, quote)]. bodies holds the text of each record as this agent may read it."""
        claim = " ".join(str(claim).split())
        if not 10 <= len(claim) <= 600:
            raise ValueError("claim needs 10 to 600 characters. One fact at a time.")
        if not proof or len(proof) > 6:
            raise ValueError("Give 1 to 6 sources, each with the key of a record and the words in it that show this.")
        for record, quote in proof:
            if record not in bodies:
                raise ValueError(f"No visible record with key {record}. Use search first.")
            if not quoted(quote, bodies[record]):
                raise ValueError(f"That quote is not in {record}. Copy the words exactly as read shows them. If nothing there says it, it is not a fact yet.")
        with self.write() as db:
            same = next((r for r in db.execute("select id,claim from fact where state='current' and level=?", (level,)) if flat(r["claim"]) == flat(claim)), None)
            if same:
                return dict(fact=same["id"], already_known=True)
            if replaces is not None:
                old = db.execute(f"select id from fact where id=? and state='current' and level in ({','.join('?' * len(levels))})", (replaces, *levels)).fetchone()
                if not old:
                    raise ValueError(f"No current fact {replaces} to replace.")
            ident = db.execute("insert into fact(claim,level,agent,at) values(?,?,?,?)", (claim, level, agent, time.time())).lastrowid
            db.executemany("insert or ignore into proof values(?,?,?)", [(ident, r, " ".join(q.split())[:600]) for r, q in proof])
            if replaces is not None:
                db.execute("update fact set replaced_by=? where id=?", (ident, replaces))
            self.learned += 1
            self.log("fact.new", agent, level, claim, fact=ident, replaces=replaces, records=[r for r, _ in proof])
        return dict(fact=ident)

    def facts(self, levels, bodies, old=False):
        """Facts whose every source this reader may see. Whether one was replaced depends on what the reader sees too."""
        proofs = {}
        for p in self.rows("select * from proof"):
            proofs.setdefault(p["fact"], []).append(p)
        found = {}
        for f in self.rows(f"select * from fact where state!='withdrawn' and level in ({','.join('?' * len(levels))}) order by id", tuple(levels)):
            of = proofs.get(f["id"], [])
            if not of or any(p["record"] not in bodies for p in of):
                continue
            f["proof"] = [dict(key=p["record"], quote=p["quote"]) for p in of]
            f["moved"] = [p["record"] for p in of if not quoted(p["quote"], bodies[p["record"]])]
            found[f["id"]] = f
        for f in found.values():
            f["current"] = f["replaced_by"] not in found
        return [f for f in found.values() if old or f["current"]]

    def judge(self, ident, person, keep):
        with self.write() as db:
            sql = "update fact set checked_by=?,checked_at=? where id=? and state!='withdrawn'" if keep else "update fact set state='withdrawn',checked_by=?,checked_at=? where id=?"
            if not db.execute(sql, (person, time.time(), ident)).rowcount:
                raise ValueError("No such fact.")
            self.learned += 1
            self.log("fact.checked" if keep else "fact.withdrawn", person, subject=db.execute("select claim from fact where id=?", (ident,)).fetchone()["claim"], fact=ident)

    # Tasks

    def add_tasks(self, agent, level, tasks, batch="", levels=()):
        if not isinstance(tasks, list) or not 1 <= len(tasks) <= 500:
            raise ValueError("Give 1 to 500 tasks.")
        ids = []
        with self.write() as db:
            for t in tasks:
                t = dict(title=t) if isinstance(t, str) else t
                if not isinstance(t, dict) or not isinstance(t.get("title"), str) or not 3 <= len(t["title"].strip()) <= 300:
                    raise ValueError("Each task needs a title of 3 to 300 characters.")
                needs = []
                for n in t.get("needs") or []:
                    # A number is a task that exists. "#1" is the first task of this same call.
                    if isinstance(n, str) and re.fullmatch(r"#\d+", n) and 0 < int(n[1:]) <= len(ids):
                        needs.append(ids[int(n[1:]) - 1])
                    elif isinstance(n, int) and db.execute(f"select 1 from task where id=? and level in ({','.join('?' * len(levels))})", (n, *levels)).fetchone():
                        needs.append(n)
                    else:
                        raise ValueError('needs holds ids of earlier tasks, or "#1" for the first task in this list.')
                ids.append(db.execute("insert into task(title,detail,level,agent,at,batch,needs) values(?,?,?,?,?,?,?)",
                                      (" ".join(t["title"].split()), str(t.get("detail") or "")[:4000], level, agent, time.time(), batch[:60], json.dumps(needs))).lastrowid)
            self.log("task.added", agent, level, tasks[0] if isinstance(tasks[0], str) else tasks[0]["title"], count=len(ids), first=ids[0])
        return ids

    def claim(self, agent, levels, minutes, task=None, ticket=None, batch=""):
        """Hand out one task, or extend the time on one already held. Two agents never get the same one."""
        now, mine = time.time(), ",".join("?" * len(levels))
        with self.write() as db:
            if ticket is not None:
                if not db.execute("update task set until=? where id=? and ticket=? and state='held' and holder=?", (now + minutes * 60, task, ticket, agent)).rowcount:
                    raise ValueError("You no longer hold this task. Someone else took it over, or it is done. Stop working on it.")
                return dict(db.execute("select * from task where id=?", (task,)).fetchone(), extended=True)
            self._expire(db, now)
            ready = "not exists (select 1 from json_each(t.needs) n join task d on d.id=n.value where d.state!='done')"
            where, args = f"t.level in ({mine})", [*levels]
            if task is not None:
                found = db.execute(f"select * from task t where id=? and {where}", (task, *args)).fetchone()
                if not found:
                    raise ValueError(f"No task {task}.")
                if found["state"] != "open":
                    raise ValueError(f"Task {task} is {'done' if found['state'] == 'done' else 'held by ' + str(found['holder']) if found['state'] == 'held' else 'stuck and waits for a person'}. Pick another.")
                if not db.execute(f"select 1 from task t where id=? and {ready}", (task,)).fetchone():
                    raise ValueError(f"Task {task} waits for another task to finish first.")
            else:
                if batch:
                    where, args = where + " and batch=?", [*args, batch]
                found = db.execute(f"select * from task t where state='open' and {where} and {ready} order by id limit 1", args).fetchone()
                if not found:
                    held = db.execute(f"select count(*) from task t where state in ('held','open') and {where}", args).fetchone()[0]
                    return dict(none=True, waiting=held)
            db.execute("update task set state='held',holder=?,ticket=ticket+1,until=? where id=?", (agent, now + minutes * 60, found["id"]))
            self.log("task.claimed", agent, found["level"], found["title"], task=found["id"], again=found["ticket"] > 0)
            return dict(db.execute("select * from task where id=?", (found["id"],)).fetchone())

    def _expire(self, db, now):
        for t in db.execute("select id,title,level,holder,ticket from task where state='held' and until<?", (now,)).fetchall():
            state = "stuck" if t["ticket"] >= TRIES else "open"
            db.execute("update task set state=?,holder=null,until=null where id=?", (state, t["id"]))
            self.log("task." + ("stuck" if state == "stuck" else "freed"), t["holder"], t["level"], t["title"], task=t["id"])

    def finish(self, agent, level, task, ticket, result, outcome="done"):
        if outcome not in ("done", "failed", "release"):
            raise ValueError("outcome is done, failed or release.")
        if outcome == "done" and not 2 <= len(str(result).strip()) <= 8000:
            raise ValueError("result needs 2 to 8000 characters. Say what came out, with record keys.")
        now = time.time()
        with self.write() as db:
            t = db.execute("select * from task where id=?", (task,)).fetchone()
            if t and t["state"] == "done" and t["ticket"] == ticket and t["holder"] == agent:
                return dict(task=task, state="done", already=True)  # The answer to the first call got lost. Saying it twice changes nothing.
            if not t or t["state"] != "held" or t["ticket"] != ticket or t["holder"] != agent:
                self.log("task.refused", agent, t["level"] if t else level, t["title"] if t else "", task=task)
                refused = True
            else:
                refused = False
                if outcome == "done":
                    db.execute("update task set state='done',result=?,result_level=?,done_at=?,until=null where id=?", (str(result).strip(), level, now, task))
                else:
                    stuck = outcome == "failed" and t["ticket"] >= TRIES
                    db.execute("update task set state=?,holder=null,until=null,result=?,result_level=? where id=?", ("stuck" if stuck else "open", str(result or "").strip()[:2000] or None, level, task))
                self.log("task." + {"done": "done", "failed": "failed", "release": "freed"}[outcome], agent, t["level"], t["title"], task=task)
        if refused:
            raise ValueError("You no longer hold this task, so the result was not saved. Someone else took it over. Stop working on it.")
        return dict(task=task, state="done" if outcome == "done" else "open")

    def reopen(self, ident):
        with self.write() as db:
            if not db.execute("update task set state='open',holder=null,until=null,ticket=0 where id=? and state='stuck'", (ident,)).rowcount:
                raise ValueError("Only a stuck task can be reopened.")

    def tasks(self, levels, limit=200):
        with self.write() as db:
            self._expire(db, time.time())
        out = self.rows(f"select * from task where level in ({','.join('?' * len(levels))}) order by case state when 'held' then 0 when 'stuck' then 1 when 'open' then 2 else 3 end, coalesce(done_at,0) desc, id limit ?", (*levels, limit))
        for t in out:
            t["needs"] = json.loads(t["needs"])
            if t["result"] and t["result_level"] not in levels:
                t["result"] = "Finished by an agent with wider access. Ask the person who runs it."
        return out

    def end_temporary(self):
        """Agents that only live as long as the program does. Clears what a crash left behind."""
        for a in self.rows("select name from agent where temporary=1 and off=0"):
            self.remove_agent(a["name"])


def day(at):
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(at)) + " UTC"
