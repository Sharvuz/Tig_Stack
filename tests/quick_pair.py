"""Test one-line pairing against a disposable Portal without touching an ESXi host."""
import hashlib
import io
import os
from pathlib import Path
import secrets
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock, patch
import zipfile

tmp = tempfile.TemporaryDirectory()
os.environ['PORTAL_DATA_DIR'] = tmp.name
from app import app, db
import connector

app.config.update(TESTING=True, PREFERRED_URL_SCHEME="https")
base = "https://portal.example.test"
client = app.test_client()
client.get("/register", base_url=base)
with client.session_transaction(base_url=base) as s:
    csrf = s["csrf"]
assert client.post("/register", base_url=base, data={
    "username":"alice", "password":secrets.token_urlsafe(16), "csrf":csrf
}).status_code == 302
page = client.get("/", base_url=base)
assert b'pairCommand' in page.data and b'quick.js' in page.data
with client.session_transaction(base_url=base) as s:
    headers = {"X-CSRF-Token":s["csrf"]}


def pair(label):
    r = client.post("/api/space/pair", base_url=base, headers=headers,json={"label":label})
    assert r.status_code == 200
    return r.json


data = pair("Lab")
anonymous = app.test_client()
url = "/api/connector/"+data["wheel"]
wheel = anonymous.get(url, base_url=base).data
assert hashlib.sha256(wheel).hexdigest() == data["sha256"]
assert data["code"].encode() not in wheel
assert anonymous.get(url, base_url="http://portal.example.test").status_code == 426
with zipfile.ZipFile(io.BytesIO(wheel)) as f:
    assert not f.testzip()
    assert "tig_esxi/connector.py" in f.namelist()
    assert b"Requires-Dist: pyvmomi" in f.read("tig_esxi-1.0.0.dist-info/METADATA")

def post(url, json, headers, **kw):
    assert url.startswith(base+"/api/connector/")
    r = anonymous.post(url[len(base):], base_url=base, json=json, headers=headers)
    return SimpleNamespace(status_code=r.status_code, json=r.get_json)

class Stop(Exception):
    pass

cert = b"test-certificate"
answers = ["192.0.2.4", hashlib.sha256(cert).hexdigest()[-12:], "reader", ""]
with patch.dict(os.environ, TIG_PORTAL_ORIGIN=base,TIG_PAIR_CODE=data["code"]), \
     patch.object(connector.requests,"post",side_effect=post), \
     patch.object(connector.ssl,"get_server_certificate",return_value="test"), \
     patch.object(connector.ssl,"PEM_cert_to_DER_cert",return_value=cert), \
     patch.object(Path,"home",return_value=Path(tmp.name)), \
     patch("builtins.input",side_effect=answers), \
     patch.object(connector.getpass,"getpass",return_value="fake-esxi-pass") as secret, \
     patch.object(connector.cloud,"connect"), patch.object(connector,"Disconnect"), \
     patch.object(connector.cloud,"objects",return_value=(Mock(),SimpleNamespace(name="mock"))), \
     patch.object(connector.cloud,"inventory",return_value={"machines":[]}), \
     patch.object(connector.time,"sleep",side_effect=Stop):
    try:
        connector.run()
    except Stop:
        pass
    secret.assert_called_once_with("Mật khẩu ESXi: ")
    assert "TIG_PAIR_CODE" not in os.environ
    assert "fake-esxi-pass" not in next((Path(tmp.name)/".tig-connector").glob("*.json")).read_text()
    with patch("builtins.input", side_effect=[base, *answers[:2], "", "reader", ""]):
        try:
            connector.run()
        except Stop:
            pass
    assert secret.call_count == 2 and secret.call_args == (("Mật khẩu ESXi: ",), {})
state = client.get("/api/space", base_url=base).json["hosts"][0]
assert state["online"] and state["id"] == data["id"]
assert post(base+"/api/connector/claim",{},{"Authorization":"Bearer "+data["code"]}).status_code==401
expired=pair("Expired")
with db() as c:
    c.execute("UPDATE private_hosts SET seen=0 WHERE id=?",(expired["id"],))
assert post(base+"/api/connector/claim",{},{"Authorization":"Bearer "+expired["code"]}).status_code==401
print("PASS HTTPS wheel, automatic owner pairing, credentials stay local, first poll, expiry and replay")
