import pytest, sqlite3, copy
from datetime import datetime,timezone,timedelta
from concurrent.futures import ThreadPoolExecutor
from dual import Engine
M='ace-maker-a';C='ace-checker-a';U='member-a'
@pytest.fixture
def lab(tmp_path):
 t=[datetime(2026,11,27,0,tzinfo=timezone.utc)];e=Engine(tmp_path/'dual.db',lambda:t[0]);return e,t

def setup(lab,cap=1500,policy='p',currency='MYR',num=2,den=1,expiry=30,makecap=True):
 e,t=lab
 if makecap:
  e.cap_propose(M,dict(currency=currency,budget_minor=cap,key='cap'+currency,synthetic=True));e.cap_approve(C,dict(currency=currency,key='approve'+currency,synthetic=True))
 e.propose(M,dict(id=policy,currency=currency,budget_minor=2000,rate_bps=500,units_numerator=num,units_denominator=den,expiry_days=expiry,synthetic=True));e.approve(C,dict(id=policy,synthetic=True));return e,t

def order(e,t,policy='p',currency='MYR',oid='o',**kw):
 p=dict(order_id=oid,policy=policy,member=U,currency=currency,paid_minor=10000,gross_margin_minor=3500,other_cost_minor=1200,tenant='A',synthetic=True,issued_at=t[0].isoformat())|kw
 return dict(key='issue'+oid,envelope=e.fixture(C,p),synthetic=True)

def issued(lab,**kw):
 e,t=setup(lab,**kw);r=e.issue(M,order(e,t,currency=kw.get('currency','MYR'),policy=kw.get('policy','p')));return e,t,r['id']

def req(key,**kw):return dict(key=key,synthetic=True,**kw)
def reserve(e,vid,units=200,rid='r'):return e.reserve(M,req('reserve'+rid,id=rid,voucher=vid,units=units))
def finish(e,rid='r'):
 e.member_confirm(U,req('mc'+rid,id=rid));return e.confirm(M,req('settle'+rid,id=rid))
def state(e):
 s=e.view(U)[0];assert sum(x['minor'] for x in s['states'].values())==s['issued_minor'];assert sum(x['units'] for x in s['states'].values())==s['issued_units'];assert all(x['minor']>=0 and x['units']>=0 and x['minor']*s['lot_units']==x['units']*s['lot_minor'] for x in s['states'].values());return s['states']

def test_dual_release(lab):
 e,t,v=issued(lab);assert state(e)['locked']=={'minor':500,'units':1000};t[0]+=timedelta(days=1);assert state(e)['available']=={'minor':72,'units':144};t[0]+=timedelta(days=6);assert state(e)['available']['minor']==500

def test_rational_lot(lab):
 e,t,v=issued(lab,num=3,den=2);t[0]+=timedelta(days=7);assert state(e)['available']['units']==750
 with pytest.raises(ValueError):reserve(e,v,1)
 reserve(e,v,3);finish(e);assert state(e)['used']=={'minor':2,'units':3}

def test_missing_cap(lab):
 e,t=setup(lab,makecap=False)
 with pytest.raises(ValueError):e.issue(M,order(e,t))

def test_global_across_policies(lab):
 e,t=setup(lab,cap=500);e.issue(M,order(e,t));setup(lab,policy='p2',makecap=False)
 with pytest.raises(ValueError):e.issue(M,order(e,t,policy='p2',oid='o2'))

def test_currency_isolation(lab):
 e,t=setup(lab,cap=500);e.issue(M,order(e,t));setup(lab,cap=500,policy='j',currency='JPY');e.issue(M,order(e,t,policy='j',currency='JPY',oid='j'));assert len(e.view(U))==2

def test_cap_self_and_cross(lab):
 e,t=lab;e.cap_propose(M,req('c',currency='MYR',budget_minor=500))
 for a in [M,'ace-checker-b']:
  with pytest.raises(ValueError):e.cap_approve(a,req('a',currency='MYR'))

def test_signature_tamper(lab):
 e,t=setup(lab);o=order(e,t);o['envelope']['payload']['paid_minor']=9000
 with pytest.raises(ValueError):e.issue(M,o)

def test_wrong_key(lab,tmp_path):
 e,t=setup(lab);other=Engine(tmp_path/'other',lambda:t[0]);o=order(e,t);o['envelope']=other.fixture(C,o['envelope']['payload'])
 with pytest.raises(ValueError):e.issue(M,o)

def test_stale(lab):
 e,t=setup(lab);o=order(e,t);t[0]+=timedelta(minutes=6)
 with pytest.raises(ValueError):e.issue(M,o)

def test_fixture_wrong_actor(lab):
 e,t=setup(lab);o=order(e,t)
 with pytest.raises(ValueError):e.fixture(M,o['envelope']['payload'])
 with pytest.raises(ValueError):e.fixture('ace-checker-b',o['envelope']['payload'])

def test_unsigned(lab):
 e,t=setup(lab)
 with pytest.raises(ValueError):e.issue(M,dict(synthetic=True,order_id='o'))

def test_replay_conflict(lab):
 e,t=setup(lab);o=order(e,t);r=e.issue(M,o);assert e.issue(M,o)==r
 altered=copy.deepcopy(o);altered['envelope']['payload']['paid_minor']=200
 with pytest.raises(ValueError):e.issue(M,altered)
 with pytest.raises(sqlite3.IntegrityError):e.issue(M,o|{'key':'different'})

def test_locked(lab):
 e,t,v=issued(lab)
 with pytest.raises(ValueError):reserve(e,v)

def test_confirm_requires_member(lab):
 e,t,v=issued(lab);t[0]+=timedelta(days=7);reserve(e,v)
 with pytest.raises(ValueError):e.confirm(M,req('early',id='r'))
 with pytest.raises(ValueError):e.member_confirm('member-b',req('wrong',id='r'))
 with pytest.raises(ValueError):e.member_confirm(M,req('self',id='r'))
 finish(e);assert state(e)['used']['minor']==100

def test_cross_merchant(lab):
 e,t,v=issued(lab);t[0]+=timedelta(days=7)
 with pytest.raises(ValueError):e.reserve('ace-maker-b',req('bad',id='r',voucher=v,units=200))
 reserve(e,v)
 with pytest.raises(ValueError):e.cancel('ace-maker-b',req('badcancel',id='r'))
 assert not e.view('member-b') and not e.view('ace-maker-b')

def test_cancel(lab):
 e,t,v=issued(lab);t[0]+=timedelta(days=7);reserve(e,v);e.cancel(U,req('cancel',id='r'));assert state(e)['available']['minor']==500
 with pytest.raises(ValueError):e.member_confirm(U,req('mc',id='r'))

def test_reservation_timeout(lab):
 e,t,v=issued(lab);t[0]+=timedelta(days=7);reserve(e,v);t[0]+=timedelta(minutes=10);assert state(e)['reserved']['minor']==0
 with pytest.raises(ValueError):e.member_confirm(U,req('late',id='r'))

def test_expiry(lab):
 e,t,v=issued(lab,expiry=8);t[0]+=timedelta(days=7);reserve(e,v);finish(e);t[0]+=timedelta(days=1);s=state(e);assert s['expired']['minor']==400 and s['used']['minor']==100
 with pytest.raises(ValueError):reserve(e,v,rid='r2')

def test_full_refund(lab):
 e,t,v=issued(lab);t[0]+=timedelta(days=7);reserve(e,v);r=e.refund(M,req('refund',voucher=v,refund_minor=10000));assert r['states']['reversed']['minor']==500;assert state(e)['reserved']['minor']==0
 with pytest.raises(ValueError):e.member_confirm(U,req('late',id='r'))

def test_partial_refund(lab):
 e,t,v=issued(lab,num=3,den=2);t[0]+=timedelta(days=7);r=e.refund(M,req('refund',voucher=v,refund_minor=101));assert r['states']['reversed']['minor']==6;assert state(e)['available']['minor']==494

def test_refund_after_use(lab):
 e,t,v=issued(lab);t[0]+=timedelta(days=7);reserve(e,v);finish(e);r=e.refund(M,req('refund',voucher=v,refund_minor=10000));assert r['refund_exception_minor']==100 and r['refund_exception_units']==200;assert state(e)['reversed']['minor']==400

def test_refund_after_expiry(lab):
 e,t,v=issued(lab);t[0]+=timedelta(days=31);assert state(e)['expired']['minor']==500;e.refund(M,req('refund',voucher=v,refund_minor=10000));assert state(e)['reversed']['minor']==500 and state(e)['expired']['minor']==0

def test_refund_over_and_replay(lab):
 e,t,v=issued(lab);p=req('refund',voucher=v,refund_minor=10000);r=e.refund(M,p);assert e.refund(M,p)==r
 with pytest.raises(ValueError):e.refund(M,req('refund2',voucher=v,refund_minor=1))

def test_concurrent_reserve(lab):
 e,t,v=issued(lab);t[0]+=timedelta(days=7)
 def worker(i):
  try:reserve(e,v,800,'r'+str(i));return 1
  except ValueError:return 0
 with ThreadPoolExecutor(max_workers=2) as x:assert sum(x.map(worker,range(2)))==1
 assert state(e)['reserved']['minor']==400

def test_concurrent_issue(lab):
 e,t=setup(lab,cap=500);orders=[order(e,t,oid=str(i)) for i in range(2)]
 def worker(o):
  try:e.issue(M,o);return 1
  except ValueError:return 0
 with ThreadPoolExecutor(max_workers=2) as x:assert sum(x.map(worker,orders))==1

def test_synthetic_only(lab):
 e,t=setup(lab);o=order(e,t);o['synthetic']=False
 with pytest.raises(ValueError):e.issue(M,o)

def test_no_cap_recycling(lab):
 e,t,v=issued(lab,cap=500);e.refund(M,req('refund',voucher=v,refund_minor=10000))
 with pytest.raises(ValueError):e.issue(M,order(e,t,oid='new'))

def test_policy_version_immutable(lab):
 e,t=setup(lab);o=order(e,t);r=e.issue(M,o);setup(lab,policy='p2',num=3,makecap=False);assert e.view(U)[0]['policy_version']=='p' and r['looi_units']==1000

def test_http(tmp_path,monkeypatch):
 import importlib,sys
 monkeypatch.setenv('LOOI_DB',str(tmp_path/'http.db'));sys.modules.pop('baseline_app021',None);a=importlib.import_module('baseline_app021');from fastapi.testclient import TestClient
 with TestClient(a.app) as c:
  assert c.get('/api/vouchers').status_code==403;assert c.get('/demo/accounts',headers={'origin':'https://evil.example'}).status_code==403;tokens=c.get('/demo/accounts').json();h={'Authorization':'Bearer '+tokens[M]};assert c.post('/api/issue',json={'synthetic':True},headers=h).status_code==400;assert c.get('/api/vouchers',headers=h).json()==[];assert c.post('/api/cap_propose',json=req('cap',currency='MYR',budget_minor=500),headers=h).status_code==200

def test_concurrent_refund_confirm(lab):
 e,t,v=issued(lab);t[0]+=timedelta(days=7);reserve(e,v);e.member_confirm(U,req('mc',id='r'))
 def settle():
  try:e.confirm(M,req('confirm',id='r'));return True
  except ValueError:return False
 def refund():return e.refund(M,req('refund',voucher=v,refund_minor=10000))
 with ThreadPoolExecutor(max_workers=2) as x:
  a=x.submit(settle);b=x.submit(refund);settled=a.result();r=b.result()
 s=state(e);assert s['used']['minor']==(100 if settled else 0);assert s['reversed']['minor']==(400 if settled else 500);assert r['refund_exception_minor']==(100 if settled else 0)

def test_http_full_flow(tmp_path,monkeypatch):
 import importlib,sys
 monkeypatch.setenv('LOOI_DB',str(tmp_path/'full.db'));sys.modules.pop('baseline_app021',None);a=importlib.import_module('baseline_app021');from fastapi.testclient import TestClient
 t=[datetime(2026,11,27,tzinfo=timezone.utc)];a.e.clock=lambda:t[0]
 with TestClient(a.app) as c:
  tokens=c.get('/demo/accounts').json()
  def post(actor,action,p,code=200):
   r=c.post('/api/'+action,json=p,headers={'Authorization':'Bearer '+tokens[actor]});assert r.status_code==code,r.text;return r.json()
  post(M,'cap_propose',req('cap',currency='MYR',budget_minor=1500));post(C,'cap_approve',req('capapprove',currency='MYR'))
  post(M,'propose',dict(id='p',currency='MYR',budget_minor=1500,rate_bps=500,units_numerator=2,units_denominator=1,expiry_days=30,synthetic=True));post(C,'approve',dict(id='p',synthetic=True))
  o=dict(order_id='o',policy='p',member=U,currency='MYR',paid_minor=10000,gross_margin_minor=3500,other_cost_minor=1200,tenant='A',synthetic=True,issued_at=t[0].isoformat());env=post(C,'fixture',o);v=post(M,'issue',req('issue',envelope=env))['id'];t[0]+=timedelta(days=7)
  post(M,'reserve',req('reserve',id='r',voucher=v,units=200));s=c.get('/api/vouchers',headers={'Authorization':'Bearer '+tokens[U]}).json()[0];assert s['reservations'][0]['id']=='r';post('member-b','member_confirm',req('wrong',id='r'),400);post(U,'member_confirm',req('mc',id='r'));post(M,'confirm',req('confirm',id='r'));r=post(M,'refund',req('refund',voucher=v,refund_minor=10000));assert r['refund_exception_minor']==100
