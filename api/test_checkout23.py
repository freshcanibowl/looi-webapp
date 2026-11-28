import pytest,copy,sqlite3,json
from datetime import datetime,timezone,timedelta
from checkout23 import SecureCheckout
from test_trust import prepare,PW
from checkpoint import create,check
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
@pytest.fixture
def lab23(tmp_path):
 t=[datetime(2026,11,27,tzinfo=timezone.utc)];e=SecureCheckout(tmp_path/'test.db',lambda:t[0]);tokens={}
 for org in 'AB':
  e.provision_org(org,'Demo '+org)
  for role in ['owner','maker','checker','cashier','auditor']:
   u=org+role;e.provision(u,org,role,PW);tokens[u]=e.login(u,PW)
 for u in ['member-a','member-b']:e.provision(u,u,'member',PW);tokens[u]=e.login(u,PW)
 e.provision('cashier2','A','cashier',PW);tokens['cashier2']=e.login('cashier2',PW)
 def call(u,a,**p):return e.call(tokens[u],a,{'synthetic':True,**p})
 return e,t,call,tokens

def receipt(lab,v):
 return lab[2]('Achecker','pos_fixture',receipt_id='pos1',tenant='A',member='member-a',currency='MYR',invoice_minor=1000,voucher=v,issued_at=lab[1][0].isoformat())
def args(env):return dict(key='r',id='r',checkout_id='x',units=200,envelope=env)
def start(lab):
 v=prepare(lab);env=receipt(lab,v);return lab[2]('Acashier','reserve',**args(env))
def consent(c,r):
 q=c('member-a','checkout_view',checkout_id='x');return c('member-a','member_confirm',key='m',id='r',checkout_id='x',qr_token=r['qr_token'],quote_hash=q['quote_hash'],accepted=True)

def test_full(lab23):
 r=start(lab23);c=lab23[2];assert consent(c,r)['state']=='MEMBER_CONFIRMED';assert c('Acashier','confirm',key='s',id='r',checkout_id='x')['state']=='SETTLED';assert c('member-a','view')[0]['states']['used']=={'minor':100,'units':200}
@pytest.mark.parametrize('mutation',['amount','member','currency','signature','stale'])
def test_bad_receipt(lab23,mutation):
 v=prepare(lab23);e=receipt(lab23,v);c=lab23[2]
 if mutation=='amount':e['payload']['invoice_minor']=999
 elif mutation=='member':e['payload']['member']='member-b'
 elif mutation=='currency':e['payload']['currency']='SGD'
 elif mutation=='signature':e['signature']='00'*64
 else:lab23[1][0]+=timedelta(minutes=6)
 with pytest.raises(ValueError):c('Acashier','reserve',**args(e))

def test_old_api_denied(lab23):
 v=prepare(lab23)
 with pytest.raises(ValueError):lab23[2]('Acashier','reserve',key='r',id='r',checkout_id='x',units=200,voucher=v,currency='MYR',invoice_minor=1000)
def test_recovery(lab23):
 r=start(lab23);c=lab23[2];q=c('member-a','checkout_view',checkout_id='x');new=c('Acashier','qr_recover',checkout_id='x');assert new['qr_token']!=r['qr_token']
 with pytest.raises(ValueError):c('member-a','member_confirm',key='m',id='r',checkout_id='x',qr_token=new['qr_token'],quote_hash=q['quote_hash'],accepted=True)
 q=c('member-a','checkout_view',checkout_id='x')
 with pytest.raises(ValueError):c('member-a','member_confirm',key='m',id='r',checkout_id='x',qr_token=r['qr_token'],quote_hash=q['quote_hash'],accepted=True)
 assert consent(c,new)['state']=='MEMBER_CONFIRMED'
 with pytest.raises(ValueError):c('Acashier','qr_recover',checkout_id='x')
def test_preview_consent(lab23):
 r=start(lab23);c=lab23[2];p=dict(key='m',id='r',checkout_id='x',qr_token=r['qr_token'],quote_hash='fake',accepted=True)
 with pytest.raises(ValueError):c('member-a','member_confirm',**p)
 q=c('member-a','checkout_view',checkout_id='x');p['quote_hash']=q['quote_hash'];p['accepted']=False
 with pytest.raises(ValueError):c('member-a','member_confirm',**p)
 p['accepted']=True;assert c('member-a','member_confirm',**p)['state']=='MEMBER_CONFIRMED'
 with pytest.raises(ValueError):c('member-a','member_confirm',**p)
def test_employee_binding(lab23):
 r=start(lab23);c=lab23[2]
 with pytest.raises(ValueError):c('cashier2','qr_recover',checkout_id='x')
 with pytest.raises(ValueError):c('cashier2','cancel',key='c',id='r')
 consent(c,r)
 with pytest.raises(ValueError):c('cashier2','confirm',key='s',id='r',checkout_id='x')
 assert c('Acashier','confirm',key='s',id='r',checkout_id='x')['state']=='SETTLED'
def test_reserve_retry(lab23):
 v=prepare(lab23);c=lab23[2];env=receipt(lab23,v);p=args(env);r=c('Acashier','reserve',**p);again=c('Acashier','reserve',**p);assert again['recovery_required'] and 'qr_token' not in again
 with pytest.raises(ValueError):c('Acashier','reserve',**(p|{'units':202}))
 with pytest.raises((ValueError,sqlite3.IntegrityError)):c('cashier2','reserve',**(p|{'id':'r2','checkout_id':'x2'}))
def test_session_revocation(lab23):
 e,t,c,tokens=lab23;other=e.login('Acashier',PW);c('Acashier','revoke_sessions')
 for tok in (other,tokens['Acashier']):
  with pytest.raises(ValueError):e.call(tok,'me',{})
 c('Aowner','disable_employee',identity='Amaker')
 with pytest.raises(ValueError):c('Amaker','me')
 with pytest.raises(ValueError):e.login('Amaker',PW)
 with pytest.raises(ValueError):c('Aowner','disable_employee',identity='Bmaker')
def test_limit_persists(lab23):
 e,t,c,_=lab23
 for _ in range(5):
  with pytest.raises(ValueError):e.login('Aowner','bad')
 with pytest.raises(ValueError):e.login('Aowner',PW)
 t[0]+=timedelta(minutes=5);assert e.login('Aowner',PW)
def test_worker(lab23):
 r=start(lab23);e,t,c,_=lab23;t[0]+=timedelta(minutes=11);assert e.expire_batch()['scanned']==1;assert c('member-a','view')[0]['reservations'][0]['state']=='EXPIRED';t[0]+=timedelta(days=30);e.expire_batch()
 with e.tx() as db:assert e.state(db,e.load(db,'A:o'))['states']['expired']['minor']==500

def test_checkpoint_rollback(lab23):
 e=lab23[0];prepare(lab23);old=e.export_audit();lab23[2]('Aowner','budget_propose',id='later',currency='MYR',amount=2000);new=e.export_audit();k=Ed25519PrivateKey.generate();pub=k.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw).hex();cp=create(new,e.public_key(),k);assert check(new,e.public_key(),cp,pub);assert not check(old,e.public_key(),cp,pub);assert not check(new,e.public_key(),cp,'00'*32)
def test_employee_key_isolation(lab23):
 e,t,c,_=lab23;v=prepare(lab23);env=receipt(lab23,v);c('Acashier','reserve',**args(env));env2=copy.deepcopy(env['payload']);env2['receipt_id']='pos2';env2=c('Achecker','pos_fixture',**env2);r=c('cashier2','reserve',**(args(env2)|{'id':'r2','checkout_id':'x2'}));assert r['id']=='r2'

def test_http_default_denies_old_checkout(tmp_path,monkeypatch):
 import importlib,sys
 from fastapi.testclient import TestClient
 monkeypatch.setenv('LOOI_TRUST_DB',str(tmp_path/'http23.db'));sys.modules.pop('secure_app023',None);a=importlib.import_module('secure_app023');a.e.provision_org('A','Demo');a.e.provision('cashier','A','cashier',PW);cl=TestClient(a.app)
 assert cl.get('/demo/accounts').status_code==404
 token=cl.post('/login',json={'id':'cashier','password':PW}).json()['token'];h={'Authorization':'Bearer '+token}
 assert cl.post('/api/reserve',json={'synthetic':True,'key':'r','id':'r','checkout_id':'x','units':200,'voucher':'v','currency':'MYR','invoice_minor':1000},headers=h).status_code==400
 assert cl.post('/api/revoke_sessions',json={'synthetic':True},headers=h).status_code==200
 assert cl.post('/api/me',json={},headers=h).status_code==400
