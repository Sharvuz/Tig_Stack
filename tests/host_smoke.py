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
    assert b'newHost' in client.get('/').data
    with client.session_transaction() as s:
        client.headers={'X-CSRF-Token':s['csrf']}
    return client


def post(c,path,**kw):
    return c.post('/api/'+path,json=kw,headers=c.headers)


admin,a,b=map(signup,['admin','alice','bob'])
assert post(admin,'space/grant',username='alice').status_code==404
assert post(a,'lab/list').status_code==404
assert b'Lab d' not in a.get('/').data
assert a.get('/api/cloud/inventory').status_code==403
assert a.post('/api/space/pair',json={'label':'No CSRF'}).status_code==403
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
assert post(a,'space/job',action='create',host=h,name='demo2',ram=999).status_code==400
assert post(a,'space/job',action='create',host=h,name='demo2',ram=2048).status_code==200
assert sync('poll',key,report=report).json['job']['name']=='demo2'
assert not sync('poll',key,report=report,result='ok').json['job']
existing=dict(machines=[dict(id='y',name='server',managed=False,powerAllowed=True)],write=True)
assert sync('poll',key,report=existing).status_code==200
assert post(a,'space/job',action='delete',host=h,id='y',name='server').status_code==403
assert post(a,'space/job',action='start',host=h,id='y',name='server').status_code==200
assert sync('poll',key,report=existing).json['job']['action']=='start'
assert post(a,'space/unpair',host=h).status_code==200
assert sync('poll',key,report=report).status_code==401
print('PASS bundle, pairing, owner isolation, job delivery, revocation')

from werkzeug.exceptions import Forbidden
import sqlite3
with sqlite3.connect(':memory:') as c, patch.object(cloud,'finished') as finish:
    c.execute('create table cloud_vms(uuid,name)')
    vm=Mock()
    vm.name='old'
    vm.config.instanceUuid=vm.summary.config.instanceUuid='old-id'
    vm.config.template=False
    vm.runtime.powerState='poweredOff'
    host=NS(vm=[vm])
    spec={'id':'old-id','name':'old'}
    for op in ('start','delete'):
        try:
            with c:
                cloud.change(op,spec,None,host,c,{'old-id'} if op=='delete' else set())
            raise AssertionError('Denied operation allowed')
        except Forbidden:
            pass
    with c:
        cloud.change('start',spec,None,host,c,{'old-id'})
    vm.PowerOnVM_Task.assert_called_once()
    vm.Destroy_Task.assert_not_called()
print('PASS local power allowlist, deny deleting pre-existing VM')
