"""Build 02.3 local synthetic security layer; no external payment or health data."""
import json, secrets, hmac, hashlib, base64, io
from datetime import datetime, timedelta
import qrcode
from trust import Trust, hashed, pw_hash
from dual import canonical, fields, require, integer, ident, digest, ACTORS

class SecureCheckout(Trust):
 def __init__(self,path,clock=None):
  super().__init__(path,clock)
  with self.tx() as c:
   c.executescript('''CREATE TABLE IF NOT EXISTS login_limits(bucket TEXT PRIMARY KEY, attempts INTEGER, until_at TEXT);
   CREATE TABLE IF NOT EXISTS pos_receipts(id TEXT PRIMARY KEY, org TEXT, envelope TEXT, checkout_id TEXT UNIQUE, cashier TEXT);
   CREATE TABLE IF NOT EXISTS quote_previews(checkout_id TEXT PRIMARY KEY, session_hash TEXT, quote_hash TEXT);
   CREATE TABLE IF NOT EXISTS employee_requests(uid TEXT, key TEXT, fingerprint TEXT, result TEXT, PRIMARY KEY(uid,key));''')
   require(not c.execute('SELECT 1 FROM checkout x LEFT JOIN pos_receipts p ON p.checkout_id=x.id WHERE p.id IS NULL LIMIT 1').fetchone(),'fresh 023 database required')
 def run(self,actor,key,kind,p,fn):
  ident(key); require(actor in ACTORS and p.get('synthetic') is True,'denied'); uid=self.principal.get()
  if uid is None:return super().run(actor,key,kind,p,fn)
  fingerprint=digest([kind,p])
  with self.tx() as c:
   old=c.execute('SELECT * FROM employee_requests WHERE uid=? AND key=?',(uid,key)).fetchone()
   if old:require(old['fingerprint']==fingerprint,'idempotency conflict');return json.loads(old['result'])
   result=fn(c);self.audit(c,actor,kind,p);c.execute('INSERT INTO employee_requests VALUES(?,?,?,?)',(uid,key,fingerprint,json.dumps(result)));return result
 def login(self,uid,pw):
  require(isinstance(uid,str) and len(uid)<=80 and isinstance(pw,str) and len(pw)<=128,'denied')
  # Persist attempts even for failed authentication. Global bucket limits account cycling.
  with self.tx() as c:
   now=self.now();c.execute('DELETE FROM login_limits WHERE until_at<=?',(now.isoformat(),));c.execute('DELETE FROM sessions WHERE expires<=?',(now.isoformat(),)); buckets=['global','user:'+hashed(uid)]; limits=[100,5]; blocked=False
   for b,limit in zip(buckets,limits):
    row=c.execute('SELECT * FROM login_limits WHERE bucket=?',(b,)).fetchone();n=row['attempts'] if row and row['until_at']>now.isoformat() else 0
    if n>=limit:blocked=True
   if not blocked:
    for b in buckets:
     row=c.execute('SELECT * FROM login_limits WHERE bucket=?',(b,)).fetchone();active=row and row['until_at']>now.isoformat();n=row['attempts']+1 if active else 1;end=row['until_at'] if active else (now+timedelta(minutes=5)).isoformat();c.execute('INSERT OR REPLACE INTO login_limits VALUES(?,?,?)',(b,n,end))
    u=c.execute('SELECT * FROM identities WHERE id=? AND enabled=1',(uid,)).fetchone();candidate=pw_hash(pw,u['salt'] if u else '00'*16)
    if u and hmac.compare_digest(candidate,u['password']):
     token=secrets.token_urlsafe(32);c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashed(token),uid,(now+timedelta(hours=1)).isoformat()));c.execute('DELETE FROM login_limits WHERE bucket=?',(buckets[1],));return token
  raise ValueError('login denied')
 def receipt_fields(self,c,p,org):
  fields(p,'receipt_id tenant member currency invoice_minor voucher issued_at synthetic');ident(p['receipt_id']);v=self.load(c,p['voucher']);require(v['tenant']==org==p['tenant'] and v['member']==p['member'] and v['currency']==p['currency'],'receipt binding');integer(p['invoice_minor'],1);t=datetime.fromisoformat(p['issued_at']);require(t.tzinfo is not None and 0<=(self.now()-t).total_seconds()<=300,'stale receipt')
 def qr(self,token):
  img=io.BytesIO();qrcode.make(token).save(img,format='PNG');return {'qr_token':token,'qr_png_base64':base64.b64encode(img.getvalue()).decode()}
 def call(self,token,action,p):
  require(type(p) is dict,'object required')
  with self.tx() as c:
   u=self.auth(c,token);uid=u['id'];org=u['org'];role=u['role'];ctx=self.principal.set(uid)
   try:
    if action=='revoke_sessions':
     fields(p,'synthetic');c.execute('DELETE FROM sessions WHERE identity=?',(uid,));self.audit(c,uid,action,{});return {'status':'REVOKED'}
    if action=='disable_employee':
     fields(p,'identity synthetic');require(role=='owner' and p['identity']!=uid,'denied');target=c.execute('SELECT * FROM identities WHERE id=? AND org=? AND role NOT IN (\'owner\',\'member\')',(p['identity'],org)).fetchone();require(target,'denied');c.execute('UPDATE identities SET enabled=0 WHERE id=?',(target['id'],));c.execute('DELETE FROM sessions WHERE identity=?',(target['id'],));self.audit(c,uid,action,p);return {'status':'DISABLED'}
    if action=='pos_fixture':
     require(role=='checker','denied');self.receipt_fields(c,p,org);return {'payload':p,'signature':self.key(c).sign(canonical(p)).hex()}
    if action=='reserve':
     require(role=='cashier','denied');fields(p,'key id checkout_id units envelope synthetic');ident(p['key']);env=p['envelope'];require(type(env) is dict and set(env)=={'payload','signature'},'envelope');b=env['payload'];fields(b,'receipt_id tenant member currency invoice_minor voucher issued_at synthetic')
     old=c.execute('SELECT fingerprint,result FROM employee_requests WHERE uid=? AND key=?',(uid,p['key'])).fetchone()
     if old:
      binding=c.execute('SELECT p.envelope,p.cashier,x.reservation FROM pos_receipts p JOIN checkout x ON x.id=p.checkout_id WHERE x.id=?',(p['checkout_id'],)).fetchone();expected={'key':p['key'],'id':p['id'],'voucher':b['voucher'],'units':p['units'],'synthetic':True};require(binding and binding['cashier']==uid and binding['reservation']==p['id'] and binding['envelope']==canonical(env).decode() and old['fingerprint']==digest(['reserve',expected]),'idempotency conflict');return {'checkout_id':p['checkout_id'],'id':p['id'],'recovery_required':True,'synthetic':True}
     self.receipt_fields(c,b,org)
     try:self.key(c).public_key().verify(bytes.fromhex(env['signature']),canonical(b))
     except Exception:raise ValueError('receipt signature denied') from None
     r=super().call(token,'reserve',{'key':p['key'],'id':p['id'],'checkout_id':p['checkout_id'],'voucher':b['voucher'],'invoice_minor':b['invoice_minor'],'currency':b['currency'],'units':p['units'],'synthetic':True});c.execute('INSERT INTO pos_receipts VALUES(?,?,?,?,?)',(b['receipt_id'],org,canonical(env).decode(),p['checkout_id'],uid));self.audit(c,uid,'pos_receipt_bound',{'checkout_id':p['checkout_id'],'receipt_hash':hashed(canonical(env).decode())});return r
    if action=='qr_recover':
     fields(p,'checkout_id synthetic');require(role=='cashier','denied');x=c.execute('SELECT x.*,p.cashier,r.state,r.deadline,r.voucher FROM checkout x JOIN pos_receipts p ON p.checkout_id=x.id JOIN reservations r ON r.id=x.reservation WHERE x.id=? AND x.org=?',(p['checkout_id'],org)).fetchone();require(x and x['cashier']==uid,'denied');self.sweep(c,self.load(c,x['voucher']));r=c.execute('SELECT state FROM reservations WHERE id=?',(x['reservation'],)).fetchone();require(r['state']=='RESERVED' and not x['confirmed'],'recovery denied');qr=secrets.token_urlsafe(32);c.execute('UPDATE checkout SET qr_hash=? WHERE id=?',(hashed(qr),x['id']));c.execute('DELETE FROM quote_previews WHERE checkout_id=?',(x['id'],));self.audit(c,uid,action,{'checkout_id':x['id']});return self.qr(qr)|{'checkout_id':x['id'],'synthetic':True}
    if action=='checkout_view':
     q=super().call(token,action,p);require(q['state']=='RESERVED','quote unavailable');x=c.execute('SELECT envelope FROM pos_receipts WHERE checkout_id=?',(p['checkout_id'],)).fetchone();require(x,'receipt required');quote={k:q[k] for k in ('id','currency','invoice_minor','reservation','deadline','discount_minor','looi_units')};quote['payable_minor']=q['invoice_minor']-q['discount_minor'];quote['receipt_hash']=hashed(x['envelope']);quote['qr_generation_commitment']=c.execute('SELECT qr_hash FROM checkout WHERE id=?',(p['checkout_id'],)).fetchone()[0];quote['synthetic']=True;qh=hashed(canonical(quote).decode());c.execute('INSERT OR REPLACE INTO quote_previews VALUES(?,?,?)',(p['checkout_id'],hashed(token),qh));return quote|{'quote_hash':qh}
    if action=='member_confirm':
     fields(p,'key id checkout_id qr_token quote_hash accepted synthetic');require(role=='member' and p['accepted'] is True,'explicit consent required');q=c.execute('SELECT * FROM quote_previews WHERE checkout_id=?',(p['checkout_id'],)).fetchone();require(q and q['session_hash']==hashed(token) and q['quote_hash']==p['quote_hash'],'preview required');r=super().call(token,action,{k:p[k] for k in ('key','id','checkout_id','qr_token','synthetic')});c.execute('DELETE FROM quote_previews WHERE checkout_id=?',(p['checkout_id'],));self.audit(c,uid,'explicit_checkout_consent',{'checkout_id':p['checkout_id'],'quote_hash':p['quote_hash']});return r
    if action=='confirm':
     fields(p,'key id checkout_id synthetic');x=c.execute('SELECT cashier FROM pos_receipts WHERE checkout_id=?',(p['checkout_id'],)).fetchone();require(x and x['cashier']==uid,'cashier binding');return super().call(token,action,p)
    if action=='cancel' and role=='cashier':
     fields(p,'key id synthetic');x=c.execute('SELECT p.cashier FROM pos_receipts p JOIN checkout x ON x.id=p.checkout_id WHERE x.reservation=?',(p['id'],)).fetchone();require(x and x['cashier']==uid,'cashier binding')
    return super().call(token,action,p)
   finally:self.principal.reset(ctx)
 def expire_batch(self,limit=100,after=''):
  integer(limit,1,1000)
  with self.tx() as c:
   ids=[r[0] for r in c.execute('SELECT id FROM commercial WHERE id>? ORDER BY id LIMIT ?',(after,limit))]
   for v in ids:self.state(c,self.sweep(c,self.load(c,v)))
   return {'scanned':len(ids),'next_cursor':ids[-1] if ids else '', 'synthetic':True}
