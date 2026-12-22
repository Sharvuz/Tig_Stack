import os,tempfile,secrets,sys
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from contextlib import closing
tmp=tempfile.TemporaryDirectory()
os.environ['PORTAL_DATA_DIR']=tmp.name
os.environ['TIG_ADMIN_ID']='1'
from app import app,db,cloud
cloud.CACHE=tmp.name+'/tickets'
app.testing=True
app.config['PREFERRED_URL_SCHEME']='https'
def new(name):
 c=app.test_client()
 assert c.get('/register').status_code==200
 with c.session_transaction() as s: token=s['csrf']
 assert c.post('/register',data=dict(username=name,password=secrets.token_hex(12),csrf=token)).status_code==302
 r=c.get('/')
 assert r.status_code==200
 assert (b'id="cloudPanel"' in r.data)==(name=='admin')
 with c.session_transaction() as s:c.headers={'X-CSRF-Token':s['csrf']}
 return c
a=new('admin')
b=new('demo')
for path in ('login','create','delete','disconnect'):
 assert b.post('/api/cloud/'+path,json={},headers=b.headers).status_code==403
 assert a.post('/api/cloud/'+path,json={}).status_code==403
assert b.get('/api/cloud/inventory').status_code==403
assert a.get('/api/cloud/inventory').status_code==401
def call(path,**payload):
 return a.post('/api/cloud/'+path,json=payload,headers=a.headers).status_code
host=Mock()
vm=Mock()
vm.name='Lab-test'
vm.config.instanceUuid=vm.summary.config.instanceUuid='abc'
vm.config.template=False
vm.snapshot=None
vm.runtime.powerState='poweredOff'
vm.config.hardware.device=[cloud.vim.vm.device.VirtualDisk(backing=cloud.vim.vm.device.VirtualDisk.FlatVer2BackingInfo(fileName='[TIG-VMFS-Data] Lab-test/Lab-test.vmdk'))]
host.vm=[vm]
host.datastore=[NS(name=cloud.STORE,summary=NS(accessible=True,freeSpace=30*2**30))]
host.network=[NS(name=cloud.NET)]
dc=Mock()
with patch.object(cloud,'connect') as connect,patch.object(cloud,'objects',return_value=(dc,host)),patch.object(cloud,'finished',return_value=vm),patch.object(cloud,'specification'):
 connect.return_value.content.sessionManager.currentSession.key='different-user-session'
 connect.return_value._stub.GetSessionId.return_value='mock-soap-cookie'
 assert call('login',user=' test ',password='test')==200
 connect.assert_called_with(user='test',pwd='test')
 with patch.object(cloud,'inventory',return_value={'machines':[]}):
  assert a.get('/api/cloud/inventory').status_code==200
  connect.assert_called_with(sessionId='mock-soap-cookie')
 assert call('delete',id='abc',name=vm.name)==403
 assert call('create',name='invalid/path',cores=1,ram=1024,size=8)==400
 host.vm=[]
 assert call('create',name=vm.name,cores=1,ram=1024,size=8)==200
 host.vm=[vm]
 assert call('delete',id='abc',name='other')==403
 vm.runtime.powerState='poweredOn'
 assert call('delete',id='abc',name=vm.name)==409
 vm.Destroy_Task.assert_not_called()
 vm.runtime.powerState='poweredOff'
 assert call('delete',id='abc',name=vm.name)==200
 vm.Destroy_Task.assert_called_once()
 assert call('delete',id='abc',name=vm.name)==403
print('PASS signup, admin isolation, CSRF, simulated create, delete guards and replay')

with patch.object(cloud,'connect') as login,patch.object(cloud,'Disconnect'):
 assert call('disconnect')==200
 login.assert_called_with(sessionId='mock-soap-cookie')
 assert a.get('/api/cloud/inventory').status_code==401
 login.side_effect=cloud.vim.fault.InvalidLogin()
 assert call('login',user='test',password='bad')==401
print('PASS SOAP session reuse, disconnect and invalid credentials')
