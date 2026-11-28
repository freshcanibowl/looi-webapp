"""Build 02.1: synthetic only. Immutable policy IDs are versions; integer conversion lots."""
import json, math, secrets, re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives import serialization
from core import Engine as PolicyEngine, ACTORS, CURRENCIES, require, integer, digest
ZONES={'MYR':'Asia/Kuala_Lumpur','SGD':'Asia/Singapore','IDR':'Asia/Jakarta','THB':'Asia/Bangkok','PHP':'Asia/Manila','JPY':'Asia/Tokyo'} # single market timezone fixture per currency, not universal

def canonical(p): return json.dumps(p,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def ident(v):
 require(isinstance(v,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,80}',v),'invalid id');return v

def fields(p,keys):
 require(type(p) is dict and set(p)==set(keys.split()) and p.get('synthetic') is True,'explicit synthetic fields required')

class Engine(PolicyEngine):
 def __init__(self,path,clock=lambda:datetime.now(timezone.utc)):
  super().__init__(path,clock)
  with self.tx() as c:
   c.executescript('''CREATE TABLE IF NOT EXISTS caps(tenant TEXT,currency TEXT,amount INTEGER NOT NULL CHECK(amount>0),maker TEXT,checker TEXT,PRIMARY KEY(tenant,currency));
   CREATE TABLE IF NOT EXISTS dual_meta(id TEXT PRIMARY KEY,lot_minor INTEGER NOT NULL,lot_units INTEGER NOT NULL,expired INTEGER NOT NULL DEFAULT 0,signature TEXT NOT NULL,order_payload TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS reservations(id TEXT PRIMARY KEY,voucher TEXT NOT NULL,tenant TEXT NOT NULL,member TEXT NOT NULL,lots INTEGER NOT NULL CHECK(lots>0),state TEXT NOT NULL,deadline TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS dual_requests(actor TEXT,key TEXT,hash TEXT,result TEXT,PRIMARY KEY(actor,key));
   CREATE TABLE IF NOT EXISTS local_keys(id INTEGER PRIMARY KEY CHECK(id=1),private_hex TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS refund_exceptions(id TEXT PRIMARY KEY,voucher TEXT,tenant TEXT,currency TEXT,minor INTEGER,units INTEGER);
   ''')
   require(not c.execute('SELECT 1 FROM commercial v LEFT JOIN dual_meta m ON m.id=v.id WHERE m.id IS NULL LIMIT 1').fetchone(),'legacy database migration not supported; use fresh DB')
   if not c.execute('SELECT 1 FROM local_keys').fetchone():
    key=Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.Raw,serialization.PrivateFormat.Raw,serialization.NoEncryption()).hex();c.execute('INSERT INTO local_keys VALUES(1,?)',(key,))
 def key(self,c):return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(c.execute('SELECT private_hex FROM local_keys WHERE id=1').fetchone()[0]))
 def public_key(self):
  with self.tx() as c:return self.key(c).public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw).hex()
 def now(self):
  t=self.clock();require(t.tzinfo is not None,'clock must be aware');return t.astimezone(timezone.utc)
 def run(self,actor,key,kind,p,fn):
  ident(key);require(p.get('synthetic') is True,'synthetic only');h=digest([kind,p]);require(actor in ACTORS,'role denied')
  with self.tx() as c:
   old=c.execute('SELECT * FROM dual_requests WHERE actor=? AND key=?',(actor,key)).fetchone()
   if old:require(old['hash']==h,'idempotency conflict');return json.loads(old['result'])
   r=fn(c);self.audit(c,actor,kind,p);c.execute('INSERT INTO dual_requests VALUES(?,?,?,?)',(actor,key,h,json.dumps(r)));return r
 def cap_propose(self,actor,p):
  fields(p,'currency budget_minor synthetic key');t=self.role(actor,'maker');require(p['currency'] in CURRENCIES,'currency');b=integer(p['budget_minor'],1)
  def f(c):
   c.execute('INSERT INTO caps VALUES(?,?,?,?,NULL)',(t,p['currency'],b,actor));return {'status':'PENDING','synthetic':True}
  return self.run(actor,p['key'],'cap_propose',p,f)
 def cap_approve(self,actor,p):
  fields(p,'currency synthetic key');t=self.role(actor,'checker')
  def f(c):
   a=c.execute('SELECT * FROM caps WHERE tenant=? AND currency=?',(t,p['currency'])).fetchone();require(a and not a['checker'] and a['maker']!=actor,'cap approval denied');c.execute('UPDATE caps SET checker=? WHERE tenant=? AND currency=?',(actor,t,p['currency']));return {'status':'APPROVED','synthetic':True}
  return self.run(actor,p['key'],'cap_approve',p,f)
 def fixture(self,actor,p):
  t=self.role(actor,'checker');self.order_fields(p);require(p['tenant']==t,'tenant denied')
  with self.tx() as c:
   return {'payload':p,'signature':self.key(c).sign(canonical(p)).hex(),'evidence_level':'E1_LOCAL_SYNTHETIC'}
 def order_fields(self,p):
  fields(p,'order_id policy member currency paid_minor gross_margin_minor other_cost_minor tenant synthetic issued_at');ident(p['order_id']);ident(p['policy']);require(p['member'] in ('member-a','member-b'),'member denied');require(p['currency'] in CURRENCIES,'currency');paid=integer(p['paid_minor'],1);integer(p['gross_margin_minor'],0,paid);integer(p['other_cost_minor']);ts=datetime.fromisoformat(p['issued_at']);require(ts.tzinfo is not None,'timestamp');require(0<=(self.now()-ts).total_seconds()<=300,'stale/future order evidence')
 def issue(self,actor,p):
  fields(p,'key envelope synthetic');t=self.role(actor,'maker');env=p['envelope'];require(type(env) is dict and set(env)=={'payload','signature','evidence_level'} and env['evidence_level']=='E1_LOCAL_SYNTHETIC','envelope');o=env['payload']
  def f(c):
   self.order_fields(o);require(o['tenant']==t,'tenant denied')
   try:self.key(c).public_key().verify(bytes.fromhex(env['signature']),canonical(o))
   except Exception:raise ValueError('signature denied') from None
   a=c.execute('SELECT * FROM policy WHERE id=? AND tenant=? AND checker IS NOT NULL',(o['policy'],t)).fetchone();require(a and a['currency']==o['currency'],'policy denied');cap=c.execute('SELECT * FROM caps WHERE tenant=? AND currency=? AND checker IS NOT NULL',(t,o['currency'])).fetchone();require(cap,'global cap required')
   face=o['paid_minor']*a['rate']//10000;g=math.gcd(a['num'],a['den']);lm=a['den']//g;lu=a['num']//g;require(face>0 and face%lm==0 and o['gross_margin_minor']>o['other_cost_minor']+face,'margin or non-exact conversion');units=face//lm*lu;integer(units,1,10**12)
   for sql,params,limit in [('SELECT COALESCE(SUM(face),0) FROM commercial WHERE policy=?',(a['id'],),a['budget']),('SELECT COALESCE(SUM(face),0) FROM commercial WHERE tenant=? AND currency=?',(t,o['currency']),cap['amount'])]:require(c.execute(sql,params).fetchone()[0]+face<=limit,'budget exceeded')
   vid=t+':'+o['order_id'];c.execute('INSERT INTO commercial(id,tenant,member,policy,currency,paid,face,units,created) VALUES(?,?,?,?,?,?,?,?,?)',(vid,t,o['member'],a['id'],o['currency'],o['paid_minor'],face,units,self.now().isoformat()));c.execute('INSERT INTO dual_meta(id,lot_minor,lot_units,signature,order_payload) VALUES(?,?,?,?,?)',(vid,lm,lu,env['signature'],canonical(o).decode()));return {'id':vid,'voucher_minor':face,'looi_units':units,'currency':o['currency'],'policy_version':a['id'],'evidence_level':'E1_LOCAL_SYNTHETIC','synthetic':True}
  return self.run(actor,p['key'],'signed_issue',p,f)
 def load(self,c,vid):
  v=c.execute('SELECT v.*,m.lot_minor,m.lot_units,m.expired,p.expiry,p.rate FROM commercial v JOIN dual_meta m ON v.id=m.id JOIN policy p ON p.id=v.policy WHERE v.id=?',(vid,)).fetchone();require(v,'voucher denied');return v
 def days(self,v):
  zone=ZoneInfo(ZONES[v['currency']]);return (self.now().astimezone(zone).date()-datetime.fromisoformat(v['created']).astimezone(zone).date()).days
 def sweep(self,c,v):
  now=self.now().isoformat();count=c.execute("UPDATE reservations SET state='EXPIRED' WHERE voucher=? AND state IN ('RESERVED','MEMBER_CONFIRMED') AND deadline<=?",(v['id'],now)).rowcount
  if count:self.audit(c,'system','reservation_timeout', {'voucher':v['id'],'count':count,'at':now})
  if self.days(v)>=v['expiry']:
   count=c.execute("UPDATE reservations SET state='EXPIRED' WHERE voucher=? AND state IN ('RESERVED','MEMBER_CONFIRMED')",(v['id'],)).rowcount;remaining=v['face']//v['lot_minor']-v['used']-v['reversed'];c.execute('UPDATE dual_meta SET expired=? WHERE id=?',(remaining,v['id']))
   if count or remaining!=v['expired']:self.audit(c,'system','voucher_expiry',{'voucher':v['id'],'expired_lots':remaining,'at':now})
  return self.load(c,v['id'])
 def state(self,c,v):
  total=v['face']//v['lot_minor'];days=max(0,min(7,self.days(v)));q,r=divmod(total,7);released=q*days+min(days,r);remaining=total-v['used']-v['reversed']-v['expired'];reserved=c.execute("SELECT COALESCE(SUM(lots),0) FROM reservations WHERE voucher=? AND state IN ('RESERVED','MEMBER_CONFIRMED')",(v['id'],)).fetchone()[0];available=max(0,min(remaining,released-v['used'])-reserved);locked=remaining-reserved-available;parts=dict(locked=locked,available=available,reserved=reserved,used=v['used'],reversed=v['reversed'],expired=v['expired']);require(min(parts.values())>=0 and sum(parts.values())==total,'invariant failed');return {'id':v['id'],'currency':v['currency'],'policy_version':v['policy'],'issued_minor':v['face'],'issued_units':v['units'],'lot_minor':v['lot_minor'],'lot_units':v['lot_units'],'states':{k:{'minor':n*v['lot_minor'],'units':n*v['lot_units']} for k,n in parts.items()},'reservations':[dict(id=r['id'],state=r['state'],deadline=r['deadline'],minor=r['lots']*v['lot_minor'],units=r['lots']*v['lot_units']) for r in c.execute('SELECT * FROM reservations WHERE voucher=? ORDER BY id',(v['id'],))],'synthetic':True}
 def reserve(self,actor,p):
  fields(p,'key id voucher units synthetic');t=self.role(actor,'maker');ident(p['id']);u=integer(p['units'],1,10**12)
  def f(c):
   v=self.load(c,p['voucher']);require(v['tenant']==t,'tenant denied');v=self.sweep(c,v);s=self.state(c,v);require(u%v['lot_units']==0 and u<=s['states']['available']['units'],'unavailable or non-exact');from datetime import timedelta
   deadline=(self.now()+timedelta(minutes=10)).isoformat();c.execute('INSERT INTO reservations VALUES(?,?,?,?,?,?,?)',(p['id'],v['id'],t,v['member'],u//v['lot_units'],'RESERVED',deadline));return {'id':p['id'],'state':'RESERVED','deadline':deadline,'synthetic':True}
  return self.run(actor,p['key'],'reserve',p,f)
 def transition(self,actor,p,action):
  fields(p,'key id synthetic');role,t=ACTORS.get(actor,('',''))
  def f(c):
   r=c.execute('SELECT * FROM reservations WHERE id=?',(p['id'],)).fetchone();require(r and ((role=='member' and r['member']==t) or (role=='maker' and r['tenant']==t)),'reservation denied');v=self.sweep(c,self.load(c,r['voucher']));r=c.execute('SELECT * FROM reservations WHERE id=?',(p['id'],)).fetchone();state=r['state']
   if action=='member_confirm':require(role=='member' and state=='RESERVED','confirmation denied');new='MEMBER_CONFIRMED'
   elif action=='confirm':
    require(role=='maker' and state=='MEMBER_CONFIRMED','consumer confirmation required');new='SETTLED';c.execute('UPDATE commercial SET used=used+? WHERE id=?',(r['lots'],v['id']));c.execute('INSERT INTO settlement VALUES(?,?,?,?,?)',('redeem:'+r['id'],v['tenant'],v['currency'],r['lots']*v['lot_minor'],'SIMULATED_DISCOUNT'))
   else:require(state in ('RESERVED','MEMBER_CONFIRMED'),'cancel denied');new='CANCELLED'
   c.execute('UPDATE reservations SET state=? WHERE id=?',(new,r['id']));self.state(c,self.load(c,v['id']));return {'id':r['id'],'state':new,'synthetic':True}
  return self.run(actor,p['key'],action,p,f)
 def member_confirm(self,a,p):return self.transition(a,p,'member_confirm')
 def confirm(self,a,p):return self.transition(a,p,'confirm')
 def cancel(self,a,p):return self.transition(a,p,'cancel')
 def refund(self,actor,p):
  fields(p,'key voucher refund_minor synthetic');t=self.role(actor,'maker');amount=integer(p['refund_minor'],1)
  def f(c):
   v=self.load(c,p['voucher']);require(v['tenant']==t,'tenant denied');v=self.sweep(c,v);cum=v['refunded']+amount;require(cum<=v['paid'],'overrefund');total=v['face']//v['lot_minor'];target=(v['paid']-cum)*v['rate']//10000//v['lot_minor'];rev=min(total-v['used'],total-target);require(rev>=v['reversed'],'refund invariant');c.execute("UPDATE reservations SET state='CANCELLED' WHERE voucher=? AND state IN ('RESERVED','MEMBER_CONFIRMED')",(v['id'],));c.execute('UPDATE commercial SET refunded=?,reversed=? WHERE id=?',(cum,rev,v['id']));c.execute('UPDATE dual_meta SET expired=? WHERE id=?',(min(v['expired'],total-v['used']-rev),v['id']));ex=max(0,v['used']-target);c.execute('INSERT OR REPLACE INTO refund_exceptions VALUES(?,?,?,?,?,?)',(v['id'],v['id'],t,v['currency'],ex*v['lot_minor'],ex*v['lot_units']));s=self.state(c,self.load(c,v['id']));return s|{'refund_exception_minor':ex*v['lot_minor'],'refund_exception_units':ex*v['lot_units'],'cumulative_refunded_minor':cum}
  return self.run(actor,p['key'],'refund',p,f)
 def view(self,actor):
  require(actor in ACTORS,'denied');role,t=ACTORS[actor]
  with self.tx() as c:
   ids=[r[0] for r in c.execute('SELECT id FROM commercial WHERE '+('member=?' if role=='member' else 'tenant=?'),(t,))];return [self.state(c,self.sweep(c,self.load(c,i))) for i in ids]
