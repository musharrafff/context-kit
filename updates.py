"""Portable, read-only map scheduler and loopback dashboard."""
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import secrets
import threading
import time
import webbrowser
import intelligence


def stamp(t):
    return datetime.fromtimestamp(t,timezone.utc).isoformat(timespec="milliseconds")


def read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def store(path, obj):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(path)


@contextmanager
def exclusive(folder):
    folder.mkdir(parents=True,exist_ok=True)
    with (folder/".writer.lock").open("a+b") as f:
        try:
            if os.name=="nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as e:
            raise RuntimeError("An update is already running.") from e
        yield


def intervals(cfg):
    result={}
    for job,default in [("refresh",6),("review",24)]:
        hours=cfg.get(job+"_hours",default)
        if type(hours)!=int or not 1<=hours<=8760:
            raise ValueError(f"{job}_hours must be 1–8760.")
        result[job]=hours*3600
    return result


class Worker:
    def __init__(self,folder,config,refresh,review,edit=None,actions=None):
        self.edit=edit
        # Local changes the live pages may ask for, by route name.
        self.actions={"assignment":edit,**(actions or {})} if edit else {}
        self.folder=folder
        self.config=config
        self.jobs={"refresh":refresh,"review":review}
        self.lock=threading.Lock()
        self.path=folder/"schedule.json"
        self.active=""

    def status(self):
        state=read(self.path)
        periods=intervals(read(self.config))
        version=self.folder/"version.txt"
        return dict(state,active=self.active,version=version.read_text() if version.exists() else None,
                    next={job:max(state.get(job,0)+d,state.get(job+"_retry",0))
                          for job,d in periods.items()})

    def tick(self, force=None):
        if not self.lock.acquire(blocking=False):
            raise RuntimeError("Already updating")
        try:
            with exclusive(self.folder):
                state=read(self.path)
                due=self.status()["next"]
                for job,fn in self.jobs.items():
                    if force and job!=force:
                        continue
                    if not force and due[job]>time.time():
                        continue
                    if job=="review" and state.get("refresh_error") and not force:
                        continue
                    self.active=job
                    try:
                        fn()
                    except Exception as e:
                        state[job+"_error"]=type(e).__name__
                        state[job+"_retry"]=time.time()+900
                        store(self.path,state)
                        raise
                    state[job]=time.time()
                    state.pop(job+"_error",None)
                    state.pop(job+"_retry",None)
                    store(self.path,state)
        finally:
            self.active=""
            self.lock.release()

    def update(self):
        """Everything now: read all sources, rebuild every copy, then look for connections."""
        self.tick("refresh")
        self.tick("review")


def analyze(folder,render):
    graph=read(folder/"graph.json")
    if not graph:
        raise ValueError("Refresh the map first.")
    rows=[r for r in graph["nodes"] if not r["id"].startswith("suggestion-")]
    report=intelligence.review(rows,folder,read(folder/"review.json"))
    report["reviewed"]=stamp(time.time())
    render(graph,rows,report)
    store(folder/"review.json",report)
    print(report["mode"],len(report["findings"]),"suggestions",flush=True)


def make_server(worker,port=0):
    token=secrets.token_urlsafe(32)
    base="/"+token+"/"
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def reply(self,status,obj,mime="application/json"):
            body=(json.dumps(obj) if mime=="application/json" else obj).encode()
            self.send_response(status)
            self.send_header("Content-Type",mime+"; charset=utf-8")
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("X-Frame-Options","DENY")
            self.end_headers()
            self.wfile.write(body)

        def allowed(self):
            return self.headers.get("Host")=="127.0.0.1:"+str(self.server.server_port)

        def do_GET(self):
            if not self.allowed():
                return self.reply(403,{})
            if self.path==base:
                page=(worker.folder/"map.html").read_text(encoding="utf-8")
                return self.reply(200,page,"text/html")
            if self.path==base+"workspace.html":
                return self.reply(200,(worker.folder/"workspace.html").read_text(encoding="utf-8"),"text/html")
            if self.path==base+"status":
                return self.reply(200,worker.status())
            self.reply(404,{})

        def do_POST(self):
            if not self.allowed() or self.headers.get("Origin")!=self.server.origin or self.headers.get("X-Context-Kit")!="1":
                return self.reply(403,{})
            action=worker.actions.get(self.path.removeprefix(base))
            if action:
                if self.headers.get_content_type()!="application/json":
                    return self.reply(415,{})
                try:
                    size=int(self.headers.get("Content-Length","0"))
                    if not 0<size<=16384:
                        return self.reply(413,{})
                    body=json.loads(self.rfile.read(size))
                    if not worker.lock.acquire(blocking=False):
                        return self.reply(409,{"error":"Update in progress. Retry shortly."})
                    try:
                        with exclusive(worker.folder):
                            action(body)
                    finally:
                        worker.lock.release()
                except (ValueError,RuntimeError,RecursionError) as exc:
                    return self.reply(409,{"error":str(exc)})
                except Exception:
                    return self.reply(503,{"error":"Check the worker and refresh before retrying."})
                return self.reply(200,{"saved":True})
            if self.path!=base+"refresh":
                return self.reply(404,{})
            try:
                worker.update()
            except Exception:
                return self.reply(503,{"error":"Refresh unavailable. Check the worker or retry shortly."})
            self.reply(200,worker.status())

    server=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    server.origin=f"http://127.0.0.1:{server.server_port}"
    server.url=server.origin+base
    return server


def serve(worker,launch,workspace=False):
    def check():
        try:
            worker.tick()
        except Exception as e:
            print("Update failed:",type(e).__name__,"Check settings and connectivity.",flush=True)
    check()
    if not (worker.folder/"map.html").exists():
        raise RuntimeError("No map available. Run refresh for details.")
    server=make_server(worker)
    print("Live map (keep this URL private)",server.url,flush=True)
    if launch:
        webbrowser.open(server.url+("workspace.html" if workspace else ""))
    stop=threading.Event()
    def poll():
        while not stop.wait(30):
            check()
    thread=threading.Thread(target=poll,daemon=True)
    thread.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        thread.join()
