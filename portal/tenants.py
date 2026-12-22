"""Account-scoped, outbound-only ESXi connectors."""
import base64
import hashlib
import io
import json
import os
import re
import secrets
import time
import zipfile
from pathlib import Path

from flask import Response, abort, request, session, send_file


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def secure():
    return request.is_secure or request.headers.get("X-Forwarded-Proto")=="https" or request.host==os.getenv("TIG_FUNNEL_HOST")


def payload():
    data=request.get_json(silent=True)
    if not isinstance(data,dict):
        abort(400)
    return data


WHEEL = "tig_esxi-1.0.0-py3-none-any.whl"


def installer(root):
    """Build a deterministic pure Python wheel from a fixed list of public files."""
    root = Path(root)
    info = "tig_esxi-1.0.0.dist-info"
    requirements = (root / "requirements.txt").read_text().splitlines()
    metadata = "Metadata-Version: 2.1\nName: tig-esxi\nVersion: 1.0.0\nRequires-Python: >=3.10\n"
    metadata += "".join(f"Requires-Dist: {dep}\n" for dep in requirements
                        if dep and not dep.startswith("gunicorn"))
    files = {
        "tig_esxi/__init__.py": b"",
        "tig_esxi/cloud.py": (root / "cloud.py").read_bytes(),
        "tig_esxi/connector.py": (root / "connector.py").read_bytes(),
        f"{info}/METADATA": metadata.encode(),
        f"{info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: TIG\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    records = []
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,"w") as z:
        for name,data in files.items():
            signature = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
            records.append(f"{name},sha256={signature},{len(data)}\n")
            z.writestr(zipfile.ZipInfo(name), data)
        records.append(f"{info}/RECORD,,\n")
        z.writestr(zipfile.ZipInfo(f"{info}/RECORD"), "".join(records))
    return stream.getvalue()


def install(app,db,find_user,csrf_check):
    package=installer(app.root_path)
    checksum=hashlib.sha256(package).hexdigest()

    @app.get("/api/connector/" + WHEEL)
    def download_installer():
        if not secure():
            abort(Response("HTTPS required",status=426))
        return send_file(io.BytesIO(package),mimetype="application/octet-stream",
                         as_attachment=True,download_name=WHEEL)

    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS private_hosts(
          id TEXT PRIMARY KEY,owner INTEGER NOT NULL,label TEXT NOT NULL,secret TEXT UNIQUE,
          paired INTEGER DEFAULT 0,seen INTEGER,report TEXT,job TEXT,result TEXT);
        """)

    def current():
        user=find_user("username",session.get("username"))
        if not user:
            abort(401)
        if not secure():
            abort(Response("HTTPS required",status=426))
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
            hosts=[]
            for h in c.execute("SELECT * FROM private_hosts WHERE owner=?",(uid,)):
                hosts.append(dict(id=h["id"],label=h["label"],paired=bool(h["paired"]),
                    online=bool(h["paired"] and time.time()-h["seen"]<45),
                    report=json.loads(h["report"] or "{}"),pending=bool(h["job"]),result=h["result"]))
            return {"hosts":hosts}

    @app.post("/api/space/<op>")
    def manage(op):
        user=current()
        uid=user["id"]
        b=payload()
        now=int(time.time())
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            if op not in ("pair","unpair","job"):
                abort(404)
            if op=="pair":
                label=b.get("label")
                if not isinstance(label,str) or not 1<=len(label.strip())<=48:
                    abort(400)
                c.execute("DELETE FROM private_hosts WHERE paired=0 AND seen<?",(now-300,))
                if c.execute("SELECT count(*) FROM private_hosts WHERE owner=?",(uid,)).fetchone()[0]>=5:
                    abort(409)
                code=secrets.token_urlsafe(24)
                host_id=secrets.token_hex(16)
                c.execute("INSERT INTO private_hosts(id,owner,label,secret,seen) VALUES(?,?,?,?,?)",
                          (host_id,uid,label.strip(),digest(code),now))
                return {"code":code,"sha256":checksum,"id":host_id,"wheel":WHEEL}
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
            elif not any(m.get("id")==b.get("id") and m.get("name")==name and (m.get("managed") is True or (action in ("start","shutdown") and m.get("powerAllowed") is True))
                         for m in json.loads(h["report"])["machines"]):
                abort(403)
            job=dict(action=action,name=name,id=b.get("id"),until=now+60)
            if action=="create":
                for field,choices in (("cores",(1,2)), ("ram",(1024,2048,4096)), ("size",(8,12,16,20))):
                    value=b.get(field,choices[0])
                    if type(value) is not int or value not in choices:
                        abort(400)
                    job[field]=value
            c.execute("UPDATE private_hosts SET job=?,result=NULL WHERE id=?",(json.dumps(job),host_id))
            return {"ok":True}

    @app.post("/api/connector/<action>")
    def sync(action):
        if not secure() or (request.content_length or 0)>131072:
            abort(400)
        auth=request.headers.get("Authorization","")
        if not auth.startswith("Bearer ") or len(auth)>100:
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
                account=c.execute("SELECT username FROM users WHERE id=?",(h["owner"],)).fetchone()
                if not account:
                    abort(401)
                return {"token":key,"id":h["id"],"account":account[0]}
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
            if job and report.get("write") is not True:
                job=None
                result="error"
            if job:
                result="sent"
            if result not in ("sent","ok","error","expired",None):
                abort(400)
            c.execute("UPDATE private_hosts SET report=?,seen=?,job=NULL,result=? WHERE id=?",
                      (json.dumps(report),now,result,h["id"]))
            return {"job":job}
