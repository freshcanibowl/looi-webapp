"""Synthetic risk layer. No payment execution or financial truth claims."""
import re, json, math
from datetime import datetime,timedelta,timezone
from alliance import Alliance
from dual import fields,require,integer,ident,canonical,ZONES

class RiskAlliance(Alliance):
 def __init__(self,path,clock=None):
  super().__init__(path,clock)
  with self.tx() as c:
   c.executescript('''CREATE TABLE IF NOT EXISTS terms31(id TEXT PRIMARY KEY,family TEXT,version INTEGER,start TEXT,end TEXT,due_days INTEGER,UNIQUE(family,version));
   CREATE TABLE IF NOT EXISTS cover31(id TEXT PRIMARY KEY,org TEXT,currency TEXT,amount INTEGER,expires TEXT,owner TEXT,checker TEXT,reference TEXT);
   CREATE TABLE IF NOT EXISTS due31(id TEXT PRIMARY KEY,created TEXT,due TEXT);
   CREATE TABLE IF NOT EXISTS default31(org TEXT,currency TEXT,PRIMARY KEY(org,currency));
   CREATE TABLE IF NOT EXISTS react31(id TEXT PRIMARY KEY,org TEXT,owner TEXT,checker TEXT);
   CREATE TABLE IF NOT EXISTS return31(id TEXT PRIMARY KEY,obligation TEXT UNIQUE,proof TEXT,status TEXT);
   CREATE TABLE IF NOT EXISTS protect31(id TEXT PRIMARY KEY,issuer TEXT,acceptor TEXT,voucher TEXT,currency TEXT,minor INTEGER,reason TEXT,status TEXT);''')
   require(not c.execute('SELECT 1 FROM agreements a LEFT JOIN terms31 t ON a.id=t.id WHERE t.id IS NULL').fetchone(),'fresh 031 DB required')
 def provision_org(self,org,name):
  require(isinstance(org,str) and re.fullmatch('[A-Z][A-Z0-9]{0,19}',org) and isinstance(name,str) and 0<len(name)<=100,'invalid org')
  with self.tx() as c:c.execute('INSERT INTO orgs VALUES(?,?)',(org,name))
 def role(self,actor,role):
  uid=self.principal.get()
  if uid:
   with self.tx() as c:
    u=c.execute('SELECT * FROM identities WHERE id=? AND enabled=1',(uid,)).fetchone();require(u and (u['role']==role or (u['role']=='cashier' and role=='maker')) and self.alias(u,role)==actor,'role denied');return u['org']
  return super().role(actor,role)
 def time(self,s):
  t=datetime.fromisoformat(s);require(t.tzinfo is not None,'timezone required');return t.astimezone(timezone.utc).isoformat()
 def term(self,c,id):
  t=c.execute('SELECT * FROM terms31 WHERE id=?',(id,)).fetchone();require(t,'terms missing');return t
 def current(self,c,id):
  t=self.term(c,id);now=self.now().isoformat();return t['start']<=now<t['end'] and not c.execute("SELECT 1 FROM terms31 t JOIN agreements a ON a.id=t.id WHERE t.family=? AND t.version>? AND t.start<=? AND a.status='ACTIVE'",(t['family'],t['version'],now)).fetchone()
 def exposure(self,c,org,code):
  local=network=0
  for row in c.execute('SELECT id FROM commercial WHERE tenant=? AND currency=?',(org,code)).fetchall():
   v=self.sweep(c,self.load(c,row[0]));s=self.state(c,v)['states'];local+=sum(s[k]['minor'] for k in ('locked','available','reserved'))
  for row in c.execute('SELECT v.id FROM avouchers v JOIN alliance_orders o ON o.id=v.order_id WHERE o.issuer=? AND o.currency=?',(org,code)).fetchall():
   v,s=self.sweep_a(c,self.order(c,row[0]));n=sum(s[k] for k in ('locked','available','reserved'))*v['lm']
   if v['kind']=='LOCAL':local+=n
   else:network+=n
  payable=c.execute('SELECT COALESCE(SUM(minor),0) FROM obligations WHERE issuer=? AND currency=?',(org,code)).fetchone()[0];receivable=c.execute('SELECT COALESCE(SUM(minor),0) FROM obligations WHERE acceptor=? AND currency=?',(org,code)).fetchone()[0]
  return dict(local_unredeemed_minor=local,alliance_unredeemed_minor=network,gross_payable_minor=payable,gross_receivable_minor=receivable,outstanding_minor=local+network+payable)
 def aging(self,c,org,code):
  out=[];now=self.now()
  for row in c.execute('SELECT o.*,d.created,d.due FROM obligations o JOIN due31 d ON d.id=o.id WHERE (o.issuer=? OR o.acceptor=?) AND o.currency=? ORDER BY o.id',(org,org,code)):
   r=dict(row);days=max(0,math.ceil((now-datetime.fromisoformat(r['due'])).total_seconds()/86400));r['direction']='PAYABLE' if r['issuer']==org else 'RECEIVABLE';r['days_overdue']=days;r['bucket']='CURRENT' if now<=datetime.fromisoformat(r['due']) else '1-30' if days<=30 else '31-60' if days<=60 else '61-90' if days<=90 else '90+';out.append(r)
  return out
 def risk(self,c,org,code):
  x=self.exposure(c,org,code);r=c.execute('SELECT * FROM cover31 WHERE org=? AND currency=? AND checker IS NOT NULL ORDER BY rowid DESC LIMIT 1',(org,code)).fetchone();cov=r['amount'] if r and r['expires']>self.now().isoformat() else 0;overdue=sum(r['minor'] for r in self.aging(c,org,code) if r['direction']=='PAYABLE' and r['bucket']!='CURRENT');default=bool(c.execute('SELECT 1 FROM default31 WHERE org=? AND currency=?',(org,code)).fetchone());return x|dict(coverage_minor=cov,overdue_minor=overdue,default_recorded=default,issuance_allowed=self.active_org(c,org) and cov>0 and cov>=x['outstanding_minor'] and not overdue and not default,synthetic=True,funds_verified=False)
 def protect(self,c,org,reason):
  for row in c.execute("SELECT v.id,v.kind,o.issuer,a.acceptor FROM avouchers v JOIN alliance_orders o ON o.id=v.order_id JOIN agreements a ON a.id=o.agreement WHERE o.issuer=? OR (a.acceptor=? AND v.kind='ALLIANCE')",(org,org)).fetchall():
   v,s=self.sweep_a(c,self.order(c,row['id']));n=sum(s[k] for k in ('locked','available','reserved'))*v['lm']
   if n:c.execute('INSERT OR IGNORE INTO protect31 VALUES(?,?,?,?,?,?,?,?)',(org+':'+v['id']+':'+reason,row['issuer'],row['acceptor'] if row['kind']=='ALLIANCE' else row['issuer'],v['id'],v['currency'],n,reason,'REVIEW_REQUIRED'))
  for row in c.execute('SELECT id FROM commercial WHERE tenant=?',(org,)).fetchall():
   v=self.load(c,row[0]);c.execute("UPDATE reservations SET state='CANCELLED' WHERE voucher=? AND state IN ('RESERVED','MEMBER_CONFIRMED')",(v['id'],));s=self.state(c,self.sweep(c,v))['states'];n=sum(s[k]['minor'] for k in ('locked','available','reserved'))
   if n:c.execute('INSERT OR IGNORE INTO protect31 VALUES(?,?,?,?,?,?,?,?)',(org+':'+v['id']+':'+reason,org,org,v['id'],v['currency'],n,reason,'REVIEW_REQUIRED'))
 def call(self,token,action,p):
  with self.tx() as c:
   u=self.auth(c,token);org,role,uid=u['org'],u['role'],u['id'];ctx=self.principal.set(uid)
   try:
    if action=='alliance_agreement':raise ValueError('use contract_propose')
    if action=='contract_propose':
     fields(p,'id family version acceptor currency cap start_at end_at due_days synthetic');ident(p['family']);v=integer(p['version'],1,100000);start=self.time(p['start_at']);end=self.time(p['end_at']);due=integer(p['due_days'],1,90);require(start<end and end>self.now().isoformat(),'term');prior=c.execute('SELECT t.*,a.issuer,a.acceptor,a.currency FROM terms31 t JOIN agreements a ON a.id=t.id WHERE t.family=? ORDER BY t.version DESC LIMIT 1',(p['family'],)).fetchone();require((not prior and v==1) or (prior and v==prior['version']+1 and prior['issuer']==org and prior['acceptor']==p['acceptor'] and prior['currency']==p['currency'] and start>=prior['start']),'version or party mismatch');r=super().call(token,'alliance_agreement',{k:p[k] for k in ('id','acceptor','currency','cap','synthetic')});c.execute('INSERT INTO terms31 VALUES(?,?,?,?,?,?)',(p['id'],p['family'],v,start,end,due))
    elif action=='alliance_approve':
     require(self.term(c,p['id'])['end']>self.now().isoformat(),'expired');return super().call(token,action,p)
    elif action=='coverage_propose':
     fields(p,'id currency amount expires reference synthetic');require(role=='owner' and p['currency'] in ZONES,'denied');ident(p['id']);ident(p['reference']);exp=self.time(p['expires']);require(exp>self.now().isoformat(),'expired');c.execute('INSERT INTO cover31 VALUES(?,?,?,?,?,?,NULL,?)',(p['id'],org,p['currency'],integer(p['amount'],1),exp,uid,p['reference']));r={'status':'PENDING'}
    elif action=='coverage_approve':
     fields(p,'id synthetic');x=c.execute('SELECT * FROM cover31 WHERE id=? AND org=?',(p['id'],org)).fetchone();require(role=='checker' and x and not x['checker'] and x['owner']!=uid and x['expires']>self.now().isoformat(),'denied');require(not c.execute('SELECT 1 FROM cover31 WHERE org=? AND currency=? AND checker IS NOT NULL AND rowid>(SELECT rowid FROM cover31 WHERE id=?)',(org,x['currency'],x['id'])).fetchone(),'superseded');require(x['amount']>=self.exposure(c,org,x['currency'])['outstanding_minor'],'undercovered');c.execute('UPDATE cover31 SET checker=? WHERE id=?',(uid,x['id']));r={'status':'APPROVED','funds_verified':False}
    elif action in ('issue','alliance_issue'):
     fields(p,'key envelope synthetic');require(role=='maker','denied');o=p['envelope']['payload'];require(o['tenant']==org,'denied');pol=c.execute('SELECT * FROM policy WHERE id=? AND tenant=?',(o['policy'],org)).fetchone();require(pol,'policy');old=c.execute('SELECT 1 FROM '+('arequests' if action=='alliance_issue' else 'employee_requests')+' WHERE uid=? AND key=?',(uid,p['key'])).fetchone()
     if not old:
      risk=self.risk(c,org,o['currency']);face=integer(o['paid_minor'],1)*pol['rate']//10000;require(risk['issuance_allowed'] and risk['outstanding_minor']+face<=risk['coverage_minor'],'risk or coverage denied')
      if action=='alliance_issue':
       s=c.execute('SELECT * FROM splits WHERE policy=?',(pol['id'],)).fetchone();require(s and self.current(c,s['agreement']),'contract expired or superseded')
     if action=='issue':require(org in ('A','B'),'new merchants use alliance split')
     return super().call(token,action,p)
    elif action=='alliance_split':
     require(self.current(c,p['agreement']),'contract expired or superseded');return super().call(token,action,p)
    elif action=='alliance_confirm':
     r=super().call(token,action,p);o=c.execute('SELECT * FROM obligations WHERE id=?',(p['id'],)).fetchone()
     if o:c.execute('INSERT INTO due31 VALUES(?,?,?)',(o['id'],self.now().isoformat(),(self.now()+timedelta(days=self.term(c,o['agreement'])['due_days'])).isoformat()))
     return r
    elif action=='alliance_status':
     r=super().call(token,action,p);c.execute("UPDATE react31 SET checker='CANCELLED' WHERE org=? AND checker IS NULL",(org,));self.protect(c,org,p['status']);return r
    elif action=='risk_default':
     fields(p,'currency synthetic');require(role=='checker' and p['currency'] in ZONES and self.risk(c,org,p['currency'])['overdue_minor']>0 and c.execute("SELECT 1 FROM alliance_org WHERE id=? AND status IN ('ACTIVE','PAUSED')",(org,)).fetchone(),'no overdue or inactive');c.execute('INSERT INTO default31 VALUES(?,?)',(org,p['currency']));c.execute("UPDATE alliance_org SET status='PAUSED' WHERE id=? AND status='ACTIVE'",(org,));c.execute("UPDATE acheckout SET state='CANCELLED' WHERE state IN ('RESERVED','AUTHORIZED') AND (acceptor=? OR voucher IN (SELECT v.id FROM avouchers v JOIN alliance_orders o ON o.id=v.order_id WHERE o.issuer=?))",(org,org));c.execute("UPDATE react31 SET checker='CANCELLED' WHERE org=? AND checker IS NULL",(org,));self.protect(c,org,'OVERDUE');r={'status':'PAUSED','funds_verified':False}
    elif action=='reactivate_propose':
     fields(p,'id synthetic');ident(p['id']);require(role=='owner' and c.execute("SELECT 1 FROM alliance_org WHERE id=? AND status='PAUSED'",(org,)).fetchone(),'denied');c.execute('INSERT INTO react31 VALUES(?,?,?,NULL)',(p['id'],org,uid));r={'status':'PENDING'}
    elif action=='reactivate_approve':
     fields(p,'id synthetic');x=c.execute('SELECT * FROM react31 WHERE id=? AND org=?',(p['id'],org)).fetchone();require(role=='checker' and x and not x['checker'] and c.execute("SELECT 1 FROM alliance_org WHERE id=? AND status='PAUSED'",(org,)).fetchone(),'denied');require(not c.execute('SELECT 1 FROM default31 WHERE org=?',(org,)).fetchone(),'default unresolved');codes=[r[0] for r in c.execute('SELECT currency FROM caps WHERE tenant=? UNION SELECT currency FROM obligations WHERE issuer=?',(org,org))];require(all(not self.risk(c,org,k)['overdue_minor'] and self.risk(c,org,k)['coverage_minor']>=self.risk(c,org,k)['outstanding_minor'] for k in codes),'risk unresolved');c.execute('UPDATE react31 SET checker=? WHERE id=?',(uid,x['id']));c.execute("UPDATE alliance_org SET status='ACTIVE' WHERE id=?",(org,));r={'status':'ACTIVE'}
    elif action=='return_fixture':
     fields(p,'id obligation issued_at synthetic');ident(p['id']);self.fresh(p);o=c.execute('SELECT * FROM obligations WHERE id=? AND acceptor=?',(p['obligation'],org)).fetchone();require(role=='checker' and o,'denied');return self.sign(c,p|{k:o[k] for k in ('issuer','acceptor','currency','minor','units')})
    elif action=='return_propose':
     fields(p,'envelope synthetic');b=self.verify(c,p['envelope']);fields(b,'id obligation issued_at synthetic issuer acceptor currency minor units');self.fresh(b);o=c.execute('SELECT * FROM obligations WHERE id=?',(b['obligation'],)).fetchone();require(role=='owner' and o and org==o['acceptor'] and all(b[k]==o[k] for k in ('issuer','acceptor','currency','minor','units')),'denied');c.execute('INSERT INTO return31 VALUES(?,?,?,?)',(b['id'],o['id'],canonical(p['envelope']).decode(),'PENDING'));r={'status':'PENDING'}
    elif action=='return_ack':
     fields(p,'id synthetic');x=c.execute('SELECT r.*,o.issuer,o.acceptor,o.minor,o.currency FROM return31 r JOIN obligations o ON o.id=r.obligation WHERE r.id=?',(p['id'],)).fetchone();require(role=='checker' and x and x['issuer']==org and x['status']=='PENDING','denied');c.execute("UPDATE return31 SET status='ACKNOWLEDGED_NO_PAYMENT' WHERE id=?",(x['id'],));v=c.execute('SELECT voucher FROM acheckout WHERE id=?',(x['obligation'],)).fetchone();c.execute('INSERT INTO protect31 VALUES(?,?,?,?,?,?,?,?)',('return:'+x['id'],org,x['acceptor'],v['voucher'],x['currency'],x['minor'],'ACCEPTOR_RETURN','REVIEW_REQUIRED'));r={'status':'ACKNOWLEDGED_NO_PAYMENT','consumer_debt_minor':0,'funds_moved':False,'original_obligation_retained':True}
    elif action=='contract_list':
     fields(p,'synthetic');require(role in ('owner','checker','auditor'),'denied');return {'rows':[dict(x) for x in c.execute('SELECT a.*,t.family,t.version,t.start,t.end,t.due_days FROM agreements a JOIN terms31 t ON t.id=a.id WHERE a.issuer=? OR a.acceptor=? ORDER BY t.family,t.version',(org,org))],'synthetic':True}
    elif action in ('risk_report','risk_aging','risk_protection','risk_signed_report'):
     fields(p,'currency synthetic');require(role in ('owner','auditor') and p['currency'] in ZONES,'denied');code=p['currency']
     if action=='risk_report':return self.risk(c,org,code)
     if action=='risk_aging':return {'org':org,'currency':code,'rows':self.aging(c,org,code),'synthetic':True,'funds_verified':False}
     if action=='risk_protection':return {'rows':[dict(r) for r in c.execute('SELECT * FROM protect31 WHERE currency=? AND (issuer=? OR acceptor=?) ORDER BY id',(code,org,org))],'synthetic':True}
     require(role=='auditor','denied');rows=[dict(r) for r in c.execute('SELECT * FROM obligations WHERE currency=? AND (issuer=? OR acceptor=?) ORDER BY id',(code,org,org))];returns=[dict(r) for r in c.execute('SELECT r.id,r.obligation,r.status FROM return31 r JOIN obligations o ON o.id=r.obligation WHERE o.currency=? AND (o.issuer=? OR o.acceptor=?) ORDER BY r.id',(code,org,org))];head=c.execute('SELECT COALESCE(MAX(seq),0) FROM audit').fetchone()[0];return self.sign(c,{'org':org,'currency':code,'as_of':self.now().isoformat(),'audit_seq':head,'obligations':rows,'returns':returns,'synthetic':True,'funds_moved':False})
    elif action in ('reserve','confirm','pos_fixture','qr_recover') and role!='member':
     require(self.active_org(c,org),'merchant inactive');require(org in ('A','B'),'new merchants use alliance checkout');return super().call(token,action,p)
    elif action=='view' and role!='member' and org not in ('A','B'):return []
    elif action in ('reserve','confirm','cancel','pos_fixture','refund','refund_fixture') and role!='member' and org not in ('A','B'):raise ValueError('new merchants use alliance checkout')
    else:return super().call(token,action,p)
    self.audit(c,uid,action,p);return r|{'synthetic':True}
   finally:self.principal.reset(ctx)
