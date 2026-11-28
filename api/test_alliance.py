import pytest,copy
from datetime import datetime,timezone,timedelta
from alliance import Alliance
from test_trust import PW
from reconcile import verify_pair
@pytest.fixture
def lab(tmp_path):
 t=[datetime(2026,11,27,tzinfo=timezone.utc)];e=Alliance(tmp_path/'a.db',lambda:t[0]);tokens={}
 for org in 'AB':
  e.provision_org(org,org)
  for role in ['owner','maker','checker','cashier','auditor']:
   u=org+role;e.provision(u,org,role,PW);tokens[u]=e.login(u,PW)
 for u in ['member-a','member-b']:e.provision(u,u,'member',PW);tokens[u]=e.login(u,PW)
 def c(u,a,**p):return e.call(tokens[u],a,{'synthetic':True,**p})
 for org in 'AB':c(org+'owner','alliance_register')
 c('Aowner','alliance_agreement',id='ab',acceptor='B',currency='MYR',cap=1000)
 for u in ['Achecker','Bowner','Bchecker']:c(u,'alliance_approve',id='ab')
 c('Aowner','budget_propose',id='b',currency='MYR',amount=1500);c('Achecker','budget_approve',id='b')
 c('Amaker','propose',id='p',currency='MYR',budget_minor=1500,rate_bps=500,units_numerator=2,units_denominator=1,expiry_days=30);c('Achecker','approve',id='p')
 c('Amaker','alliance_split',policy='p',agreement='ab',alliance_bps=3000);c('Achecker','alliance_split_approve',policy='p')
 return e,t,c,tokens

def issue(lab,id='o',policy='p',action='alliance_issue'):
 e,t,c,tokens=lab;env=c('Achecker','fixture',order_id=id,policy=policy,member='member-a',currency='MYR',paid_minor=10000,gross_margin_minor=3500,other_cost_minor=1200,tenant='A',issued_at=t[0].isoformat());return c('Amaker',action,key=id,envelope=env)
def advance(lab,days):
 e,t,c,tokens=lab;t[0]+=timedelta(days=days)
 for u in tokens:tokens[u]=e.login(u,PW)
def reserve(lab,kind='ALLIANCE',id='pos',units=200):
 e,t,c,_=lab;org='B' if kind=='ALLIANCE' else 'A';env=c(org+'checker','alliance_receipt',id=id,voucher='A:o:'+kind,invoice=2000,currency='MYR',member='member-a',issued_at=t[0].isoformat());return c(org+'cashier','alliance_reserve',envelope=env,units=units)
def authorize(lab,r,id='pos'):
 c=lab[2];q=c('member-a','alliance_quote',id=id);return c('member-a','alliance_consent',id=id,qr_token=r['qr_token'],quote_hash=q['quote_hash'],accepted=True)
def ready(lab):issue(lab);advance(lab,7);return reserve(lab)
def test_split(lab):
 r=issue(lab);assert (r['local_minor'],r['alliance_minor'],r['looi_units'])==(350,150,1000);assert issue(lab)==r
 with pytest.raises(ValueError):issue(lab,action='issue')
def test_full(lab):
 r=ready(lab);c=lab[2];assert authorize(lab,r)['state']=='AUTHORIZED';assert c('Bcashier','alliance_confirm',id='pos')['minor']==100
 a=c('Aauditor','alliance_report');b=c('Bauditor','alliance_report');assert verify_pair(a,b,lab[0].public_key())['valid'];assert a['payload']['obligations'][0]['status']=='OPEN'
 c('Aowner','alliance_settlement_propose',id='pos');assert c('Bchecker','alliance_settlement_ack',id='pos')['funds_moved'] is False

def test_wrong_member_and_cashier(lab):
 r=ready(lab);c=lab[2]
 for u,a in [('member-b','alliance_quote'),('Acashier','alliance_confirm'),('Bcashier','alliance_confirm')]:
  with pytest.raises(ValueError):c(u,a,id='pos')
 assert authorize(lab,r)['state']=='AUTHORIZED'
def test_qr_recovery(lab):
 r=ready(lab);c=lab[2];q=c('member-a','alliance_quote',id='pos');new=c('Bcashier','alliance_recover',id='pos')
 with pytest.raises(ValueError):c('member-a','alliance_consent',id='pos',qr_token=r['qr_token'],quote_hash=q['quote_hash'],accepted=True)
 assert authorize(lab,new)['state']=='AUTHORIZED'
def test_cancel(lab):
 ready(lab);c=lab[2];assert c('member-a','alliance_cancel',id='pos')['state']=='CANCELLED';assert c('member-a','alliance_view')[0]['states']['reserved']['minor']==0

def test_budget(lab):
 for i in range(3):issue(lab,str(i))
 with pytest.raises(ValueError):issue(lab,'four')
 c=lab[2];c('Aowner','budget_propose',id='new',currency='MYR',amount=1499)
 with pytest.raises(ValueError):c('Achecker','budget_approve',id='new')
def test_pause(lab):
 ready(lab);c=lab[2];c('Bowner','alliance_status',status='PAUSED')
 with pytest.raises(ValueError):c('member-a','alliance_quote',id='pos')
 with pytest.raises(ValueError):issue(lab,'new')
 c('Bowner','alliance_status',status='EXITED')
def test_refund(lab):
 r=ready(lab);c=lab[2];authorize(lab,r);c('Bcashier','alliance_confirm',id='pos');env=c('Achecker','alliance_refund_fixture',id='ref',order='A:o',amount=10000,issued_at=lab[1][0].isoformat());result=c('Amaker','alliance_refund',envelope=env);assert result['exception_minor']==100 and result['consumer_debt_minor']==0
 report=c('Aauditor','alliance_report')['payload'];assert report['obligations'][0]['minor']==100 and report['disputes'][0]['minor']==100
 for v in c('member-a','alliance_view'):assert sum(x['minor'] for x in v['states'].values())==v['issued_minor']
 with pytest.raises(Exception):c('Amaker','alliance_refund',envelope=env)
def test_local(lab):
 issue(lab);advance(lab,7);r=reserve(lab,'LOCAL');authorize(lab,r);lab[2]('Acashier','alliance_confirm',id='pos');assert not lab[2]('Aauditor','alliance_report')['payload']['obligations']
def test_tamper(lab):
 issue(lab);advance(lab,7);e,t,c,_=lab;env=c('Bchecker','alliance_receipt',id='pos',voucher='A:o:ALLIANCE',invoice=2000,currency='MYR',member='member-a',issued_at=t[0].isoformat());env['payload']['invoice']=9999
 with pytest.raises(ValueError):c('Bcashier','alliance_reserve',envelope=env,units=200)
def test_report_tamper(lab):
 r=ready(lab);c=lab[2];authorize(lab,r);c('Bcashier','alliance_confirm',id='pos');a=c('Aauditor','alliance_report');b=c('Bauditor','alliance_report');b['payload']['obligations'][0]['minor']=1;assert not verify_pair(a,b,lab[0].public_key())['valid']
def test_expiry(lab):
 issue(lab);advance(lab,31);assert all(v['states']['expired']['minor']==v['issued_minor'] for v in lab[2]('member-a','alliance_view'))
def test_local_after_acceptor_pause(lab):
 issue(lab);advance(lab,7);c=lab[2];c('Bowner','alliance_status',status='PAUSED');r=reserve(lab,'LOCAL');authorize(lab,r);assert c('Acashier','alliance_confirm',id='pos')['state']=='USED'
def test_partial_refund(lab):
 issue(lab);c=lab[2];env=c('Achecker','alliance_refund_fixture',id='r1',order='A:o',amount=3333,issued_at=lab[1][0].isoformat());c('Amaker','alliance_refund',envelope=env);vs=c('member-a','alliance_view');assert sum(v['states']['reversed']['minor'] for v in vs)==167;assert sum(v['states']['reversed']['units'] for v in vs)==334

def test_dispute_review(lab):
 r=ready(lab);c=lab[2];authorize(lab,r);c('Bcashier','alliance_confirm',id='pos');env=c('Achecker','alliance_refund_fixture',id='r',order='A:o',amount=10000,issued_at=lab[1][0].isoformat());c('Amaker','alliance_refund',envelope=env);id='A:o:ALLIANCE';c('Aowner','alliance_dispute_propose',id=id)
 with pytest.raises(ValueError):c('Achecker','alliance_dispute_ack',id=id)
 assert c('Bchecker','alliance_dispute_ack',id=id)['status']=='ACKNOWLEDGED_NO_PAYMENT';assert c('Aauditor','alliance_report')['payload']['obligations'][0]['status']=='OPEN'
def test_crossflow_budget(lab):
 issue(lab);issue(lab,'o2');c=lab[2];c('Amaker','propose',id='local',currency='MYR',budget_minor=1500,rate_bps=500,units_numerator=2,units_denominator=1,expiry_days=30);c('Achecker','approve',id='local');issue(lab,'local1','local','issue')
 with pytest.raises(ValueError):issue(lab,'local2','local','issue')
def test_http(tmp_path,monkeypatch):
 import importlib
 from fastapi.testclient import TestClient
 monkeypatch.setenv('LOOI_TRUST_DB',str(tmp_path/'http.db'));m=importlib.import_module('secure_app030');m=importlib.reload(m);m.e.provision_org('A','A');m.e.provision('owner','A','owner',PW);client=TestClient(m.app);assert client.get('/').status_code==200;assert client.post('/api/alliance_register',json={'synthetic':True}).status_code==400;token=client.post('/login',json={'id':'owner','password':PW}).json()['token'];assert client.post('/api/alliance_register',json={'synthetic':True},headers={'Authorization':'Bearer '+token}).json()['status']=='ACTIVE'
def test_concurrent_reserve(lab):
 from concurrent.futures import ThreadPoolExecutor
 issue(lab);advance(lab,7);e,t,c,_=lab
 def attempt(i):
  try:reserve(lab,id='pos'+str(i),units=200);return True
  except ValueError:return False
 with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(attempt,range(2)))
 assert sum(results)==1
 vs=c('member-a','alliance_view');a=next(v for v in vs if v['kind']=='ALLIANCE');assert a['states']['reserved']['minor']==100

def test_receipt_replay(lab):
 issue(lab);advance(lab,7);reserve(lab,units=100);import sqlite3
 with pytest.raises(sqlite3.IntegrityError):reserve(lab,units=100)
 assert next(v for v in lab[2]('member-a','alliance_view') if v['kind']=='ALLIANCE')['states']['reserved']['minor']==50
