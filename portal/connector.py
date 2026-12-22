"""Interactive connector. No inbound listener, shell commands or server-selected targets."""
import getpass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import time
from urllib.parse import urlsplit

import requests
from pyVim.connect import Disconnect
if __package__:
    from . import cloud
else:
    import cloud


def post(base,action,key,body):
    r=requests.post(base+"/api/connector/"+action,json=body,timeout=15,
                    headers={"Authorization":"Bearer "+key},allow_redirects=False)
    if r.status_code in (401,403):
        raise SystemExit("Mã không hợp lệ, đã hết hạn hoặc đã ngắt kết nối.")
    if r.status_code!=200:
        raise RuntimeError("HTTP "+str(r.status_code))
    return r.json()


def run():
    os.umask(0o077)
    code=os.environ.pop("TIG_PAIR_CODE","")
    base=(os.environ.pop("TIG_PORTAL_ORIGIN","") or input("HTTPS Portal: ")).strip().rstrip("/")
    url=urlsplit(base)
    if url.scheme!="https" or not url.hostname or url.username or url.password or url.path or url.query or url.fragment:
        raise SystemExit("Cần URL gốc HTTPS.")
    host=str(ipaddress.IPv4Address(input("IPv4 ESXi trong mạng của bạn: ").strip()))
    cert=ssl.get_server_certificate((host,443),timeout=8)
    pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert)).hexdigest()
    print("SHA-256 ESXi:",pin)
    print("Đối chiếu với Host Client trước khi tiếp tục.")
    if input("Nhập 12 ký tự cuối đã kiểm tra: ").strip().lower()!=pin[-12:]:
        raise SystemExit("Chưa xác nhận chứng chỉ.")
    root=Path.home()/".tig-connector"
    root.mkdir(mode=0o700,exist_ok=True)
    slot=hashlib.sha256((base+"|"+host+"|"+pin).encode()).hexdigest()
    path=root/(slot+".json")
    if path.exists() and not code and input("Dùng lại kết nối cũ? [Y/n] ").lower()!="n":
        state=json.loads(path.read_text())
    else:
        if path.exists() and input("Host này đã được ghép. Thay kết nối cục bộ? Gõ YES: ")!="YES":
            raise SystemExit("Đã giữ kết nối cũ.")
        state=post(base,"claim",code or getpass.getpass("Mã ghép 5 phút: ").strip(),{})
        if not isinstance(state.get("id"),str) or not re.fullmatch("[0-9a-f]{32}",state["id"]):
            raise SystemExit("Liên kết không hợp lệ.")
        path.write_text(json.dumps(state))
    print("Portal:",base," | Tài khoản:",state.get("account","đã ghép trước đây"))
    print("Nếu đây không phải tài khoản của bạn, nhấn Ctrl+C để dừng.")
    cloud.HOST,cloud.PIN=host,pin
    user=input("Tài khoản ESXi: ").strip()
    db=None
    si=cloud.connect(user=user,pwd=getpass.getpass("Mật khẩu ESXi: "))
    try:
        dc,h=cloud.objects(si)
        print("Host:",h.name)
        db=sqlite3.connect(root/(slot+"-"+state["id"]+".db"))
        db.execute("CREATE TABLE IF NOT EXISTS cloud_vms(uuid TEXT PRIMARY KEY,name TEXT NOT NULL)")
        write=input("Bật quyền quản lý VM trong phiên này? Gõ YES, mặc định chỉ đọc: ")=="YES"
        power_ids=set()
        if write:
            existing=[v for v in h.vm if v.summary.config and v.summary.config.instanceUuid and not v.config.template]
            for i,v in enumerate(existing,1):
                print(i,v.name)
            selected=input("Cho phép bật/tắt mềm VM có sẵn nào? Nhập số cách nhau bằng dấu cách hoặc Enter để bỏ qua: ").split()
            if any(not n.isdecimal() or not 1<=int(n)<=len(existing) for n in selected):
                raise SystemExit("Lựa chọn không hợp lệ.")
            power_ids={existing[int(n)-1].summary.config.instanceUuid for n in selected}
            stores=[d.name for d in h.datastore if d.summary.accessible]
            networks=[n.name for n in h.network]
            print("Datastore:",stores,"Mạng:",networks)
            cloud.STORE=input("Datastore: ").strip()
            cloud.NET=input("Mạng: ").strip()
            if cloud.STORE not in stores or cloud.NET not in networks:
                raise SystemExit("Sai datastore hoặc mạng.")
        print("Đang đồng bộ. Ctrl+C để kết thúc.")
        result=None
        while True:
            report=cloud.inventory(h,db)
            report["write"]=write
            for m in report["machines"]:
                m["powerAllowed"]=m["id"] in power_ids
            try:
                response=post(base,"poll",state["token"],dict(report=report,result=result))
            except (requests.RequestException,RuntimeError) as err:
                print("Chưa kết nối Portal:",type(err).__name__)
                time.sleep(10)
                continue
            job=response.get("job")
            result=None
            if job:
                result="error"
                if write and job.get("action") in ("create","start","shutdown","delete") and job.get("until",0)>=time.time():
                    try:
                        with db:
                            cloud.change(job["action"],job,dc,h,db,power_ids)
                        result="ok"
                    except Exception as err:
                        print("Lỗi tác vụ:",type(err).__name__)
                continue
            time.sleep(10)
    finally:
        if db is not None:
            db.close()
        Disconnect(si)


if __name__=="__main__":
    try:
        run()
    except KeyboardInterrupt:
        pass
    except Exception as err:
        raise SystemExit("Đã dừng. Kiểm tra ESXi và kết nối: "+type(err).__name__)
