"""Independent synthetic ACE Merchant entitlement engine. No payment or clinical integration."""
import sqlite3,json,hashlib
from contextlib import contextmanager
from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo
from legacy.engine import require,integer,digest
CURRENCIES={'MYR':2,'SGD':2,'IDR':2,'THB':2,'PHP':2,'JPY':0} # ISO minor-unit examples, not FX
ACTORS={'ace-maker-a':('maker','A'),'ace-checker-a':('checker','A'),'ace-maker-b':('maker','B'),'ace-checker-b':('checker','B'),'member-a':('member','member-a'),'member-b':('member','member-b')}
class Engine:
 def __init__(self,path,clock=lambda:datetime.now(timezone.utc)):
  self.path=str(path);self.clock=clock
  with self.tx() as c:
   c.executescript('''CREATE TABLE IF NOT EXISTS policy(id TEXT PRIMARY KEY,tenant TEXT,currency TEXT,budget INTEGER,rate INTEGER,num INTEGER,den INTEGER,maker TEXT,checker TEXT,expiry INTEGER);
   CREATE TABLE IF NOT EXISTS commercial(id TEXT PRIMARY KEY,tenant TEXT,member TEXT,policy TEXT,currency TEXT,paid INTEGER,face INTEGER,units INTEGER,created TEXT,used INTEGER DEFAULT 0,reversed INTEGER DEFAULT 0,refunded INTEGER DEFAULT 0);
   CREATE TABLE IF NOT EXISTS reward_points(id TEXT PRIMARY KEY,member TEXT,units INTEGER);
   CREATE TABLE IF NOT EXISTS care_benefits(id TEXT PRIMARY KEY,member TEXT,currency TEXT,ceiling INTEGER);
   CREATE TABLE IF NOT EXISTS settlement(id TEXT PRIMARY KEY,tenant TEXT,currency TEXT,minor INTEGER,status TEXT);
   CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY,actor TEXT,kind TEXT,payload TEXT,prev TEXT,hash TEXT);''')
 @contextmanager
 def tx(self):
  c=sqlite3.connect(self.path,timeout=10);c.row_factory=sqlite3.Row;c.execute('BEGIN IMMEDIATE')
  try:yield c;c.commit()
  except BaseException:c.rollback();raise
  finally:c.close()
 def role(self,actor,role):
  require(actor in ACTORS and ACTORS[actor][0]==role,'role denied');return ACTORS[actor][1]
 def audit(self,c,actor,kind,p):
  last=c.execute('SELECT hash FROM audit ORDER BY seq DESC LIMIT 1').fetchone();prev=last[0] if last else 'GENESIS';data=json.dumps(p,sort_keys=True);c.execute('INSERT INTO audit(actor,kind,payload,prev,hash) VALUES(?,?,?,?,?)',(actor,kind,data,prev,digest([prev,actor,kind,data])))
 def propose(self,actor,p):
  t=self.role(actor,'maker');require(p.get('synthetic') is True,'synthetic only');require(set(p)=={'id','currency','budget_minor','rate_bps','units_numerator','units_denominator','expiry_days','synthetic'},'explicit policy required');require(p['currency'] in CURRENCIES,'unsupported currency');require(isinstance(p['id'],str) and 0<len(p['id'])<=64,'invalid id');b=integer(p['budget_minor'],1);r=integer(p['rate_bps'],500,2000);n=integer(p['units_numerator'],1,1000000);d=integer(p['units_denominator'],1,1000000);exp=integer(p['expiry_days'],8,365)
  with self.tx() as c:
   c.execute('INSERT INTO policy VALUES(?,?,?,?,?,?,?,?,NULL,?)',(p['id'],t,p['currency'],b,r,n,d,actor,exp));self.audit(c,actor,'propose',p)
  return {'id':p['id'],'status':'PENDING','synthetic':True}
 def approve(self,actor,p):
  t=self.role(actor,'checker');require(p.get('synthetic') is True,'synthetic only')
  with self.tx() as c:
   a=c.execute('SELECT * FROM policy WHERE id=? AND tenant=?',(p['id'],t)).fetchone();require(a and not a['checker'] and a['maker']!=actor,'approval denied');c.execute('UPDATE policy SET checker=? WHERE id=?',(actor,p['id']));self.audit(c,actor,'approve',p)
  return {'status':'APPROVED','synthetic':True}
 def issue(self,actor,p):
  t=self.role(actor,'maker');require(p.get('synthetic') is True,'synthetic only');require(set(p)=={'order_id','policy','member','currency','paid_minor','gross_margin_minor','other_cost_minor','synthetic'},'invalid fields');require(p['member'] in ('member-a','member-b'),'member denied');require(isinstance(p['order_id'],str) and 0<len(p['order_id'])<=80,'invalid id');paid=integer(p['paid_minor'],1);margin=integer(p['gross_margin_minor'],0,paid);cost=integer(p['other_cost_minor']);vid=t+':'+p['order_id']
  with self.tx() as c:
   a=c.execute('SELECT * FROM policy WHERE id=? AND tenant=? AND checker IS NOT NULL',(p['policy'],t)).fetchone();require(a and a['currency']==p['currency'],'policy or currency denied');face=paid*a['rate']//10000;units=face*a['num']//a['den'];require(face>0 and units>0 and margin>cost+face,'margin or zero units');require(units*a['den']%a['num']==0 and units*a['den']//a['num']==face,'non-exact conversion; revise policy');used=c.execute('SELECT COALESCE(SUM(face),0) FROM commercial WHERE policy=?',(a['id'],)).fetchone()[0];require(used+face<=a['budget'],'budget exceeded');c.execute('INSERT INTO commercial(id,tenant,member,policy,currency,paid,face,units,created) VALUES(?,?,?,?,?,?,?,?,?)',(vid,t,p['member'],a['id'],a['currency'],paid,face,units,self.clock().isoformat()));self.audit(c,actor,'issue',p)
  return {'id':vid,'currency':p['currency'],'paid_minor':paid,'voucher_minor':face,'looi_units':units,'policy_id':a['id'],'synthetic':True,'cash_value_guaranteed':False}
 def view(self,actor):
  require(actor in ACTORS,'denied');role,t=ACTORS[actor]
  with self.tx() as c:
   rows=c.execute('SELECT v.*,p.expiry FROM commercial v JOIN policy p ON v.policy=p.id WHERE '+('v.member=?' if role=='member' else 'v.tenant=?'),(t,));out=[]
   for v in rows:
    days=(self.clock().astimezone(ZoneInfo('Asia/Kuala_Lumpur')).date()-datetime.fromisoformat(v['created']).astimezone(ZoneInfo('Asia/Kuala_Lumpur')).date()).days;q,r=divmod(v['units'],7);released=min(7,max(0,days))*q+min(max(0,days),r);out.append(dict(v)|{'unlocked_units':0 if days>=v['expiry'] else released,'expired':days>=v['expiry'],'synthetic':True})
   return out
