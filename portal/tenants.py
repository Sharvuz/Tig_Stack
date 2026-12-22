"""Tenant grants on the lab host and outbound-only private ESXi connectors."""
import hashlib
import io
import json
import os
import re
import secrets
import time
import zipfile
from contextlib import closing
from pathlib import Path

from flask import abort, request, session, send_file
from pyVmomi import vim, vmodl
import cloud


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def secure():
    return request.is_secure or request.headers.get("X-Forwarded-Proto")=="https" or request.host==os.getenv("TIG_FUNNEL_HOST")


def payload():
    data=request.get_json(silent=True)
    if not isinstance(data,dict):
        abort(400)
    return data


def lab_session(grant):
    with closing(cloud.cache()) as c:
        return c.execute("SELECT ticket,expiry FROM tickets WHERE id=?",(grant,)).fetchone()


def install(app,db,find_user,csrf_check):
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS tenant_vms(uuid TEXT PRIMARY KEY NOT NULL,name TEXT UNIQUE,owner INTEGER UNIQUE NOT NULL);
        CREATE TABLE IF NOT EXISTS lab_grants(owner INTEGER PRIMARY KEY, enabled INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS lab_service(id INTEGER PRIMARY KEY, ref TEXT);
        CREATE TABLE IF NOT EXISTS private_hosts(
          id TEXT PRIMARY KEY,owner INTEGER NOT NULL,label TEXT NOT NULL,secret TEXT UNIQUE,
          paired INTEGER DEFAULT 0,seen INTEGER,report TEXT,job TEXT,result TEXT);
        """)

    def current():
        user=find_user("username",session.get("username"))
        if not user:
            abort(401)
        if not secure():
            abort(426)
        if request.method=="POST":
            csrf_check()
        return user

    @app.get("/api/space/connector.zip")
    def download():
        current()
        data=io.BytesIO()
        with zipfile.ZipFile(data,"w",zipfile.ZIP_DEFLATED) as z:
            for f in ("connector.py","cloud.py","requirements.txt","CONNECTOR.md"):
                z.write(Path(app.root_path)/f,f)
        data.seek(0)
        return send_file(data,mimetype="application/zip",as_attachment=True,download_name="TIG-Connector.zip")

    @app.get("/api/space")
    def state():
        user=current()
        uid=user["id"]
        with db() as c:
            row=c.execute("SELECT ref FROM lab_service WHERE id=1").fetchone()
            service=lab_session(row[0]) if row else None
            allowed=c.execute("SELECT enabled FROM lab_grants WHERE owner=?",(uid,)).fetchone()
            hosts=[]
            for h in c.execute("SELECT * FROM private_hosts WHERE owner=?",(uid,)):
                hosts.append(dict(id=h["id"],label=h["label"],paired=bool(h["paired"]),
                    online=bool(h["paired"] and time.time()-h["seen"]<45),
                    report=json.loads(h["report"] or "{}"),pending=bool(h["job"]),result=h["result"]))
            result=dict(hosts=hosts,enabled=bool(allowed and allowed[0]),expires=service[1] if service else 0)
            if cloud.admin(user):
                result["members"]=[dict(r) for r in c.execute("""SELECT username,enabled,name FROM lab_grants
                 JOIN users ON users.id=lab_grants.owner LEFT JOIN tenant_vms ON tenant_vms.owner=users.id""")]
            return result

    @app.post("/api/space/<op>")
    def manage(op):
        user=current()
        uid=user["id"]
        b=payload()
        now=int(time.time())
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            if op in ("grant","revoke","open","close"):
                if not cloud.admin(user):
                    abort(403)
                if op in ("open","close"):
                    ref=session.get("cloud")
                    if op=="open" and (not ref or not lab_session(ref)):
                        abort(401)
                    c.execute("INSERT OR REPLACE INTO lab_service VALUES(1,?)",(ref if op=="open" else None,))
                else:
                    name=b.get("username")
                    if not isinstance(name,str):
                        abort(400)
                    target=c.execute("SELECT id FROM users WHERE username=?",(name.strip().lower(),)).fetchone()
                    if not target or target[0]==uid:
                        abort(404)
                    c.execute("INSERT OR REPLACE INTO lab_grants VALUES(?,?)",(target[0],int(op=="grant")))
                return {"ok":True}
            if op=="pair":
                label=b.get("label")
                if not isinstance(label,str) or not 1<=len(label.strip())<=48:
                    abort(400)
                c.execute("DELETE FROM private_hosts WHERE paired=0 AND seen<?",(now-300,))
                if c.execute("SELECT count(*) FROM private_hosts WHERE owner=?",(uid,)).fetchone()[0]>=5:
                    abort(409)
                code=secrets.token_urlsafe(24)
                c.execute("INSERT INTO private_hosts(id,owner,label,secret,seen) VALUES(?,?,?,?,?)",
                          (secrets.token_hex(16),uid,label.strip(),digest(code),now))
                return {"code":code}
            host_id=b.get("host")
            if not isinstance(host_id,str):
                abort(400)
            h=c.execute("SELECT * FROM private_hosts WHERE id=? AND owner=?",(host_id,uid)).fetchone()
            if not h:
                abort(404)
            if op=="unpair":
                c.execute("DELETE FROM private_hosts WHERE id=? AND owner=?",(host_id,uid))
                return {"ok":True}
            if op!="job":
                abort(404)
            if not h["paired"] or now-h["seen"]>=45 or h["job"] or h["result"]=="sent":
                abort(409)
            if json.loads(h["report"]).get("write") is not True:
                abort(403)
            action=b.get("action")
            name=b.get("name")
            if action not in ("create","delete","start","shutdown") or not isinstance(name,str):
                abort(400)
            if action=="create":
                if not re.fullmatch("[A-Za-z][A-Za-z0-9_-]{2,47}",name):
                    abort(400)
            elif not any(m.get("id")==b.get("id") and m.get("name")==name and m.get("managed") is True
                         for m in json.loads(h["report"])["machines"]):
                abort(403)
            job=dict(action=action,name=name,id=b.get("id"),cores=1,ram=1024,size=8,until=now+60)
            c.execute("UPDATE private_hosts SET job=?,result=NULL WHERE id=?",(json.dumps(job),host_id))
            return {"ok":True}

    @app.post("/api/lab/<action>")
    def lab(action):
        uid=current()["id"]
        b=payload()
        if action not in ("list","create","delete","start","shutdown"):
            abort(404)
        si=None
        try:
            with db() as c:
                if action!="list":
                    c.execute("BEGIN IMMEDIATE")
                if not c.execute("SELECT 1 FROM lab_grants WHERE owner=? AND enabled=1",(uid,)).fetchone():
                    abort(403)
                row=c.execute("SELECT ref FROM lab_service WHERE id=1").fetchone()
                token=lab_session(row[0]) if row else None
                if not token:
                    abort(503)
                owned=c.execute("SELECT uuid,name FROM tenant_vms WHERE owner=?",(uid,)).fetchone()
                if action=="list" and not owned:
                    return {"machines":[]}
                if action=="create":
                    if not isinstance(b.get("name"),str) or len(b["name"])>28:
                        abort(400)
                    b.update(cores=1,ram=1024,size=8)
                elif action!="list" and (not owned or tuple(owned)!=(b.get("id"),b.get("name"))):
                    abort(403)
                si=cloud.connect(sessionId=token[0])
                dc,host=cloud.objects(si)
                if action=="list":
                    items=cloud.inventory(host,c)["machines"]
                    return {"machines":[dict(m,managed=True) for m in items if (m["id"],m["name"])==tuple(owned)]}
                return cloud.change(action,b,dc,host,c,owner=uid)
        except vim.fault.NoPermission:
            abort(403)
        except (vmodl.MethodFault,OSError,IndexError,AttributeError):
            abort(502)
        finally:
            if si:
                si._stub.DropConnections()

    @app.post("/api/connector/<action>")
    def sync(action):
        if not secure() or (request.content_length or 0)>131072:
            abort(400)
        auth=request.headers.get("Authorization","")
        if not auth.startswith("Bearer "):
            abort(401)
        now=int(time.time())
        b=payload()
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            h=c.execute("SELECT * FROM private_hosts WHERE secret=?",(digest(auth[7:]),)).fetchone()
            if not h:
                abort(401)
            if action=="claim":
                if h["paired"] or now-h["seen"]>300:
                    abort(401)
                key=secrets.token_urlsafe(32)
                c.execute("UPDATE private_hosts SET paired=1,secret=?,seen=0 WHERE id=?",(digest(key),h["id"]))
                return {"token":key,"id":h["id"]}
            if action!="poll" or not h["paired"]:
                abort(401)
            report=b.get("report")
            if not isinstance(report,dict) or not isinstance(report.get("machines"),list) or not all(isinstance(m,dict) for m in report["machines"]):
                abort(400)
            job=json.loads(h["job"] or "null")
            result=b.get("result") or h["result"]
            if job and job["until"]<now:
                result="expired"
                job=None
            if job:
                result="sent"
            if result not in ("sent","ok","error","expired",None):
                abort(400)
            c.execute("UPDATE private_hosts SET report=?,seen=?,job=NULL,result=? WHERE id=?",
                      (json.dumps(report),now,result,h["id"]))
            return {"job":job}
