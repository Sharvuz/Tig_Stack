"""Run on the Ubuntu Docker host from the project directory."""
import gzip
import json
import os
import re
import secrets
import subprocess
import sys
import time
import requests

def influx(q):
    r = requests.post("http://127.0.0.1:8086/query", data={"db":"telegraf","q":q}, timeout=8)
    r.raise_for_status()
    result = r.json()["results"][0]
    assert "error" not in result
    return result.get("series", [])

def clean(user):
    assert re.fullmatch("e2e_[0-9a-f]{20}", user)
    code = """import sqlite3,sys
with sqlite3.connect('/app/data/portal.db', timeout=15) as conn:
    conn.execute('DELETE FROM users WHERE username=?',(sys.argv[1],))
    assert not conn.execute('SELECT 1 FROM users WHERE username=?',(sys.argv[1],)).fetchone()
"""
    subprocess.run(["docker","exec","monitoring-portal","python","-c",code,user],check=True)
    influx(f"""DROP SERIES WHERE "owner"='{user}'""")
    assert not influx(f"""SHOW SERIES WHERE "owner"='{user}'""")
    print("Cleanup OK",user,flush=True)

def check(base):
    s=requests.Session()
    if base=="https://192.168.1.44":
        s.verify=".local-ca/ca.crt"
    def call(path,method="GET",status=200,**kwargs):
        r=s.request(method,base+path,timeout=18,**kwargs)
        print(path,r.status_code,flush=True)
        assert r.status_code==status,path
        return r
    def csrf(page):
        return re.search('name="csrf" value="([^"]+)',page.text)[1]
    call('/api/metrics',status=401)
    user="e2e_"+secrets.token_hex(10)
    host=user+"-pc"
    password=secrets.token_urlsafe(24)
    form=call('/register')
    try:
        page=call('/register','POST',data=dict(username=user,password=password,csrf=csrf(form)))
        assert user in page.text and 'window.location.origin' in page.text
        assert 'other_tenant_example' not in page.text
        token=re.search(r'token:"([A-Za-z0-9_-]+)"',page.text)[1]
        args=dict(token=token,base=base)
        call('/api/settings','POST',headers={'X-CSRF-Token':csrf(page)},json=dict(hostname=host,interval_sec=5,device_type='external_client',enable_cpu=True,enable_mem=True,enable_net=True,enable_disk=True))
        for ext in ['ps1','sh']:
            data=call('/api/agent/script.'+ext,params=args).text
            for suffix in ['/api/agent/config?','/api/agent/version?']:
                assert base+suffix in data
            assert 'base='+requests.utils.quote(base,safe='') in data
            if ext=='sh':
                subprocess.run(['bash','-n'],input=data,text=True,check=True)
        for params in [args,dict(token=token)]:
            cfg=call('/api/agent/config',params=params).text
            assert f'urls = ["{base}/influx"]' in cfg and 'content_encoding = "identity"' in cfg
            assert f'owner = "{user}"' in cfg and 'device_type = "external_client"' in cfg
        assert call('/api/agent/version',params=dict(token=token)).json()['hostname']==host
        qs=dict(owner='other_tenant_example',host='other-host-example',hostname='other-host-example')
        empty=call('/api/metrics',params=qs).json()
        assert empty['hostname']==host and empty['last'] is None and not any(empty['series'].values())
        def write(body,encoding='identity',status=204):
            raw=body.encode()
            call('/influx/write?db=telegraf','POST',status=status,auth=('telegraf',token),
                 data=gzip.compress(raw) if encoding=='gzip' else raw,
                 headers={'Content-Type':'text/plain','Content-Encoding':encoding})
        tags=f'owner={user},host={host},device_type=external_client'
        write(f'system,owner=other_tenant_example,host={host} uptime=777i',status=403)
        write(f'system,owner={user},host=other-host-example uptime=777i',status=403)
        t=int(time.time())-12
        write(f'system,{tags} uptime=731i {t}000000000\nnet,{tags} bytes_recv=100i,bytes_sent=200i {t}000000000')
        write('\n'.join(f'{line} {t+6}000000000' for line in [
            f'cpu,{tags},cpu=cpu-total usage_idle=67.0',f'mem,{tags} used_percent=42.0',
            f'disk,{tags},device=C:,fstype=NTFS used_percent=15.0',
            f'disk,{tags},device=D:,fstype=NTFS used_percent=10.0',
            f'disk,{tags},device=E:,fstype=CDFS used_percent=100.0',
            f'disk,{tags},device=F:,fstype=udf used_percent=100.0',
            f'net,{tags} bytes_recv=2100i,bytes_sent=4200i']),'gzip')
        m=call('/api/metrics',params=dict(qs,device_type='external_client')).json()
        assert m['online'] and m['uptime']==731 and m['hostname']==host
        for k,v in dict(cpu=33,mem=42,disk=15).items():
            assert m['series'][k][-1][1]==v
        assert [(d['label'], d['values'][-1][1]) for d in m['disks']] == [('C:',15), ('D:',10)]
        assert m['series']['net'] and 'other_tenant_example' not in json.dumps(m)
        call('/api/metrics',params={'device_type':'esxi_vm'},status=403)
        call('/logout','POST',data={'csrf':csrf(page)})
        call('/api/metrics',status=401)
        call('/login','POST',data=dict(username=user,password=password,csrf=csrf(call('/login'))))
        assert call('/api/metrics').json()['uptime']==731
        print('PASS',base,'owner isolation, 4 metrics, gzip, identity, login',flush=True)
    finally:
        clean(user)

for base in sys.argv[1:]:
    try:
        check(base)
    except Exception as exc:
        import traceback
        print('FAIL',base,type(exc).__name__,traceback.extract_tb(exc.__traceback__)[-1].lineno,flush=True)

