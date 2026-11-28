"""Synthetic governance layer. Reuses dual Engine under a single outer SQLite transaction.
Only provisioned A/B organizations and member-a/b supported by inherited engine.
"""
import contextvars, hashlib, hmac, json, secrets, sqlite3, base64, io
import qrcode
from contextlib import contextmanager
from datetime import timedelta, datetime
from dual import Engine, ACTORS, CURRENCIES, require, integer, ident, canonical, fields
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ROLES={'owner','maker','checker','cashier','auditor','member'}
def hashed(s):return hashlib.sha256(s.encode()).hexdigest()
def pw_hash(p,s):return hashlib.scrypt(p.encode(),salt=bytes.fromhex(s),n=2**14,r=8,p=1).hex()
class Trust(Engine):
 def __init__(self,path,clock=None):
  self.active=contextvars.ContextVar('active',default=None);self.principal=contextvars.ContextVar('principal',default=None)
  super().__init__(path,**({'clock':clock} if clock else {}))
  with self.tx() as c:
   c.executescript('''CREATE TABLE IF NOT EXISTS orgs(id TEXT PRIMARY KEY, name TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS identities(id TEXT PRIMARY KEY, org TEXT NOT NULL, role TEXT NOT NULL, salt TEXT NOT NULL, password TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1);
   CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY, identity TEXT NOT NULL, expires TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS budget_versions(id TEXT PRIMARY KEY, org TEXT,currency TEXT,amount INTEGER,maker TEXT,checker TEXT,created TEXT);
   CREATE TABLE IF NOT EXISTS checkout(id TEXT PRIMARY KEY,org TEXT,member TEXT,currency TEXT,invoice_minor INTEGER,reservation TEXT UNIQUE,qr_hash TEXT,confirmed INTEGER DEFAULT 0);
   CREATE TABLE IF NOT EXISTS refund_proofs(id TEXT PRIMARY KEY,org TEXT,voucher TEXT,amount INTEGER,envelope TEXT);
   CREATE TABLE IF NOT EXISTS signed_audit(seq INTEGER PRIMARY KEY, payload TEXT NOT NULL, signature TEXT NOT NULL);
   ''')
   require(not c.execute('SELECT 1 FROM audit a LEFT JOIN signed_audit s ON a.seq=s.seq WHERE s.seq IS NULL LIMIT 1').fetchone(),'fresh database required')
 @contextmanager
 def tx(self):
  old=self.active.get()
  if old is not None:yield old;return
  with super().tx() as c:
   token=self.active.set(c)
   try:yield c
   finally:self.active.reset(token)
 def audit(self,c,actor,kind,p):
  actual=self.principal.get() or actor
  super().audit(c,actual,kind,p)
  row=dict(c.execute('SELECT * FROM audit ORDER BY seq DESC LIMIT 1').fetchone());payload=canonical(row)
  c.execute('INSERT INTO signed_audit VALUES(?,?,?)',(row['seq'],payload.decode(),self.key(c).sign(payload).hex()))
 def provision_org(self,org,name):
  require(org in ('A','B') and isinstance(name,str) and 0<len(name)<=100,'synthetic org A/B only')
  with self.tx() as c:c.execute('INSERT INTO orgs VALUES(?,?)',(org,name))
 def provision(self,uid,org,role,password):
  ident(uid);require(role in ROLES and isinstance(password,str) and 14<=len(password)<=128,'invalid provisioning');salt=secrets.token_hex(16)
  with self.tx() as c:
   if role=='member':require(uid in ('member-a','member-b') and org==uid,'member identity')
   else:require(c.execute('SELECT 1 FROM orgs WHERE id=?',(org,)).fetchone(),'unknown org')
   c.execute('INSERT INTO identities(id,org,role,salt,password) VALUES(?,?,?,?,?)',(uid,org,role,salt,pw_hash(password,salt)))
 def login(self,uid,pw):
  require(isinstance(uid,str) and isinstance(pw,str) and len(pw)<=128,'denied')
  with self.tx() as c:
   u=c.execute('SELECT * FROM identities WHERE id=? AND enabled=1',(uid,)).fetchone();candidate=pw_hash(pw,u['salt'] if u else '00'*16);require(u and hmac.compare_digest(candidate,u['password']),'denied');token=secrets.token_urlsafe(32);c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashed(token),uid,(self.now()+timedelta(hours=1)).isoformat()));return token
 def auth(self,c,token):
  require(isinstance(token,str) and len(token)<=128,'denied');u=c.execute('SELECT i.* FROM sessions s JOIN identities i ON i.id=s.identity WHERE s.hash=? AND s.expires>? AND i.enabled=1',(hashed(token),self.now().isoformat())).fetchone();require(u,'session denied');return u
 def alias(self,u,role):return u['id'] if role=='member' else 'ace-'+role+'-'+u['org'].lower()
 def call(self,token,action,p):
  require(type(p) is dict,'object required')
  with self.tx() as c:
   u=self.auth(c,token);role=u['role'];org=u['org'];uid=u['id'];ctx=self.principal.set(uid)
   try:
    if action=='logout':c.execute('DELETE FROM sessions WHERE hash=?',(hashed(token),));return {'status':'logged out'}
    if action=='me':return {'id':uid,'org':org,'role':role,'synthetic':True}
    if action=='view':return self.view(self.alias(u,'member' if role=='member' else 'maker'))
    if action=='audit':
     require(role=='auditor','denied');return self.scoped_audit(c,org)
    require(p.get('synthetic') is True,'synthetic only')
    if action=='budget_propose':
     require(role=='owner','denied');fields(p,'id currency amount synthetic');ident(p['id']);require(p['currency'] in CURRENCIES,'currency');amount=integer(p['amount'],1);c.execute('INSERT INTO budget_versions VALUES(?,?,?,?,?,NULL,?)',(p['id'],org,p['currency'],amount,uid,self.now().isoformat()));self.audit(c,uid,action,p);return {'status':'PENDING'}
    if action=='budget_approve':
     require(role=='checker','denied');fields(p,'id synthetic');b=c.execute('SELECT * FROM budget_versions WHERE id=? AND org=?',(p['id'],org)).fetchone();require(b and not b['checker'] and b['maker']!=uid,'denied');require(not c.execute('SELECT 1 FROM budget_versions WHERE org=? AND currency=? AND checker IS NOT NULL AND rowid>(SELECT rowid FROM budget_versions WHERE id=?)',(org,b['currency'],b['id'])).fetchone(),'superseded budget');used=c.execute('SELECT COALESCE(SUM(face),0) FROM commercial WHERE tenant=? AND currency=?',(org,b['currency'])).fetchone()[0];require(b['amount']>=used,'below cumulative issuance');c.execute('UPDATE budget_versions SET checker=? WHERE id=?',(uid,b['id']));c.execute('INSERT INTO caps VALUES(?,?,?,?,?) ON CONFLICT(tenant,currency) DO UPDATE SET amount=excluded.amount,maker=excluded.maker,checker=excluded.checker',(org,b['currency'],b['amount'],b['maker'],uid));self.audit(c,uid,action,p);return {'status':'APPROVED'}
    if action in ('propose','approve','fixture','issue'):
     expected={'propose':'maker','approve':'checker','fixture':'checker','issue':'maker'}[action];require(role==expected,'denied');return getattr(self,action)(self.alias(u,expected),p)
    if action=='reserve':
     require(role=='cashier','denied');fields(p,'key id voucher units checkout_id invoice_minor currency synthetic');ident(p['checkout_id']);v=self.load(c,p['voucher']);require(v['tenant']==org and p['currency']==v['currency'],'denied');invoice=integer(p['invoice_minor'],1);units=integer(p['units'],1);require(units%v['lot_units']==0 and units//v['lot_units']*v['lot_minor']<=invoice,'invoice bound');qr=secrets.token_urlsafe(32);r=self.reserve(self.alias(u,'maker'),{k:p[k] for k in ('key','id','voucher','units','synthetic')});c.execute('INSERT INTO checkout(id,org,member,currency,invoice_minor,reservation,qr_hash) VALUES(?,?,?,?,?,?,?)',(p['checkout_id'],org,v['member'],v['currency'],invoice,p['id'],hashed(qr)));self.audit(c,uid,'checkout_bound',{k:v for k,v in p.items() if k!='key'});img=io.BytesIO();qrcode.make(qr).save(img,format='PNG');return r|{'checkout_id':p['checkout_id'],'qr_token':qr,'qr_png_base64':base64.b64encode(img.getvalue()).decode(),'qr_format':'opaque token'}
    if action=='checkout_view':
     require(role=='member','denied');fields(p,'checkout_id synthetic');x=c.execute('SELECT x.id,x.currency,x.invoice_minor,x.reservation,r.lots,r.state,r.deadline,r.voucher FROM checkout x JOIN reservations r ON r.id=x.reservation WHERE x.id=? AND x.member=?',(p['checkout_id'],uid)).fetchone();require(x,'checkout denied');v=self.sweep(c,self.load(c,x['voucher']));r=c.execute('SELECT state FROM reservations WHERE id=?',(x['reservation'],)).fetchone();return dict(x)|{'state':r['state'],'discount_minor':x['lots']*v['lot_minor'],'looi_units':x['lots']*v['lot_units'],'synthetic':True}
    if action=='member_confirm':
     require(role=='member','denied');fields(p,'key id checkout_id qr_token synthetic');x=c.execute('SELECT * FROM checkout WHERE id=? AND reservation=? AND member=?',(p['checkout_id'],p['id'],uid)).fetchone();require(x and not x['confirmed'] and isinstance(p['qr_token'],str) and hmac.compare_digest(x['qr_hash'],hashed(p['qr_token'])),'QR denied');r=self.member_confirm(uid,{k:p[k] for k in ('key','id','synthetic')});c.execute('UPDATE checkout SET confirmed=1 WHERE id=?',(x['id'],));self.audit(c,uid,'checkout_confirmed',{'checkout_id':x['id'],'reservation':p['id']});return r
    if action=='confirm':
     require(role=='cashier','denied');fields(p,'key id checkout_id synthetic');x=c.execute('SELECT * FROM checkout WHERE id=? AND reservation=? AND org=? AND confirmed=1',(p['checkout_id'],p['id'],org)).fetchone();require(x,'checkout not confirmed');return self.confirm(self.alias(u,'maker'),{k:p[k] for k in ('key','id','synthetic')})
    if action=='cancel':
     require(role in ('cashier','member'),'denied');return self.cancel(self.alias(u,'member' if role=='member' else 'maker'),p)
    if action=='refund_fixture':
     require(role=='checker','denied');fields(p,'id voucher amount currency issued_at synthetic');self.refund_fields(c,p,org);return {'payload':p,'signature':self.key(c).sign(canonical(p)).hex()}
    if action=='refund':
     require(role=='maker','denied');fields(p,'key envelope synthetic');env=p['envelope'];require(type(env) is dict and set(env)=={'payload','signature'},'envelope');b=env['payload'];fields(b,'id voucher amount currency issued_at synthetic');self.refund_fields(c,b,org)
     try:self.key(c).public_key().verify(bytes.fromhex(env['signature']),canonical(b))
     except Exception:raise ValueError('refund signature denied') from None
     c.execute('INSERT INTO refund_proofs VALUES(?,?,?,?,?)',(b['id'],org,b['voucher'],b['amount'],canonical(env).decode()));result=self.refund(self.alias(u,'maker'),{'key':'proof:'+b['id'],'voucher':b['voucher'],'refund_minor':b['amount'],'synthetic':True});self.audit(c,uid,'refund_proof_accepted',{'id':b['id'],'voucher':b['voucher'],'proof_hash':hashed(canonical(env).decode())});return result
    raise ValueError('action denied')
   finally:self.principal.reset(ctx)
 def refund_fields(self,c,p,org):
  ident(p['id']);require(len(p['id'])<=70,'refund id too long');v=self.load(c,p['voucher']);require(v['tenant']==org and v['currency']==p['currency'],'refund denied');integer(p['amount'],1);t=datetime.fromisoformat(p['issued_at']);require(t.tzinfo is not None and 0<=(self.now()-t).total_seconds()<=300,'stale refund')
 def scoped_audit(self,c,org):
  # Only disclose entries attributable to registered organization principals. Full chain CLI is operator-only.
  rows=[dict(r) for r in c.execute('SELECT s.* FROM signed_audit s JOIN audit a ON a.seq=s.seq JOIN identities i ON i.id=a.actor WHERE i.org=? ORDER BY s.seq',(org,))]
  return {'public_key':self.public_key(),'rows':rows,'complete_chain':False,'synthetic':True}
 def export_audit(self):
  with self.tx() as c:
   rows=[dict(r) for r in c.execute('SELECT * FROM signed_audit ORDER BY seq')];head={'count':len(rows),'last_hash':json.loads(rows[-1]['payload'])['hash'] if rows else 'GENESIS','synthetic':True};return {'public_key':self.public_key(),'rows':rows,'complete_chain':True,'synthetic':True,'head':head,'head_signature':self.key(c).sign(canonical(head)).hex()}
