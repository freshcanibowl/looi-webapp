from datetime import datetime,timezone,timedelta
from concurrent.futures import ThreadPoolExecutor
import pytest,sqlite3
from engine import Engine
@pytest.fixture
def lab(tmp_path):
    clock=[datetime(2026,11,27,15,tzinfo=timezone.utc)];e=Engine(tmp_path/'db',lambda:clock[0]);p=dict(id='c',budget=15000,rate=500,margin=3500,fees=200,commission=1000,other=500,local_split=10000,synthetic=True);e.create('merchant-a','c',p);return e,clock,p
def issue(e,key='o',**kw):return e.issue('merchant-a',key,dict(campaign='c',order=key,member='member-a',paid_sen=10000,synthetic=True)|kw)
def redeem(e,key='r',**kw):return e.redeem('merchant-a',key,dict(id='merchant-a:o',member='member-a',amount=100,basket=2000,synthetic=True)|kw)
def refund(e,key='f',**kw):return e.refund('merchant-a',key,dict(id='merchant-a:o',amount=10000,synthetic=True)|kw)
def test_exact_schedule(lab):
 e,t,_=lab;issue(e);v=e.list('member-a','member')[0];assert sum(v['schedule'])==500 and v['available']==0;t[0]+=timedelta(hours=1);assert e.list('member-a','member')[0]['available']==72;t[0]+=timedelta(days=6);assert e.list('member-a','member')[0]['available']==500
def test_idempotency(lab):
 e,_,_=lab;assert issue(e)==issue(e);assert len(e.list('member-a','member'))==1
 with pytest.raises(ValueError):issue(e,paid_sen=20000)
def test_duplicate_order(lab):
 e,_,_=lab;issue(e)
 with pytest.raises(sqlite3.IntegrityError):issue(e,'new',order='o')
def test_budget(lab):
 e,_,_=lab;issue(e,paid_sen=300000)
 with pytest.raises(ValueError):issue(e,'another')
def test_margin(lab):
 e,_,p=lab
 with pytest.raises(ValueError):e.create('merchant-a','bad',p|{'id':'bad','rate':2000,'margin':3000})
 with pytest.raises(ValueError):issue(e,paid_sen=100)
def test_alliance_disabled(lab):
 e,_,p=lab
 with pytest.raises(ValueError):e.create('merchant-a','bad',p|{'id':'bad','local_split':7000})
def test_real_denied(lab):
 e,_,_=lab
 with pytest.raises(ValueError):issue(e,synthetic=False)
def test_cross_tenant(lab):
 e,t,_=lab;issue(e);t[0]+=timedelta(days=8)
 assert not e.list('merchant-b','merchant') and not e.list('member-b','member')
 with pytest.raises(ValueError):e.redeem('merchant-b','r',dict(id='merchant-a:o',member='member-a',amount=100,basket=2000,synthetic=True))
def test_locked(lab):
 e,_,_=lab;issue(e)
 with pytest.raises(ValueError):redeem(e)
def test_redeem_idempotent(lab):
 e,t,_=lab;issue(e);t[0]+=timedelta(days=8);assert redeem(e)==redeem(e);assert e.list('member-a','member')[0]['redeemed']==100
def test_refund_unspent(lab):
 e,t,_=lab;issue(e);assert refund(e)['reversed']==500;t[0]+=timedelta(days=8);assert e.list('member-a','member')[0]['available']==0
def test_refund_spent(lab):
 e,t,_=lab;issue(e);t[0]+=timedelta(days=8);redeem(e);assert refund(e)=={'reversed':400,'exception':100,'synthetic':True}
def test_partial_refund(lab):
 e,t,_=lab;issue(e);refund(e,amount=5000);t[0]+=timedelta(days=8);v=e.list('member-a','member')[0];assert v['available']==250 and v['issued']==v['locked']+v['available']+v['redeemed']+v['reversed']
def test_concurrent(lab):
 e,t,_=lab;issue(e);t[0]+=timedelta(days=8)
 def attempt(k):
  try:redeem(e,k,amount=500);return True
  except ValueError:return False
 with ThreadPoolExecutor(2) as pool:assert sum(pool.map(attempt,['a','b']))==1
def test_wrong_member(lab):
 e,t,_=lab;issue(e);t[0]+=timedelta(days=8)
 with pytest.raises(ValueError):redeem(e,member='member-b')
def test_audit_and_isolation(lab):
 e,t,_=lab;issue(e);t[0]+=timedelta(days=8);redeem(e);assert e.inspect('merchant-a')['chain_valid'];assert not e.inspect('merchant-b')['events']
 with e.tx() as c:
  assert c.execute('SELECT count(*) FROM reward_points').fetchone()[0]==0;assert c.execute('SELECT count(*) FROM sponsored_benefits').fetchone()[0]==0;assert c.execute('SELECT count(*) FROM outbox').fetchone()[0]==3
  c.execute("UPDATE commercial_events SET payload='tampered' WHERE seq=1")
 assert not e.inspect('merchant-a')['chain_valid']
def test_integer_and_overrefund(lab):
 e,_,_=lab
 with pytest.raises(ValueError):issue(e,paid_sen=True)
 issue(e)
 with pytest.raises(ValueError):refund(e,amount=10001)
def test_http(tmp_path,monkeypatch):
 monkeypatch.setenv('LOOI_DB',str(tmp_path/'http.db'));from app import app
 from fastapi.testclient import TestClient
 c=TestClient(app);assert c.get('/').status_code==200;assert c.get('/api/vouchers').status_code==403;a=c.get('/demo/accounts').json();h={'Authorization':'Bearer '+a['member-a']['token'],'Idempotency-Key':'x'};assert c.post('/api/issue',headers=h,json={'synthetic':True}).status_code==403;assert c.get('/api/vouchers',headers=h).json()==[];assert c.get('/demo/accounts',headers={'origin':'https://evil.example'}).status_code==403
