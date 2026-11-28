import pytest,copy,sqlite3
from datetime import datetime,timezone,timedelta
from trust import Trust
from verify_audit import verify
PW='local-test-password-123'
@pytest.fixture
def lab(tmp_path):
 t=[datetime(2026,11,27,tzinfo=timezone.utc)];e=Trust(tmp_path/'trust.db',lambda:t[0]);tokens={}
 for org in 'AB':
  e.provision_org(org,'Demo '+org)
  for role in ['owner','maker','checker','cashier','auditor']:
   u=org+role;e.provision(u,org,role,PW);tokens[u]=e.login(u,PW)
 for u in ['member-a','member-b']:e.provision(u,u,'member',PW);tokens[u]=e.login(u,PW)
 def call(u,a,**p):return e.call(tokens[u],a,{'synthetic':True,**p})
 return e,t,call,tokens

def prepare(lab):
 e,t,c,_=lab;c('Aowner','budget_propose',id='b1',currency='MYR',amount=1500);c('Achecker','budget_approve',id='b1');c('Amaker','propose',id='p',currency='MYR',budget_minor=1500,rate_bps=500,units_numerator=2,units_denominator=1,expiry_days=30);c('Achecker','approve',id='p');env=c('Achecker','fixture',order_id='o',policy='p',member='member-a',currency='MYR',paid_minor=10000,gross_margin_minor=3500,other_cost_minor=1200,tenant='A',issued_at=t[0].isoformat());v=c('Amaker','issue',key='i',envelope=env)['id'];t[0]+=timedelta(days=7)
 # refresh sessions after test clock advance
 for uid in lab[3]:lab[3][uid]=e.login(uid,PW)
 return v

def reserve(lab,v):return lab[2]('Acashier','reserve',key='r',id='r',voucher=v,units=200,checkout_id='x',invoice_minor=1000,currency='MYR')
def test_login_logout(lab):
 e,t,c,tokens=lab;assert c('Aowner','me')['role']=='owner'
 with pytest.raises(ValueError):e.login('Aowner','bad')
 c('Aowner','logout')
 with pytest.raises(ValueError):c('Aowner','me')
def test_expired(lab):
 e,t,c,_=lab;t[0]+=timedelta(hours=1)
 with pytest.raises(ValueError):c('Aowner','me')
def test_budget_roles(lab):
 _,_,c,_=lab
 with pytest.raises(ValueError):c('Amaker','budget_propose',id='b',currency='MYR',amount=100)
 c('Aowner','budget_propose',id='b',currency='MYR',amount=100)
 for u in ['Aowner','Bchecker','Amaker']:
  with pytest.raises(ValueError):c(u,'budget_approve',id='b')
 assert c('Achecker','budget_approve',id='b')['status']=='APPROVED'
def test_budget_version(lab):
 v=prepare(lab);c=lab[2];c('Aowner','budget_propose',id='b2',currency='MYR',amount=499)
 with pytest.raises(ValueError):c('Achecker','budget_approve',id='b2')
 c('Aowner','budget_propose',id='b3',currency='MYR',amount=2000);c('Achecker','budget_approve',id='b3')
 assert c('member-a','view')[0]['issued_minor']==500

def test_checkout(lab):
 v=prepare(lab);c=lab[2];r=reserve(lab,v)
 with pytest.raises(ValueError):c('Acashier','confirm',key='s',id='r',checkout_id='x')
 with pytest.raises(ValueError):c('member-b','member_confirm',key='m',id='r',checkout_id='x',qr_token=r['qr_token'])
 with pytest.raises(ValueError):c('member-a','member_confirm',key='m',id='r',checkout_id='x',qr_token='wrong')
 c('member-a','member_confirm',key='m',id='r',checkout_id='x',qr_token=r['qr_token'])
 with pytest.raises(ValueError):c('Bcashier','confirm',key='s',id='r',checkout_id='x')
 with pytest.raises(ValueError):c('Acashier','confirm',key='s',id='r',checkout_id='other')
 assert c('Acashier','confirm',key='s',id='r',checkout_id='x')['state']=='SETTLED'
 assert c('member-a','view')[0]['states']['used']=={'minor':100,'units':200}
def test_invoice_bound(lab):
 v=prepare(lab);c=lab[2]
 with pytest.raises(ValueError):c('Acashier','reserve',key='r',id='r',voucher=v,units=200,checkout_id='x',invoice_minor=99,currency='MYR')
 assert not c('member-a','view')[0]['reservations']
def test_qr_timeout(lab):
 v=prepare(lab);r=reserve(lab,v);lab[1][0]+=timedelta(minutes=11)
 with pytest.raises(ValueError):lab[2]('member-a','member_confirm',key='m',id='r',checkout_id='x',qr_token=r['qr_token'])
def test_signed_refund(lab):
 v=prepare(lab);e,t,c,_=lab;env=c('Achecker','refund_fixture',id='refund1',voucher=v,amount=10000,currency='MYR',issued_at=t[0].isoformat());bad=copy.deepcopy(env);bad['payload']['amount']=9000
 with pytest.raises(ValueError):c('Amaker','refund',key='f',envelope=bad)
 with pytest.raises(ValueError):c('Bmaker','refund',key='f',envelope=env)
 assert c('Amaker','refund',key='f',envelope=env)['states']['reversed']['minor']==500
 with pytest.raises(sqlite3.IntegrityError):c('Amaker','refund',key='f2',envelope=env)
def test_audit(lab):
 v=prepare(lab);e,t,c,_=lab;r=reserve(lab,v);p=e.export_audit();assert verify(p,e.public_key());assert r['qr_token'] not in str(p);bad=copy.deepcopy(p);bad['rows'][0]['payload']='{}';assert not verify(bad,e.public_key());assert not verify(p,'00'*32);assert not c('Bauditor','audit')['rows'];assert c('Aauditor','audit')['rows']
 with pytest.raises(ValueError):c('Amaker','audit')
def test_cross_tenant_view(lab):
 prepare(lab);c=lab[2];assert c('Bowner','view')==[] and c('member-b','view')==[]
def test_real_flag(lab):
 e,t,c,tokens=lab
 with pytest.raises(ValueError):e.call(tokens['Aowner'],'budget_propose',{'synthetic':False,'id':'b','currency':'MYR','amount':100})
def test_checkout_preview_and_qr(lab):
 v=prepare(lab);c=lab[2];r=reserve(lab,v);import base64;assert base64.b64decode(r['qr_png_base64']).startswith(b'\x89PNG')
 assert c('member-a','checkout_view',checkout_id='x')['discount_minor']==100
 with pytest.raises(ValueError):c('member-b','checkout_view',checkout_id='x')
def test_truncated_audit(lab):
 prepare(lab);e=lab[0];p=e.export_audit();p['rows'].pop();assert not verify(p,e.public_key())
def test_superseded_budget(lab):
 c=lab[2];c('Aowner','budget_propose',id='old',currency='MYR',amount=100);c('Aowner','budget_propose',id='new',currency='MYR',amount=200);c('Achecker','budget_approve',id='new')
 with pytest.raises(ValueError):c('Achecker','budget_approve',id='old')
def test_http_auth(tmp_path,monkeypatch):
 import importlib,sys
 from fastapi.testclient import TestClient
 monkeypatch.setenv('LOOI_TRUST_DB',str(tmp_path/'http-trust.db'));sys.modules.pop('secure_app',None);a=importlib.import_module('secure_app');a.e.provision_org('A','Demo');a.e.provision('alice','A','owner',PW);cl=TestClient(a.app)
 assert cl.get('/demo/accounts').status_code==404
 assert cl.post('/api/me',json={}).status_code==400
 assert cl.post('/login',json={'id':'alice','password':'bad'}).status_code==403
 token=cl.post('/login',json={'id':'alice','password':PW}).json()['token'];h={'Authorization':'Bearer '+token};assert cl.post('/api/me',json={},headers=h).json()['id']=='alice';assert cl.post('/api/logout',json={},headers=h).status_code==200;assert cl.post('/api/me',json={},headers=h).status_code==400
