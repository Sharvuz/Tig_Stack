"""Run with PYTHONPATH=portal. All VM writes are mocked."""
import os
import tempfile
from types import SimpleNamespace as NS
from unittest.mock import patch,Mock
import secrets
import time
import zipfile
import io
from contextlib import closing

tmp=tempfile.TemporaryDirectory()
os.environ.update(PORTAL_DATA_DIR=tmp.name,TIG_ADMIN_ID="1")
from app import app,db,cloud
cloud.CACHE=tmp.name+"/tickets"
app.config.update(TESTING=True,PREFERRED_URL_SCHEME="https")


def signup(name):
    client=app.test_client()
    client.get('/register')
    with client.session_transaction() as s:
        csrf=s['csrf']
    assert client.post('/register',data=dict(username=name,password=secrets.token_urlsafe(16),csrf=csrf)).status_code==302
    assert b'ownTab' in client.get('/').data
    with client.session_transaction() as s:
        client.headers={'X-CSRF-Token':s['csrf']}
    return client


def post(c,path,**kw):
    return c.post('/api/'+path,json=kw,headers=c.headers)


admin,a,b,c=map(signup,['admin','alice','bob','charlie'])
assert post(a,'space/grant',username='alice').status_code==403
assert post(a,'lab/list').status_code==403
assert post(admin,'space/open').status_code==401
with admin.session_transaction() as s:
    s['cloud']='ref'
with closing(cloud.cache()) as cache:
    cache.execute('INSERT INTO tickets VALUES (?,?,?)',('ref','test',time.time()+900))
assert post(admin,'space/open').status_code==200
for name in ('alice','bob','charlie'):
    assert post(admin,'space/grant',username=name).status_code==200
with patch.object(cloud,'connect'),patch.object(cloud,'objects') as objects,patch.object(cloud,'finished') as done:
    host,dc=Mock(),Mock()
    host.datastore=[NS(name=cloud.STORE,summary=NS(accessible=True,freeSpace=30*2**30))]
    host.network=[cloud.vim.Network('network-1')]
    host.vm=[]
    objects.return_value=(dc,host)
    for i,client in enumerate((a,b)):
        done.return_value.config.instanceUuid='uuid'+str(i)
        assert post(client,'lab/create',name='demo',cores=99,size=999).status_code==200
        spec=dc.vmFolder.CreateVM_Task.call_args.kwargs['config']
        assert spec.numCPUs==1 and spec.memoryMB==1024 and len(spec.deviceChange)==2
        assert spec.deviceChange[1].device.capacityInKB==8*1024**2
        assert post(client,'lab/create',name='demo2').status_code==409
    assert post(c,'lab/create',name='demo').status_code==409
    assert dc.vmFolder.CreateVM_Task.call_count==2
    with patch.object(cloud,'inventory',return_value={'machines':[dict(id='uuid0',name='tig-2-demo'),dict(id='uuid1',name='tig-3-demo')]}):
        assert post(a,'lab/list').json['machines']==[dict(id='uuid0',name='tig-2-demo',managed=True)]
    for op in ('start','shutdown','delete'):
        assert post(b,'lab/'+op,id='uuid0',name='tig-2-demo').status_code==403
    assert post(admin,'space/revoke',username='bob').status_code==200
    assert post(b,'lab/list').status_code==403
    assert post(admin,'space/close').status_code==200
    assert post(a,'lab/list').status_code==503
print('PASS grants, isolation, network-free spec, per-owner/global quota, revoke, close')

bundle=a.get('/api/space/connector.zip')
assert 'connector.py' in zipfile.ZipFile(io.BytesIO(bundle.data)).namelist()
code=post(a,'space/pair',label='Home').json['code']
def sync(op,key,**kw):
    return app.test_client().post('/api/connector/'+op,json=kw,headers={'Authorization':'Bearer '+key})
claim=sync('claim',code).json
assert sync('claim',code).status_code==401
key,h=claim['token'],claim['id']
report=dict(machines=[dict(id='x',name='demo',managed=True)],write=True)
assert sync('poll',key,report=report).status_code==200
assert sync('poll',key,report=dict(machines=[],write=False)).status_code==200
assert post(a,'space/job',action='create',host=h,name='demo').status_code==403
assert sync('poll',key,report=report).status_code==200
assert b.get('/api/space').json['hosts']==[]
assert post(b,'space/job',action='delete',host=h,id='x',name='demo').status_code==404
assert post(a,'space/job',action='delete',host=h,id='y',name='demo').status_code==403
assert post(a,'space/job',action='create',host=h,name='demo2').status_code==200
assert sync('poll',key,report=report).json['job']['name']=='demo2'
assert not sync('poll',key,report=report,result='ok').json['job']
assert post(a,'space/unpair',host=h).status_code==200
assert sync('poll',key,report=report).status_code==401
print('PASS bundle, pairing, owner isolation, job delivery, revocation')
