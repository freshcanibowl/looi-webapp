"""Build 03.0 synthetic bilateral entitlement obligations; never moves funds."""
import json, math, secrets, hmac
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from checkout23 import SecureCheckout
from dual import canonical,fields,require,integer,ident,ZONES
from trust import hashed

class Alliance(SecureCheckout):
 def __init__(self,path,clock=None):
  super().__init__(path,clock)
  with self.tx() as c:
   c.executescript('''CREATE TABLE IF NOT EXISTS alliance_org(id TEXT PRIMARY KEY,status TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS agreements(id TEXT PRIMARY KEY,issuer TEXT,acceptor TEXT,currency TEXT,cap INTEGER,issuer_owner TEXT,issuer_checker TEXT,acceptor_owner TEXT,acceptor_checker TEXT,status TEXT);
   CREATE TABLE IF NOT EXISTS splits(policy TEXT PRIMARY KEY,agreement TEXT,bps INTEGER,maker TEXT,checker TEXT);
   CREATE TABLE IF NOT EXISTS alliance_orders(id TEXT PRIMARY KEY,issuer TEXT,member TEXT,policy TEXT,agreement TEXT,currency TEXT,paid INTEGER,face INTEGER,lm INTEGER,lu INTEGER,created TEXT,expiry INTEGER,rate INTEGER,refunded INTEGER DEFAULT 0,envelope TEXT);
   CREATE TABLE IF NOT EXISTS avouchers(id TEXT PRIMARY KEY,order_id TEXT,kind TEXT,issued INTEGER,used INTEGER DEFAULT 0,reversed INTEGER DEFAULT 0,expired INTEGER DEFAULT 0);
   CREATE TABLE IF NOT EXISTS acheckout(id TEXT PRIMARY KEY,voucher TEXT,acceptor TEXT,cashier TEXT,member TEXT,lots INTEGER,invoice INTEGER,deadline TEXT,state TEXT,qr_hash TEXT,receipt TEXT,quote_hash TEXT,session_hash TEXT);
   CREATE TABLE IF NOT EXISTS obligations(id TEXT PRIMARY KEY,issuer TEXT,acceptor TEXT,currency TEXT,minor INTEGER,units INTEGER,agreement TEXT,status TEXT,proposer TEXT,approver TEXT);
   CREATE TABLE IF NOT EXISTS disputes(id TEXT PRIMARY KEY,order_id TEXT,issuer TEXT,acceptor TEXT,currency TEXT,minor INTEGER,units INTEGER,status TEXT);
   CREATE TABLE IF NOT EXISTS arefunds(id TEXT PRIMARY KEY,order_id TEXT,envelope TEXT);
   CREATE TABLE IF NOT EXISTS arequests(uid TEXT,key TEXT,fingerprint TEXT,result TEXT,PRIMARY KEY(uid,key));''')
 def active_org(self,c,org):
  return bool(c.execute("SELECT 1 FROM alliance_org WHERE id=? AND status='ACTIVE'",(org,)).fetchone())
 def total(self,c,org,currency,policy=None):
  suffix=' AND policy=?' if policy else '';args=(org,currency,policy) if policy else (org,currency)
  return sum(c.execute('SELECT COALESCE(SUM(face),0) FROM '+table+' WHERE '+col+'=? AND currency=?'+suffix,args).fetchone()[0] for table,col in [('commercial','tenant'),('alliance_orders','issuer')])
 def order(self,c,vid):
  v=c.execute('SELECT v.*,o.issuer,o.member,o.policy,o.agreement,o.currency,o.lm,o.lu,o.created,o.expiry,o.rate FROM avouchers v JOIN alliance_orders o ON o.id=v.order_id WHERE v.id=?',(vid,)).fetchone();require(v,'voucher denied');return v
 def sweep_a(self,c,v):
  now=self.now();days=(now.astimezone(ZoneInfo(ZONES[v['currency']])).date()-datetime.fromisoformat(v['created']).astimezone(ZoneInfo(ZONES[v['currency']])).date()).days
  count=c.execute("UPDATE acheckout SET state='EXPIRED' WHERE voucher=? AND state IN ('RESERVED','AUTHORIZED') AND deadline<=?",(v['id'],now.isoformat())).rowcount
  if count:self.audit(c,"system","alliance_reservation_expiry",{"voucher":v["id"],"count":count,"synthetic":True})
  if days>=v['expiry']:
   count=c.execute("UPDATE acheckout SET state='EXPIRED' WHERE voucher=? AND state IN ('RESERVED','AUTHORIZED')",(v['id'],)).rowcount;remaining=v["issued"]-v["used"]-v["reversed"];c.execute('UPDATE avouchers SET expired=? WHERE id=?',(remaining,v['id']))
   if count or remaining!=v["expired"]:self.audit(c,"system","alliance_voucher_expiry",{"voucher":v["id"],"expired_lots":remaining,"synthetic":True})
  v=self.order(c,v['id']);reserved=c.execute("SELECT COALESCE(SUM(lots),0) FROM acheckout WHERE voucher=? AND state IN ('RESERVED','AUTHORIZED')",(v['id'],)).fetchone()[0];q,r=divmod(v['issued'],7);d=max(0,min(7,days));released=q*d+min(d,r);remaining=v['issued']-v['used']-v['reversed']-v['expired'];available=max(0,min(remaining,released-v['used'])-reserved)
  parts={'locked':remaining-reserved-available,'available':available,'reserved':reserved,'used':v['used'],'reversed':v['reversed'],'expired':v['expired']};require(min(parts.values())>=0 and sum(parts.values())==v['issued'],'conservation');return v,parts
 def agreement(self,c,id):
  a=c.execute('SELECT * FROM agreements WHERE id=?',(id,)).fetchone();require(a,'agreement denied');return a
 def usable(self,c,a):return a['status']=='ACTIVE' and self.active_org(c,a['issuer']) and self.active_org(c,a['acceptor'])
 def sign(self,c,p):return {'payload':p,'signature':self.key(c).sign(canonical(p)).hex()}
 def verify(self,c,env):
  require(type(env) is dict and set(env)=={'payload','signature'},'envelope denied')
  try:self.key(c).public_key().verify(bytes.fromhex(env['signature']),canonical(env['payload']))
  except Exception:raise ValueError('signature denied') from None
  return env['payload']
 def fresh(self,p):
  t=datetime.fromisoformat(p['issued_at']);require(t.tzinfo is not None and 0<=(self.now()-t).total_seconds()<=300,'stale evidence')
 def call(self,token,action,p):
  with self.tx() as c:
   u=self.auth(c,token);org,role,uid=u['org'],u['role'],u['id'];ctx=self.principal.set(uid)
   try:
    if not action.startswith('alliance_'):
     if action=='reserve':
      require(not c.execute('SELECT 1 FROM acheckout WHERE id=?',(p['envelope']['payload']['receipt_id'],)).fetchone(),'receipt already used in alliance')
     if action=='issue':
      o=p['envelope']['payload'];a=c.execute('SELECT * FROM policy WHERE id=? AND tenant=?',(o['policy'],org)).fetchone();require(a,'policy denied');require(not c.execute('SELECT 1 FROM splits WHERE policy=?',(a['id'],)).fetchone(),'use alliance_issue');require(not c.execute('SELECT 1 FROM alliance_orders WHERE id=?',(org+':'+o['order_id'],)).fetchone(),'duplicate order');face=o['paid_minor']*a['rate']//10000;cap=c.execute('SELECT amount FROM caps WHERE tenant=? AND currency=?',(org,o['currency'])).fetchone();old=c.execute('SELECT 1 FROM employee_requests WHERE uid=? AND key=?',(uid,p['key'])).fetchone();require(old or (cap and self.total(c,org,o['currency'])+face<=cap[0] and self.total(c,org,o['currency'],a['id'])+face<=a['budget']),'combined budget')
     if action=='budget_approve':
      b=c.execute('SELECT * FROM budget_versions WHERE id=? AND org=?',(p['id'],org)).fetchone();require(b and b['amount']>=self.total(c,org,b['currency']),'combined budget')
     return super().call(token,action,p)
    require(type(p) is dict and p.get('synthetic') is True,'synthetic only')
    if action=='alliance_register':
     fields(p,'synthetic');require(role=='owner','denied');c.execute("INSERT INTO alliance_org VALUES(?,'ACTIVE')",(org,));r={'status':'ACTIVE'}
    elif action=='alliance_agreement':
     fields(p,'id acceptor currency cap synthetic');require(role=='owner' and org!=p['acceptor'] and self.active_org(c,org) and self.active_org(c,p['acceptor']) and p['currency'] in ZONES,'denied');ident(p['id']);integer(p['cap'],1);c.execute("INSERT INTO agreements VALUES(?,?,?,?,?,?,NULL,NULL,NULL,'PENDING')",(p['id'],org,p['acceptor'],p['currency'],p['cap'],uid));r={'status':'PENDING'}
    elif action=='alliance_approve':
     fields(p,'id synthetic');a=self.agreement(c,p['id']);require(a['status']=='PENDING','denied');col={('issuer','checker'):'issuer_checker',('acceptor','owner'):'acceptor_owner',('acceptor','checker'):'acceptor_checker'}.get(('issuer' if org==a['issuer'] else 'acceptor' if org==a['acceptor'] else '',role));require(col and not a[col] and (col!='acceptor_checker' or a['acceptor_owner']),'denied');c.execute(f'UPDATE agreements SET {col}=? WHERE id=?',(uid,a['id']));a=self.agreement(c,a['id']);status='ACTIVE' if all(a[k] for k in ('issuer_checker','acceptor_owner','acceptor_checker')) else 'PENDING';c.execute('UPDATE agreements SET status=? WHERE id=?',(status,a['id']));r={'status':status}
    elif action=='alliance_split':
     fields(p,'policy agreement alliance_bps synthetic');a=self.agreement(c,p['agreement']);pol=c.execute('SELECT * FROM policy WHERE id=? AND tenant=?',(p['policy'],org)).fetchone();require(role=='maker' and a['issuer']==org and self.usable(c,a) and pol and pol['checker'] and pol['currency']==a['currency'],'denied');integer(p['alliance_bps'],0,10000);require(not c.execute('SELECT 1 FROM commercial WHERE policy=?',(pol['id'],)).fetchone(),'policy already used');c.execute('INSERT INTO splits VALUES(?,?,?,?,NULL)',(pol['id'],a['id'],p['alliance_bps'],uid));r={'status':'PENDING'}
    elif action=='alliance_split_approve':
     fields(p,'policy synthetic');s=c.execute('SELECT s.* FROM splits s JOIN policy p ON p.id=s.policy WHERE s.policy=? AND p.tenant=?',(p['policy'],org)).fetchone();require(role=='checker' and s and not s['checker'] and s['maker']!=uid,'denied');c.execute('UPDATE splits SET checker=? WHERE policy=?',(uid,p['policy']));r={'status':'APPROVED'}
    elif action=='alliance_issue':
     fields(p,'key envelope synthetic');require(role=='maker','denied');ident(p['key']);finger=hashed(canonical(p).decode());old=c.execute('SELECT * FROM arequests WHERE uid=? AND key=?',(uid,p['key'])).fetchone()
     if old:require(old['fingerprint']==finger,'idempotency conflict');return json.loads(old['result'])
     env=p['envelope'];o=env['payload'];require(env.get('evidence_level')=='E1_LOCAL_SYNTHETIC','evidence');self.verify(c,{k:env[k] for k in ('payload','signature')});self.order_fields(o);require(o['tenant']==org,'denied');pol=c.execute('SELECT * FROM policy WHERE id=? AND tenant=? AND checker IS NOT NULL',(o['policy'],org)).fetchone();s=c.execute('SELECT * FROM splits WHERE policy=? AND checker IS NOT NULL',(o['policy'],)).fetchone();require(pol and s and pol['currency']==o['currency'],'policy denied');a=self.agreement(c,s['agreement']);require(self.usable(c,a),'inactive agreement');face=o['paid_minor']*pol['rate']//10000;g=math.gcd(pol['num'],pol['den']);lm=pol['den']//g;lu=pol['num']//g;require(face>0 and face%lm==0 and o['gross_margin_minor']>o['other_cost_minor']+face,'margin or conversion');lots=face//lm;al=lots*s['bps']//10000;local=lots-al;cap=c.execute('SELECT amount FROM caps WHERE tenant=? AND currency=? AND checker IS NOT NULL',(org,o['currency'])).fetchone();require(cap and self.total(c,org,o['currency'])+face<=cap[0] and self.total(c,org,o['currency'],pol['id'])+face<=pol['budget'],'budget denied');used=c.execute("SELECT COALESCE(SUM(v.issued*o.lm),0) FROM avouchers v JOIN alliance_orders o ON o.id=v.order_id WHERE o.agreement=? AND v.kind='ALLIANCE'",(a['id'],)).fetchone()[0];require(used+al*lm<=a['cap'],'agreement cap');oid=org+':'+o['order_id'];require(not c.execute('SELECT 1 FROM commercial WHERE id=?',(oid,)).fetchone(),'duplicate order');c.execute('INSERT INTO alliance_orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,?)',(oid,org,o['member'],pol['id'],a['id'],o['currency'],o['paid_minor'],face,lm,lu,self.now().isoformat(),pol['expiry'],pol['rate'],canonical(env).decode()));
     for kind,n in [('LOCAL',local),('ALLIANCE',al)]:
      if n:c.execute('INSERT INTO avouchers(id,order_id,kind,issued) VALUES(?,?,?,?)',(oid+':'+kind,oid,kind,n))
     r={'order':oid,'local_minor':local*lm,'alliance_minor':al*lm,'looi_units':lots*lu,'synthetic':True};c.execute('INSERT INTO arequests VALUES(?,?,?,?)',(uid,p['key'],finger,json.dumps(r)))
    elif action=='alliance_receipt':
     fields(p,'id voucher invoice currency member issued_at synthetic');require(role=='checker','denied');ident(p['id']);integer(p['invoice'],1);self.fresh(p);v=self.order(c,p['voucher']);a=self.agreement(c,v['agreement']);require(p['currency']==v['currency'] and p['member']==v['member'] and org==(v['issuer'] if v['kind']=='LOCAL' else a['acceptor']),'denied');return self.sign(c,p|{'acceptor':org})
    elif action=='alliance_reserve':
     fields(p,'envelope units synthetic');require(role=='cashier','denied');b=self.verify(c,p['envelope']);fields(b,'id voucher invoice currency member issued_at acceptor synthetic');self.fresh(b);require(not c.execute('SELECT 1 FROM pos_receipts WHERE id=?',(b['id'],)).fetchone(),'receipt already used in local');v,s=self.sweep_a(c,self.order(c,b['voucher']));a=self.agreement(c,v['agreement']);require((self.active_org(c,v['issuer']) if v['kind']=='LOCAL' else self.usable(c,a)) and b['acceptor']==org==(v['issuer'] if v['kind']=='LOCAL' else a['acceptor']) and b['member']==v['member'] and b['currency']==v['currency'],'denied');n=integer(p['units'],1);require(n%v['lu']==0 and n//v['lu']<=s['available'] and n//v['lu']*v['lm']<=b['invoice'],'unavailable');qr=secrets.token_urlsafe(32);c.execute("INSERT INTO acheckout VALUES(?,?,?,?,?,?,?,?, 'RESERVED',?,?,NULL,NULL)",(b['id'],v['id'],org,uid,v['member'],n//v['lu'],b['invoice'],(self.now()+timedelta(minutes=10)).isoformat(),hashed(qr),canonical(p['envelope']).decode()));r={'id':b['id'],'state':'RESERVED'}|self.qr(qr);self.audit(c,uid,action,{'id':b['id'],'voucher':v['id'],'lots':n//v['lu']});return r
    elif action in ('alliance_quote','alliance_consent','alliance_confirm','alliance_cancel','alliance_recover'):
     keys={'alliance_quote':'id synthetic','alliance_consent':'id qr_token quote_hash accepted synthetic','alliance_confirm':'id synthetic','alliance_cancel':'id synthetic','alliance_recover':'id synthetic'};fields(p,keys[action]);x=c.execute('SELECT * FROM acheckout WHERE id=?',(p['id'],)).fetchone();require(x and ((role=='member' and uid==x['member']) or (role=='cashier' and uid==x['cashier'] and org==x['acceptor'])),'denied');v,s=self.sweep_a(c,self.order(c,x['voucher']));x=c.execute('SELECT * FROM acheckout WHERE id=?',(x['id'],)).fetchone();a=self.agreement(c,v['agreement']);require(x['state'] in ('RESERVED','AUTHORIZED'),'closed');
     if action=='alliance_cancel':c.execute("UPDATE acheckout SET state='CANCELLED' WHERE id=?",(x['id'],));r={'state':'CANCELLED'}
     else:
      require(self.active_org(c,v['issuer']) if v['kind']=='LOCAL' else self.usable(c,a),'agreement inactive')
      if action=='alliance_quote':
       require(role=='member' and x['state']=='RESERVED','denied');q={'id':x['id'],'issuer':v['issuer'],'acceptor':x['acceptor'],'currency':v['currency'],'invoice_minor':x['invoice'],'discount_minor':x['lots']*v['lm'],'payable_minor':x['invoice']-x['lots']*v['lm'],'looi_units':x['lots']*v['lu'],'receipt_hash':hashed(x['receipt']),'qr_commitment':x['qr_hash'],'deadline':x['deadline'],'synthetic':True};qh=hashed(canonical(q).decode());c.execute('UPDATE acheckout SET quote_hash=?,session_hash=? WHERE id=?',(qh,hashed(token),x['id']));return q|{'quote_hash':qh}
      if action=='alliance_recover':
       require(role=='cashier' and x['state']=='RESERVED','denied');qr=secrets.token_urlsafe(32);c.execute('UPDATE acheckout SET qr_hash=?,quote_hash=NULL,session_hash=NULL WHERE id=?',(hashed(qr),x['id']));self.audit(c,uid,action,{'id':x['id']});return self.qr(qr)|{'id':x['id']}
      if action=='alliance_consent':
       require(role=='member' and x['state']=='RESERVED' and p['accepted'] is True and x['session_hash']==hashed(token) and x['quote_hash']==p['quote_hash'] and hmac.compare_digest(x['qr_hash'],hashed(p['qr_token'])),'consent denied');c.execute("UPDATE acheckout SET state='AUTHORIZED' WHERE id=?",(x['id'],));self.audit(c,uid,action,{'id':x['id'],'quote_hash':p['quote_hash']});return {'state':'AUTHORIZED','synthetic':True}
      require(role=='cashier' and x['state']=='AUTHORIZED','consent required');c.execute("UPDATE acheckout SET state='USED' WHERE id=?",(x['id'],));c.execute('UPDATE avouchers SET used=used+? WHERE id=?',(x['lots'],v['id']));
      if v['kind']=='ALLIANCE':c.execute("INSERT INTO obligations VALUES(?,?,?,?,?,?,?,'OPEN',NULL,NULL)",(x['id'],v['issuer'],x['acceptor'],v['currency'],x['lots']*v['lm'],x['lots']*v['lu'],a['id']))
      self.sweep_a(c,self.order(c,v['id']));r={'state':'USED','minor':x['lots']*v['lm'],'units':x['lots']*v['lu'],'synthetic':True}
    elif action=='alliance_status':
     fields(p,'status synthetic');require(role=='owner' and p['status'] in ('PAUSED','EXITED'),'denied');require(self.active_org(c,org) or (p['status']=='EXITED' and c.execute("SELECT 1 FROM alliance_org WHERE id=? AND status='PAUSED'",(org,)).fetchone()),'denied');c.execute('UPDATE alliance_org SET status=? WHERE id=?',(p['status'],org));c.execute("UPDATE acheckout SET state='CANCELLED' WHERE state IN ('RESERVED','AUTHORIZED') AND (acceptor=? OR voucher IN (SELECT v.id FROM avouchers v JOIN alliance_orders o ON o.id=v.order_id JOIN agreements a ON a.id=o.agreement WHERE a.issuer=? OR (a.acceptor=? AND v.kind='ALLIANCE')))",(org,org,org));r={'status':p['status']}
    elif action in ('alliance_settlement_propose','alliance_settlement_ack'):
     fields(p,'id synthetic');o=c.execute('SELECT * FROM obligations WHERE id=?',(p['id'],)).fetchone();require(o,'denied');
     if action.endswith('propose'):require(role=='owner' and org==o['issuer'] and o['status']=='OPEN','denied');c.execute("UPDATE obligations SET status='PROPOSED',proposer=? WHERE id=?",(uid,o['id']));r={'status':'PROPOSED'}
     else:require(role=='checker' and org==o['acceptor'] and o['status']=='PROPOSED','denied');c.execute("UPDATE obligations SET status='SIMULATED_RECONCILED',approver=? WHERE id=?",(uid,o['id']));r={'status':'SIMULATED_RECONCILED','funds_moved':False}
    elif action=='alliance_refund_fixture':
     fields(p,'id order amount issued_at synthetic');o=c.execute('SELECT * FROM alliance_orders WHERE id=? AND issuer=?',(p['order'],org)).fetchone();require(role=='checker' and o,'denied');ident(p['id']);integer(p['amount'],1);self.fresh(p);return self.sign(c,p|{'issuer':org,'currency':o['currency']})
    elif action=='alliance_refund':
     fields(p,'envelope synthetic');b=self.verify(c,p['envelope']);fields(b,'id order amount issued_at issuer currency synthetic');self.fresh(b);o=c.execute('SELECT * FROM alliance_orders WHERE id=? AND issuer=?',(b['order'],org)).fetchone();require(role=='maker' and o and b['issuer']==org and b['currency']==o['currency'],'denied');amount=integer(b['amount'],1);cum=o['refunded']+amount;require(cum<=o['paid'],'overrefund');c.execute('INSERT INTO arefunds VALUES(?,?,?)',(b['id'],o['id'],canonical(p['envelope']).decode()));c.execute('UPDATE alliance_orders SET refunded=? WHERE id=?',(cum,o['id']));total=o['face']//o['lm'];target=(o['paid']-cum)*o['rate']//10000//o['lm'];vs=list(c.execute('SELECT * FROM avouchers WHERE order_id=? ORDER BY kind',(o['id'],)));remaining=target;exceptions=0
     for v in vs:
      allowed=min(v['issued'],target*v['issued']//total) if v!=vs[-1] else remaining;remaining-=allowed;rev=min(v['issued']-v['used'],v['issued']-allowed);require(rev>=v['reversed'],'refund invariant');c.execute("UPDATE acheckout SET state='CANCELLED' WHERE voucher=? AND state IN ('RESERVED','AUTHORIZED')",(v['id'],));c.execute('UPDATE avouchers SET reversed=?,expired=? WHERE id=?',(rev,min(v['expired'],v['issued']-v['used']-rev),v['id']));ex=max(0,v['used']-allowed);exceptions+=ex;self.sweep_a(c,self.order(c,v['id']))
      if ex:
       a=self.agreement(c,o['agreement']);c.execute('INSERT OR REPLACE INTO disputes VALUES(?,?,?,?,?,?,?,?)',(v['id'],o['id'],org,a['acceptor'] if v['kind']=='ALLIANCE' else org,o['currency'],ex*o['lm'],ex*o['lu'],'OPEN'))
     r={'refunded_minor':cum,'exception_minor':exceptions*o['lm'],'consumer_debt_minor':0}
    elif action in ('alliance_dispute_propose','alliance_dispute_ack'):
     fields(p,'id synthetic');d=c.execute('SELECT * FROM disputes WHERE id=?',(p['id'],)).fetchone();require(d,'denied')
     if action.endswith('propose'):require(role=='owner' and org==d['issuer'] and d['status']=='OPEN','denied');status='REVIEW_PROPOSED'
     else:require(role=='checker' and org==d['acceptor'] and d['status']=='REVIEW_PROPOSED','denied');status='ACKNOWLEDGED_NO_PAYMENT'
     c.execute('UPDATE disputes SET status=? WHERE id=?',(status,d['id']));r={'status':status,'funds_moved':False}
    elif action=='alliance_view':
     fields(p,'synthetic');rows=c.execute('SELECT v.id FROM avouchers v JOIN alliance_orders o ON o.id=v.order_id WHERE '+('o.member=?' if role=='member' else 'o.issuer=?'),(uid if role=='member' else org,));out=[]
     for row in rows:
      v,s=self.sweep_a(c,self.order(c,row[0]));out.append({'id':v['id'],'kind':v['kind'],'currency':v['currency'],'issued_minor':v['issued']*v['lm'],'issued_units':v['issued']*v['lu'],'states':{k:{'minor':n*v['lm'],'units':n*v['lu']} for k,n in s.items()}})
     return out
    elif action=='alliance_report':
     fields(p,'synthetic');require(role=='auditor','denied');rows=[dict(r) for r in c.execute('SELECT * FROM obligations WHERE issuer=? OR acceptor=? ORDER BY id',(org,org))];disputes=[dict(r) for r in c.execute('SELECT * FROM disputes WHERE issuer=? OR acceptor=? ORDER BY id',(org,org))];return self.sign(c,{'org':org,'obligations':rows,'disputes':disputes,'synthetic':True,'funds_moved':False,'as_of':self.now().isoformat()})
    else:raise ValueError('unknown action')
    self.audit(c,uid,action,p);return r|{'synthetic':True}
   finally:self.principal.reset(ctx)
