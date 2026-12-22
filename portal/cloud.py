"""Standalone ESXi. Session references are local to this container."""
import os
import re
import secrets
import sqlite3
import ssl
import tempfile
import time
from contextlib import closing

from flask import abort, request, session
from pyVim.connect import SmartConnect, Disconnect
from pyVmomi import vim, vmodl

HOST = "192.168.1.54"
PIN = os.getenv("TIG_HOST_SHA256", "")
STORE = "TIG-VMFS-Data"
NET = "VM Network"
CACHE = os.path.join("/dev/shm" if os.path.isdir("/dev/shm") else tempfile.gettempdir(), "tig-cloud-sessions.db")


def admin(user):
    return user is not None and user["username"] == "admin" and str(user["id"]) == os.getenv("TIG_ADMIN_ID")


def cache():
    c = sqlite3.connect(CACHE, timeout=5, isolation_level=None)
    c.execute("CREATE TABLE IF NOT EXISTS tickets (id TEXT PRIMARY KEY, ticket TEXT, expiry INTEGER)")
    c.execute("DELETE FROM tickets WHERE expiry<=?", (time.time(),))
    return c


def connect(**kw):
    if not re.fullmatch("[0-9a-f]{64}", PIN):
        abort(503)
    # pyVmomi checks the pinned host certificate on each new SOAP connection.
    return SmartConnect(host=HOST, sslContext=ssl._create_unverified_context(),
                        thumbprint=PIN, httpConnectionTimeout=7, **kw)


def forget():
    key = session.pop("cloud", None)
    if key:
        with closing(cache()) as c:
            old = c.execute("SELECT ticket FROM tickets WHERE id=?", (key,)).fetchone()
            c.execute("DELETE FROM tickets WHERE id=?", (key,))
        if old:
            try:
                Disconnect(connect(sessionId=old[0]))
            except Exception:
                pass  # Local revocation already completed.


def objects(si):
    content = si.RetrieveContent()
    if not content.sessionManager.currentSession:
        abort(401)
    dc = content.rootFolder.childEntity[0]
    host = dc.hostFolder.childEntity[0].host[0]
    return dc, host


def inventory(host, conn):
    summary = host.summary
    hw, usage = summary.hardware, summary.quickStats
    def percent(value, total):
        return round(100 * value / total, 1) if value is not None and total else None
    stores = []
    for ds in host.datastore:
        s = ds.summary
        if s.accessible:
            stores.append(dict(name=s.name, free=round(s.freeSpace / 2**30, 2),
                               total=round(s.capacity / 2**30, 2)))
    managed = dict(conn.execute("SELECT uuid,name FROM cloud_vms"))
    machines = []
    for vm in host.vm:
        s = vm.summary
        if not s.config:
            continue
        uid, name = s.config.instanceUuid, s.config.name
        machines.append(dict(id=uid, name=name, ip=s.guest.ipAddress if s.guest else None,
            power=str(s.runtime.powerState), cores=s.config.numCpu, ram=s.config.memorySizeMB,
            cpu=s.quickStats.overallCpuUsage, memory=s.quickStats.hostMemoryUsage,
            disk=round(s.storage.committed / 2**30, 2) if s.storage else None,
            managed=managed.get(uid) == name))
    return dict(cpu=percent(usage.overallCpuUsage, hw.cpuMhz * hw.numCpuCores),
                ram=percent(usage.overallMemoryUsage, hw.memorySize / 2**20),
                stores=stores, machines=sorted(machines, key=lambda m:m["name"]))


def specification(name, cores, ram, size, network):
    dev = vim.vm.device
    controller = dev.VirtualLsiLogicSASController(key=-100, busNumber=0, sharedBus="noSharing")
    disk = dev.VirtualDisk(key=-101, controllerKey=-100, unitNumber=0, capacityInKB=size*1024**2,
        backing=dev.VirtualDisk.FlatVer2BackingInfo(fileName=f"[{STORE}]", diskMode="persistent",
                                                    thinProvisioned=True))
    nic = dev.VirtualVmxnet3(key=-102, addressType="generated",
        backing=dev.VirtualEthernetCard.NetworkBackingInfo(deviceName=NET, network=network),
        connectable=dev.VirtualDevice.ConnectInfo(startConnected=True, connected=False,
                                                  allowGuestControl=False))
    changes = [dev.VirtualDeviceSpec(operation="add", device=d) for d in (controller,disk,nic)]
    changes[1].fileOperation = "create"
    return vim.vm.ConfigSpec(name=name, guestId="ubuntu64Guest", numCPUs=cores, memoryMB=ram,
        files=vim.vm.FileInfo(vmPathName=f"[{STORE}]"), deviceChange=changes,
        annotation="TIG Portal | Ubuntu 64-bit", firmware="efi")


def finished(task):
    for _ in range(25):
        info = task.info
        if info.state == "success":
            return info.result
        if info.state == "error":
            if isinstance(info.error, vim.fault.NoPermission):
                abort(403)
            abort(409)
        time.sleep(.4)
    abort(504)


def change(action, body, dc, host, conn, owner=None):
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    shared = owner is not None
    if action not in ("create", "delete", "start", "shutdown"):
        abort(400)
    name = body.get("name")
    if not isinstance(name,str) or not re.fullmatch("[A-Za-z][A-Za-z0-9_-]{2,47}",name):
        abort(400)
    if action == "create":
        cores, ram, size = (body.get(k) for k in ("cores","ram","size"))
        if any(type(v) is not int for v in (cores,ram,size)) or cores not in (1,2) or ram not in (1024,2048,4096) or size not in (8,12,16,20):
            abort(400)
        if shared:
            if (cores,ram,size)!=(1,1024,8):
                abort(400)
            if conn.execute("SELECT count(*) FROM tenant_vms").fetchone()[0]>=2 or conn.execute("SELECT 1 FROM tenant_vms WHERE owner=?",(owner,)).fetchone():
                abort(409)
            name=f"tig-{owner}-{name}"
        if any(v.name.lower()==name.lower() for v in host.vm):
            abort(409)
        ds = next((x for x in host.datastore if x.name==STORE),None)
        net = None if shared else next((x for x in host.network if x.name==NET),None)
        if (not shared and not net) or not ds or not ds.summary.accessible or ds.summary.freeSpace < (size+2)*2**30:
            abort(422)
        spec = specification(name,cores,ram,size,net)
        if shared:
            # No path to the management LAN from shared guest hardware.
            spec.deviceChange=list(spec.deviceChange[:2])
        vm = finished(dc.vmFolder.CreateVM_Task(config=spec, pool=host.parent.resourcePool, host=host))
        if shared:
            conn.execute("INSERT INTO tenant_vms VALUES (?,?,?)",(vm.config.instanceUuid,name,owner))
        else:
            conn.execute("INSERT INTO cloud_vms VALUES (?,?)",(vm.config.instanceUuid,name))
    else:
        uid = body.get("id")
        if not isinstance(uid,str):
            abort(400)
        allowed = (conn.execute("SELECT 1 FROM tenant_vms WHERE uuid=? AND name=? AND owner=?",(uid,name,owner))
                   if shared else conn.execute("SELECT 1 FROM cloud_vms WHERE uuid=? AND name=?",(uid,name)))
        if not allowed.fetchone():
            abort(403)
        vm = next((v for v in host.vm if v.summary.config and v.summary.config.instanceUuid==uid),None)
        if not vm or vm.name!=name or vm.config.template or vm.config.instanceUuid!=uid:
            abort(409)
        if action=="shutdown":
            if vm.runtime.powerState!="poweredOn" or vm.guest.toolsRunningStatus!="guestToolsRunning":
                abort(409)
            vm.ShutdownGuest()
            return {"ok":True}
        if vm.runtime.powerState!="poweredOff" or vm.snapshot:
            abort(409)
        disks = [d for d in vm.config.hardware.device if isinstance(d,vim.vm.device.VirtualDisk)]
        if len(disks)!=1 or not disks[0].backing.fileName.startswith(f"[{STORE}] {name}/") or vm.config.instanceUuid!=uid:
            abort(409)
        if action=="start":
            if shared and (vm.config.hardware.numCPU!=1 or vm.config.hardware.memoryMB!=1024
                           or any(isinstance(d,vim.vm.device.VirtualEthernetCard) for d in vm.config.hardware.device)):
                abort(409)
            finished(vm.PowerOnVM_Task())
            return {"ok":True}
        finished(vm.Destroy_Task())
        if shared:
            conn.execute("DELETE FROM tenant_vms WHERE uuid=? AND owner=?",(uid,owner))
        else:
            conn.execute("DELETE FROM cloud_vms WHERE uuid=?",(uid,))
    return {"ok":True}


def install(app, db, find_user, csrf_check):
    with db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS cloud_vms(uuid TEXT PRIMARY KEY NOT NULL,name TEXT NOT NULL)")

    @app.route("/api/cloud/<action>", methods=["GET","POST"])
    def cloud(action):
        if not admin(find_user("username",session.get("username"))):
            abort(403)
        if action not in ("login","disconnect","inventory","create","delete"):
            abort(404)
        if request.method != ("GET" if action=="inventory" else "POST"):
            abort(405)
        if request.method=="POST":
            csrf_check()
        if not request.is_secure and request.headers.get("X-Forwarded-Proto")!="https" and request.host!=os.getenv("TIG_FUNNEL_HOST"):
            abort(426)
        body = request.get_json(silent=True) or {}
        if not isinstance(body,dict):
            abort(400)
        si = None
        try:
            if action=="disconnect":
                forget()
                return {"ok":True}
            if action=="login":
                user,password = body.get("user"),body.get("password")
                if isinstance(user, str):
                    user = user.strip()
                if not all(isinstance(x,str) and 0<len(x)<=256 for x in (user,password)):
                    abort(400)
                forget()
                si = connect(user=user,pwd=password)
                dc,host = objects(si)
                # ESXi UserSession.key is NOT the vmware_soap_session cookie.
                ticket = si._stub.GetSessionId()
                if not ticket:
                    abort(502)
                key=secrets.token_urlsafe(32)
                with closing(cache()) as c:
                    c.execute("INSERT INTO tickets VALUES (?,?,?)",(key,ticket,time.time()+900))
                session["cloud"]=key
                return {"ok":True}
            with closing(cache()) as c:
                entry=c.execute("SELECT ticket FROM tickets WHERE id=?",(session.get("cloud"),)).fetchone()
            if not entry:
                abort(401)
            si=connect(sessionId=entry[0])
            dc,host=objects(si)
            with db() as conn:
                if action=="inventory":
                    return inventory(host,conn)
                return change(action,body,dc,host,conn)
        except vim.fault.InvalidLogin:
            return {"error": "invalid_login"}, 401
        except vim.fault.NotAuthenticated:
            forget()
            return {"error": "expired_session"}, 401
        except vim.fault.NoPermission:
            abort(403)
        except (vmodl.MethodFault,OSError,IndexError,AttributeError):
            abort(502)
        finally:
            if si:
                si._stub.DropConnections()
