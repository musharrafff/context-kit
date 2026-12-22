"""Daily evidence review. Suggestions are local and always require human review."""
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import http.client
import json
import os
import re

from access import NOTES
from engine import key, node

TYPES = ("Relationship", "Possible conflict", "Knowledge gap")


def digest(row):
    return sha256(json.dumps([row[k] for k in ("title","body","status","links")],
                             ensure_ascii=False).encode()).hexdigest()


def eligible(rows):
    return {r["id"]:r for r in rows if (r["kind"] in (*NOTES,"Account","Topic","Contact") or r["id"].startswith("item-"))
            and r["status"].strip().lower() not in ("ignore","ignored","archived")}


def inspect(rows):
    """Local, explainable candidates. Never call a keyword match a confirmed contradiction."""
    sources = defaultdict(list)
    topics = defaultdict(list)
    for ident,row in rows.items():
        if row["kind"]=="Topic":
            for sid in row["links"]:
                if sid in rows and rows[sid]["kind"] in NOTES:
                    topics[sid].append(ident)
        if row["kind"] in NOTES:
            for aid in row["links"]:
                if aid in rows and rows[aid]["kind"]=="Account":
                    sources[aid].append(ident)
    findings=[]
    def add(kind,text,ids):
        findings.append(dict(kind=kind,text=text,ids=ids))
    for aid,row in rows.items():
        if row["kind"]!="Account":
            continue
        name=row["title"]
        ids=sources[aid]
        if not ids:
            add(TYPES[2],f"{name} has no linked source. Attach a call or decision record.",[aid])
            continue
        def hits(pattern):
            return [i for i in ids if re.search(pattern,rows[i]["body"],re.I)]
        positive=hits(r"\b(approved|won|accepted|cleared|resolved|signed)\b")
        negative=hits(r"\b(rejected|blocked|paused|lost|declined|deferred|unresolved)\b")
        pair=next(([a,b] for a in positive for b in negative if a!=b),None)
        if pair:
            add(TYPES[1],f"{name} has both positive and negative decision language. Check dates and scope. This could be a change of stage.",[aid,*pair])
        if not hits(r"\b(approved|won|rejected|blocked|paused|lost|declined|deferred|signed)\b"):
            add(TYPES[2],f"{name} has no clear decision signal in linked notes. Confirm the current stage.",[aid,*ids[:2]])
    # Look for a shared topic in separate accounts without a direct source-to-source edge.
    grouped=defaultdict(dict)
    for aid,ids in sources.items():
        for sid in ids:
            for topic in topics[sid]:
                if len([a for a in rows[sid]["links"] if a in rows and rows[a]["kind"]=="Account"])==1:
                    grouped[topic].setdefault(aid,sid)
    for topic,examples in grouped.items():
        if len(examples)>=2:
            a,b=list(examples)[:2]
            x,y=examples[a],examples[b]
            if x not in rows[y]["links"] and y not in rows[x]["links"]:
                add(TYPES[0],f"{rows[a]['title']} and {rows[b]['title']} both mention {rows[topic]['title'].lower()}. Compare the two sources before reusing an answer.",[x,y,topic])
    return sorted(findings,key=lambda f:len(f["ids"])==1)[:20]


def ask(model, rows, instructions):
    # Loopback only. No tools, credentials, arbitrary endpoint or model-controlled actions.
    evidence=[dict(id=i,title=r["title"],body=r["body"][:1600],links=r["links"][:12])
              for i,r in rows.items() if r["kind"] in NOTES]
    if not evidence:
        return []
    if len(evidence)>40:
        raise ValueError("AI review supports up to 40 selected sources.")
    payload={"model":model,"stream":False,"format":"json",
             "messages":[{"role":"system","content":instructions},
                         {"role":"user","content":json.dumps(evidence)}]}
    conn=http.client.HTTPConnection("127.0.0.1",11434,timeout=180)
    try:
        conn.request("POST","/api/chat",json.dumps(payload),{"Content-Type":"application/json"})
        response=conn.getresponse()
        if response.status!=200:
            raise RuntimeError("Local model unavailable. Check Ollama and the selected model.")
        raw=json.loads(response.read(1000000))
        return json.loads(raw["message"]["content"])["findings"]
    finally:
        conn.close()


def review(data, folder, prior):
    rows=eligible(data)
    settings=folder/"settings.json"
    default=json.loads(settings.read_text(encoding="utf-8")).get("review_model","") if settings.exists() else ""
    model=os.getenv("CONTEXT_KIT_MODEL",default).strip()
    if model.lower().endswith(("-cloud",":cloud")):
        raise ValueError("Choose a locally installed model.")
    candidates=inspect(rows)
    selected=[]
    previous=prior.get("model_seen",{})
    seen={}
    fingerprints={i:digest(r) for i,r in rows.items()}
    if model:
        prompt=(folder/"intelligence.md").read_text(encoding="utf-8")
        # Review changed material first, then rotate through unchanged sources.
        source_ids=[i for i,r in rows.items() if r["kind"] in NOTES]
        start=prior.get("offset",0)%max(1,len(source_ids))
        rotated=source_ids[start:]+source_ids[:start]
        selected=sorted(rotated,key=lambda i:previous.get(i)==fingerprints[i])[:40]
        response=ask(model,{i:rows[i] for i in selected},prompt)
        if not isinstance(response,list):
            raise ValueError("Malformed model response")
        accepted=[]
        for f in response[:12]:
            if not isinstance(f,dict) or f.get("kind") not in TYPES or not isinstance(f.get("text"),str):
                continue
            ids=f.get("ids")
            if not isinstance(ids,list) or not ids or not all(isinstance(i,str) and i in selected for i in ids):
                continue
            if f["kind"]!=TYPES[2] and len(set(ids))<2:
                continue
            if f["text"].strip():
                accepted.append(dict(kind=f["kind"],text=f["text"].strip()[:600],ids=list(dict.fromkeys(ids))[:6],ai=True))
        if response and not accepted:
            raise ValueError("No valid model citations. Check intelligence.md.")
        candidates=accepted+candidates
        seen={i:fingerprints[i] if i in selected else previous.get(i,"") for i in source_ids}
    return dict(mode="AI + rules" if model else "Local rules",selected=len(selected),
                offset=prior.get("offset",0)+len(selected),findings=candidates,
                fingerprints=fingerprints,model_seen=seen)


def read(folder, name):
    path=folder/name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def store(folder, name, data):
    tmp=folder/(name+".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(folder/name)


def suggestion_id(kind, ids):
    return key("suggestion",kind+" ".join(sorted(ids)))


def propose(folder, data, kind, text, ids, by):
    """Hold a connection an agent noticed. It shows as Suggested until a person decides."""
    rows=eligible(data)
    if kind not in TYPES:
        raise ValueError("kind must be one of: "+", ".join(TYPES))
    if not isinstance(text,str) or not 10<=len(text.strip())<=600:
        raise ValueError("text needs 10 to 600 characters: the observation and what a person should check.")
    if not isinstance(ids,list) or not all(isinstance(i,str) for i in ids):
        raise ValueError("keys must be a list of record Keys.")
    ids=list(dict.fromkeys(ids))
    if not (1 if kind==TYPES[2] else 2)<=len(ids)<=6 or not all(i in rows for i in ids):
        raise ValueError("Cite 2 to 6 existing Keys: accounts, contacts, sources, topics or work items from your tools. A knowledge gap needs one.")
    ident=suggestion_id(kind,ids)
    if ident in read(folder,"decisions.json"):
        raise ValueError("A person already decided on this suggestion.")
    held=read(folder,"proposals.json")
    if ident not in held and len(held)>=200:
        raise ValueError("200 suggestions are waiting. Review some before adding more.")
    held[ident]=dict(kind=kind,text=" ".join(text.split()),ids=ids,by=" ".join(str(by).split())[:60],
                     digests={i:digest(rows[i]) for i in ids})
    store(folder,"proposals.json",held)
    return ident


def decide(folder, item, accept, by):
    """A person confirms or dismisses a suggestion. Either way it stops being suggested."""
    by=" ".join(str(by).split())
    if not by or len(by)>100:
        raise ValueError("Enter your name.")
    kind=item["title"].split(" — ")[0]
    decisions=read(folder,"decisions.json")
    decisions[item["id"]]=dict(accepted=bool(accept),by=by,kind=kind,ids=item["links"],
                               on=datetime.now(timezone.utc).date().isoformat(),
                               text=item["body"].partition("\n\n")[2])
    store(folder,"decisions.json",decisions)
    held=read(folder,"proposals.json")
    if held.pop(item["id"],None):
        store(folder,"proposals.json",held)


def connect(rows, folder):
    """Add confirmed relationships to the graph, each with who confirmed it and why."""
    by_id={n["id"]:n for n in rows}
    for d in read(folder,"decisions.json").values():
        if not d["accepted"] or d["kind"]!=TYPES[0] or not all(i in by_id for i in d["ids"]):
            continue
        first=by_id[d["ids"][0]]
        for other in d["ids"][1:]:
            if other in first["links"] or first["id"] in by_id[other]["links"]:
                continue
            first["links"].append(other)
            first.setdefault("why",{})[other]=f"Confirmed by {d['by']} on {d['on']}. {d['text']}"


def suggestions(data, report, folder=None):
    rows=eligible(data)
    seen=set(read(folder,"decisions.json")) if folder else set()
    held=list(read(folder,"proposals.json").values()) if folder else []
    for item in held+report.get("findings",[]):
        ids=item["ids"]
        prints=item.get("digests") or report["fingerprints"]
        if not all(i in rows and digest(rows[i])==prints.get(i) for i in ids):
            continue
        ident=suggestion_id(item["kind"],ids)
        if ident in seen:
            continue
        seen.add(ident)
        source="Suggested by "+item["by"] if item.get("by") else "AI draft" if item.get("ai") else "Rule match"
        yield node("Task",ident,item["kind"]+" — "+" / ".join(rows[i]["title"][:48] for i in ids[:2]),
                   source+"\n\n"+item["text"],ids,"Suggested")
