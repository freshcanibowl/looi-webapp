"""Synthetic PAIR/AI Missy social entitlements, separate from commerce. No real funds."""
import math, json
from datetime import timedelta
from zoneinfo import ZoneInfo
from risk31 import RiskAlliance
from dual import fields, require, ident, integer, canonical, ZONES
from trust import hashed

ACTIVITIES={'EDUCATION','CARE_PLAN_REVIEW','CAREGIVER_COORDINATION','COMMUNITY_PARTICIPATION'}
CATEGORIES={'TRANSPORT','NUTRITION','NON_CLINICAL_CARE','ESSENTIALS'}
class CareEngine(RiskAlliance):
 def __init__(self,path,clock=None):
  super().__init__(path,clock)
  with self.tx() as c:
   c.executescript('''CREATE TABLE IF NOT EXISTS social_org40(org TEXT PRIMARY KEY,kind TEXT NOT NULL CHECK(kind IN ('SPONSOR','PAIR','PROVIDER')));
   CREATE TABLE IF NOT EXISTS programs40(id TEXT PRIMARY KEY,sponsor TEXT,authority TEXT,domain TEXT,currency TEXT,budget INTEGER,ends TEXT,num INTEGER,den INTEGER,owner TEXT,checker TEXT);
   CREATE TABLE IF NOT EXISTS services40(id TEXT PRIMARY KEY,program TEXT,provider TEXT,category TEXT,minor INTEGER,points INTEGER,stock INTEGER,owner TEXT,checker TEXT,provider_checker TEXT);
   CREATE TABLE IF NOT EXISTS consent40(id TEXT PRIMARY KEY,member TEXT,program TEXT,ends TEXT,revoked INTEGER DEFAULT 0);
   CREATE TABLE IF NOT EXISTS eligibility40(id TEXT PRIMARY KEY,program TEXT,member TEXT,consent TEXT,ends TEXT,proof TEXT);
   CREATE TABLE IF NOT EXISTS grants40(id TEXT PRIMARY KEY,program TEXT,member TEXT,eligibility TEXT,minor INTEGER,units INTEGER,ends TEXT);
   CREATE TABLE IF NOT EXISTS reward_events40(id TEXT PRIMARY KEY,program TEXT,member TEXT,activity TEXT,month TEXT,points INTEGER,proof TEXT);
   CREATE TABLE IF NOT EXISTS reward_reversals40(id TEXT PRIMARY KEY,event TEXT UNIQUE,program TEXT,member TEXT,points INTEGER,proof TEXT);
   CREATE TABLE IF NOT EXISTS service_res40(id TEXT PRIMARY KEY,service TEXT,program TEXT,member TEXT,grant_id TEXT,eligibility TEXT,minor INTEGER,units INTEGER,points INTEGER,deadline TEXT,status TEXT,proof TEXT);
   CREATE TABLE IF NOT EXISTS care_obligations40(id TEXT PRIMARY KEY,program TEXT,sponsor TEXT,provider TEXT,currency TEXT,minor INTEGER,status TEXT);
   CREATE TABLE IF NOT EXISTS protection40(id TEXT PRIMARY KEY,program TEXT,member TEXT,reason TEXT,status TEXT);
   CREATE TABLE IF NOT EXISTS impact40(id TEXT PRIMARY KEY,program TEXT,category TEXT,minor INTEGER,currency TEXT,proof_hash TEXT,created TEXT);
   ''')
 def provision_social(self,org,name,kind):
  require(kind in ('SPONSOR','PAIR','PROVIDER'),'kind');ident(org)
  with self.tx() as c:
   require(not c.execute('SELECT 1 FROM orgs WHERE id=?',(org,)).fetchone(),'distinct organization required');self.provision_org(org,name);c.execute('INSERT INTO social_org40 VALUES(?,?)',(org,kind))
 def row(self,c,table,id):
  # table is a fixed internal constant, never request supplied
  x=c.execute('SELECT * FROM '+table+' WHERE id=?',(id,)).fetchone();require(x,'record denied');return x
 def org_kind(self,c,org,kind):return bool(c.execute('SELECT 1 FROM social_org40 WHERE org=? AND kind=?',(org,kind)).fetchone())
 def program(self,c,id,active=True):
  p=self.row(c,'programs40',id);require(p['checker'] and (not active or p['ends']>self.now().isoformat()),'inactive program');return p
 def member(self,c,id):require(c.execute("SELECT 1 FROM identities WHERE id=? AND role='member' AND enabled=1",(id,)).fetchone(),'member denied')
 def eligible(self,c,id,p,member):
  e=self.row(c,'eligibility40',id);co=self.row(c,'consent40',e['consent']);now=self.now().isoformat();require(e['member']==member and e['program']==p['id'] and e['ends']>now and co['member']==member and co['program']==p['id'] and co['ends']>now and not co['revoked'],'eligibility or consent denied');self.member(c,member);return e
 def sweep40(self,c):
  rows=c.execute("SELECT r.id,r.program,r.member,r.status FROM service_res40 r JOIN programs40 p ON p.id=r.program LEFT JOIN grants40 g ON g.id=r.grant_id JOIN eligibility40 e ON e.id=r.eligibility JOIN consent40 co ON co.id=e.consent WHERE r.status IN ('RESERVED','PROVED','AUTHORIZED') AND (r.deadline<=? OR p.ends<=? OR (g.id IS NOT NULL AND g.ends<=?) OR e.ends<=? OR co.ends<=? OR co.revoked=1)",(self.now().isoformat(),)*5).fetchall()
  for r in rows:
   state='EXPIRED' if r['status']=='RESERVED' else 'REVIEW_REQUIRED';c.execute("UPDATE service_res40 SET status=? WHERE id=?",(state,r['id']));
   if state=='REVIEW_REQUIRED':c.execute("INSERT OR IGNORE INTO protection40 VALUES(?,?,?,?,?)",('expiry:'+r['id'],r['program'],r['member'],'FULFILMENT_REVIEW_HOLD','REVIEW_REQUIRED'))
   self.audit(c,'system','social_expiry40',{'id':r['id'],'status':state,'synthetic':True})
  return len(rows)
 def exposure40(self,c,p):
  # Care grants count cumulatively; no double count when redeemed. Rewards spend/holds are separate.
  if p['domain']=='CARE':return c.execute('SELECT COALESCE(SUM(minor),0) FROM grants40 WHERE program=?',(p['id'],)).fetchone()[0]
  return c.execute("SELECT COALESCE(SUM(minor),0) FROM service_res40 WHERE program=? AND status IN ('RESERVED','PROVED','AUTHORIZED','REVIEW_REQUIRED','SETTLED')",(p['id'],)).fetchone()[0]
 def grant_state(self,c,g):
  r=c.execute("SELECT status,COALESCE(SUM(minor),0) m,COALESCE(SUM(units),0) u FROM service_res40 WHERE grant_id=? GROUP BY status",(g['id'],)).fetchall();used=sum(x['m'] for x in r if x['status']=='SETTLED');hold=sum(x['m'] for x in r if x['status'] in ('RESERVED','PROVED','AUTHORIZED','REVIEW_REQUIRED'));uu=sum(x['u'] for x in r if x['status']=='SETTLED');hu=sum(x['u'] for x in r if x['status'] in ('RESERVED','PROVED','AUTHORIZED','REVIEW_REQUIRED'));rem=g['minor']-used-hold;ru=g['units']-uu-hu;require(min(rem,ru)>=0,'grant conservation');expired=g['ends']<=self.now().isoformat();return dict(issued_minor=g['minor'],issued_units=g['units'],used_minor=used,used_units=uu,reserved_minor=hold,reserved_units=hu,available_minor=0 if expired else rem,available_units=0 if expired else ru,expired_minor=rem if expired else 0,expired_units=ru if expired else 0)
 def reward_state(self,c,pid,member):
  earned=c.execute('SELECT COALESCE(SUM(points),0) FROM reward_events40 WHERE program=? AND member=?',(pid,member)).fetchone()[0];used=c.execute("SELECT COALESCE(SUM(points),0) FROM service_res40 WHERE program=? AND member=? AND status='SETTLED'",(pid,member)).fetchone()[0];held=c.execute("SELECT COALESCE(SUM(points),0) FROM service_res40 WHERE program=? AND member=? AND status IN ('RESERVED','PROVED','AUTHORIZED','REVIEW_REQUIRED')",(pid,member)).fetchone()[0];rev=c.execute('SELECT COALESCE(SUM(points),0) FROM reward_reversals40 WHERE program=? AND member=?',(pid,member)).fetchone()[0];require(earned>=used+held+rev,'reward conservation');return dict(earned_points=earned,used_points=used,reserved_points=held,reversed_points=rev,available_points=earned-used-held-rev)
 def call(self,token,action,p):
  with self.tx() as c:
   u=self.auth(c,token);uid,org,role=u['id'],u['org'],u['role'];ctx=self.principal.set(uid)
   try:
    if not action.startswith('social_'):
     require(not c.execute('SELECT 1 FROM social_org40 WHERE org=?',(org,)).fetchone() or action in ('me','logout','revoke_sessions','disable_employee'),'social organization cannot use commercial APIs');return super().call(token,action,p)
    self.sweep40(c);r=self.social(c,uid,org,role,action,p);return r
   finally:self.principal.reset(ctx)
 def social(self,c,uid,org,role,a,p):
  def f(keys):fields(p,keys+' synthetic')
  def audit(id):self.audit(c,uid,a,{'id':id,'request_sha256':hashed(canonical(p).decode()),'synthetic':True})
  def done(id,**kw):audit(id);return {'id':id,'synthetic':True,'funds_moved':False,**kw}
  now=self.now().isoformat()
  if a=='social_program_propose':
   f('id authority domain currency budget ends numerator denominator');ident(p['id']);require(role=='owner' and self.org_kind(c,org,'SPONSOR') and self.org_kind(c,p['authority'],'PAIR') and p['domain'] in ('CARE','REWARDS') and p['currency'] in ZONES,'program denied');end=self.time(p['ends']);require(end>now,'expired');n=integer(p['numerator'],0,1000000);d=integer(p['denominator'],0,1000000);require((p['domain']=='CARE' and n>0 and d>0) or (p['domain']=='REWARDS' and n==d==0),'explicit Care policy only; Rewards has no FX');c.execute('INSERT INTO programs40 VALUES(?,?,?,?,?,?,?,?,?,?,NULL)',(p['id'],org,p['authority'],p['domain'],p['currency'],integer(p['budget'],1),end,n,d,uid));return done(p['id'],status='PENDING')
  if a=='social_program_approve':
   f('id');x=self.row(c,'programs40',p['id']);require(role=='checker' and x['sponsor']==org and x['owner']!=uid and not x['checker'] and x['ends']>now,'approval denied');c.execute('UPDATE programs40 SET checker=? WHERE id=?',(uid,x['id']));return done(x['id'],status='APPROVED',funds_verified=False)
  if a=='social_service_propose':
   f('id program provider category minor points stock');ident(p['id']);x=self.program(c,p['program']);require(role=='owner' and x['sponsor']==org and self.org_kind(c,p['provider'],'PROVIDER') and p['category'] in CATEGORIES,'service denied');m=integer(p['minor'],1);pts=integer(p['points'],0,200);require((x['domain']=='CARE' and pts==0 and m*x['num']%x['den']==0) or (x['domain']=='REWARDS' and pts>0),'domain or conversion');c.execute('INSERT INTO services40 VALUES(?,?,?,?,?,?,?,?,NULL,NULL)',(p['id'],x['id'],p['provider'],p['category'],m,pts,integer(p['stock'],1,100000),uid));return done(p['id'],status='PENDING')
  if a=='social_service_approve':
   f('id');s=self.row(c,'services40',p['id']);x=self.program(c,s['program']);require(role=='checker','denied');
   if org==x['sponsor'] and not s['checker'] and uid!=s['owner']:c.execute('UPDATE services40 SET checker=? WHERE id=?',(uid,s['id']))
   elif org==s['provider'] and s['checker'] and not s['provider_checker']:c.execute('UPDATE services40 SET provider_checker=? WHERE id=?',(uid,s['id']))
   else:raise ValueError('service approval denied')
   return done(s['id'],status='APPROVED' if org==s['provider'] else 'AWAIT_PROVIDER')
  if a=='social_consent':
   f('id program ends accepted');ident(p['id']);x=self.program(c,p['program']);end=self.time(p['ends']);require(role=='member' and p['accepted'] is True and now<end<=x['ends'],'consent denied');c.execute('INSERT INTO consent40 VALUES(?,?,?,?,0)',(p['id'],uid,x['id'],end));return done(p['id'],status='CONSENTED')
  if a=='social_revoke':
   f('id');co=self.row(c,'consent40',p['id']);require(role=='member' and co['member']==uid and not co['revoked'],'denied');c.execute('UPDATE consent40 SET revoked=1 WHERE id=?',(co['id'],));c.execute("INSERT INTO protection40 VALUES(?,?,?,?,?)",('revoke:'+co['id'],co['program'],uid,'CONSENT_REVOKED_MANUAL_ACCESS','REVIEW_REQUIRED'));self.sweep40(c);return done(co['id'],status='REVOKED',grants_retained=True)
  if a=='social_eligibility_fixture':
   f('id program member consent ends issued_at');ident(p['id']);self.fresh(p);x=self.program(c,p['program']);co=self.row(c,'consent40',p['consent']);end=self.time(p['ends']);require(role=='checker' and org==x['authority'] and co['member']==p['member'] and co['program']==x['id'] and not co['revoked'] and now<end<=co['ends'],'eligibility denied');self.member(c,p['member']);return self.sign(c,p|{'type':'PAIR_ELIGIBILITY_V1','authority':org})
  if a=='social_eligibility_accept':
   f('envelope');b=self.verify(c,p['envelope']);fields(b,'id program member consent ends issued_at type authority synthetic');self.fresh(b);x=self.program(c,b['program']);co=self.row(c,'consent40',b['consent']);end=self.time(b['ends']);require(role=='checker' and org==x['sponsor'] and b['type']=='PAIR_ELIGIBILITY_V1' and b['authority']==x['authority'] and co['member']==b['member'] and co['program']==x['id'] and not co['revoked'] and now<end<=co['ends'],'eligibility denied');c.execute('INSERT INTO eligibility40 VALUES(?,?,?,?,?,?)',(b['id'],x['id'],b['member'],co['id'],end,canonical(p['envelope']).decode()));return done(b['id'],status='ELIGIBLE')
  if a=='social_grant':
   f('id program member eligibility minor ends');ident(p['id']);x=self.program(c,p['program']);e=self.eligible(c,p['eligibility'],x,p['member']);m=integer(p['minor'],1);end=self.time(p['ends']);require(role=='checker' and org==x['sponsor'] and x['domain']=='CARE' and now<end<=min(x['ends'],e['ends']) and m*x['num']%x['den']==0 and self.exposure40(c,x)+m<=x['budget'],'grant denied');units=m*x['num']//x['den'];c.execute('INSERT INTO grants40 VALUES(?,?,?,?,?,?,?)',(p['id'],x['id'],p['member'],e['id'],m,units,end));return done(p['id'],minor=m,units=units,currency=x['currency'],policy_id=x['id'])
  if a=='social_activity_fixture':
   f('id program member eligibility activity points issued_at');ident(p['id']);self.fresh(p);x=self.program(c,p['program']);self.eligible(c,p['eligibility'],x,p['member']);require(role=='checker' and org==x['authority'] and x['domain']=='REWARDS' and p['activity'] in ACTIVITIES,'activity denied');integer(p['points'],1,200);return self.sign(c,p|{'type':'PAIR_ACTIVITY_V1','authority':org})
  if a=='social_earn':
   f('envelope');b=self.verify(c,p['envelope']);fields(b,'id program member eligibility activity points issued_at type authority synthetic');self.fresh(b);x=self.program(c,b['program']);self.eligible(c,b['eligibility'],x,b['member']);require(role=='checker' and org==x['sponsor'] and x['domain']=='REWARDS' and b['type']=='PAIR_ACTIVITY_V1' and b['authority']==x['authority'] and b['activity'] in ACTIVITIES,'earn denied');pts=integer(b['points'],1,200);month=self.now().astimezone(ZoneInfo('Asia/Kuala_Lumpur')).strftime('%Y-%m');total=c.execute('SELECT COALESCE(SUM(points),0) FROM reward_events40 WHERE member=? AND month=?',(b['member'],month)).fetchone()[0];require(total+pts<=200,'monthly cap');c.execute('INSERT INTO reward_events40 VALUES(?,?,?,?,?,?,?)',(b['id'],x['id'],b['member'],b['activity'],month,pts,canonical(p['envelope']).decode()));return done(b['id'],points=pts)
  if a=='social_reward_reverse_fixture':
   f('id event reason issued_at');ident(p['id']);self.fresh(p);v=self.row(c,'reward_events40',p['event']);x=self.program(c,v['program'],False);require(role=='checker' and org==x['authority'] and p['reason'] in ('DUPLICATE_ACTIVITY','INCORRECT_ACTIVITY'),'correction denied');return self.sign(c,p|{'type':'PAIR_REWARD_CORRECTION_V1','authority':org,'program':x['id'],'points':v['points']})
  if a=='social_reward_reverse':
   f('envelope');b=self.verify(c,p['envelope']);fields(b,'id event reason issued_at type authority program points synthetic');self.fresh(b);ident(b['id']);v=self.row(c,'reward_events40',b['event']);x=self.program(c,v['program'],False);require(role=='checker' and org==x['sponsor'] and b['type']=='PAIR_REWARD_CORRECTION_V1' and b['authority']==x['authority'] and b['program']==x['id'] and b['points']==v['points'] and b['reason'] in ('DUPLICATE_ACTIVITY','INCORRECT_ACTIVITY'),'correction denied');require(self.reward_state(c,x['id'],v['member'])['available_points']>=v['points'],'spent or reserved points require review');c.execute('INSERT INTO reward_reversals40 VALUES(?,?,?,?,?,?)',(b['id'],v['id'],x['id'],v['member'],v['points'],canonical(p['envelope']).decode()));return done(b['id'],reversed_points=v['points'],consumer_debt=0)
  if a=='social_reserve':
   f('id service eligibility grant_id');ident(p['id']);s=self.row(c,'services40',p['service']);x=self.program(c,s['program']);require(role=='member' and s['checker'] and s['provider_checker'],'reserve denied');e=self.eligible(c,p['eligibility'],x,uid);count=c.execute("SELECT COUNT(*) FROM service_res40 WHERE service=? AND status IN ('RESERVED','PROVED','AUTHORIZED','REVIEW_REQUIRED','SETTLED')",(s['id'],)).fetchone()[0];require(count<s['stock'],'stock denied');g=None;units=0
   if x['domain']=='CARE':
    g=self.row(c,'grants40',p['grant_id']);require(g['member']==uid and g['program']==x['id'] and g['eligibility']==e['id'] and self.grant_state(c,g)['available_minor']>=s['minor'],'grant denied');units=s['minor']*x['num']//x['den']
   else:require(p['grant_id'] is None and self.reward_state(c,x['id'],uid)['available_points']>=s['points'] and self.exposure40(c,x)+s['minor']<=x['budget'],'reward or budget denied')
   deadline=min((self.now()+timedelta(hours=24)).isoformat(),x['ends'],e['ends'],g['ends'] if g else x['ends']);c.execute('INSERT INTO service_res40 VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)',(p['id'],s['id'],x['id'],uid,g['id'] if g else None,e['id'],s['minor'],units,s['points'],deadline,'RESERVED'));return done(p['id'],status='RESERVED',deadline=deadline)
  if a in ('social_fulfil_fixture','social_fulfil','social_confirm','social_cancel','social_settle'):
   f('envelope' if a=='social_fulfil' else 'id issued_at' if a=='social_fulfil_fixture' else 'id accepted' if a=='social_confirm' else 'id');b=self.verify(c,p['envelope']) if a=='social_fulfil' else None;r=self.row(c,'service_res40',b['id'] if b else p['id']);s=self.row(c,'services40',r['service']);x=self.program(c,r['program'],a!='social_cancel');self.eligible(c,r['eligibility'],x,r['member']) if a!='social_cancel' else None
   if a=='social_fulfil_fixture':
    require(role=='checker' and org==s['provider'] and r['status']=='RESERVED','provider denied');self.fresh(p);return self.sign(c,p|{'type':'SERVICE_FULFILMENT_V1','provider':org,'service':s['id'],'minor':r['minor'],'currency':x['currency']})
   if a=='social_fulfil':
    fields(b,'id issued_at type provider service minor currency synthetic');self.fresh(b);require(role=='checker' and org==s['provider'] and r['status']=='RESERVED' and b['type']=='SERVICE_FULFILMENT_V1' and b['provider']==org and b['service']==s['id'] and b['minor']==r['minor'] and b['currency']==x['currency'],'fulfilment denied');c.execute("UPDATE service_res40 SET status='PROVED',proof=? WHERE id=?",(canonical(p['envelope']).decode(),r['id']));state='PROVED'
   elif a=='social_confirm':
    require(role=='member' and uid==r['member'] and r['status']=='PROVED' and p['accepted'] is True,'confirmation denied');c.execute("UPDATE service_res40 SET status='AUTHORIZED' WHERE id=?",(r['id'],));state='AUTHORIZED'
   elif a=='social_cancel':
    require(role=='member' and uid==r['member'] and r['status']=='RESERVED','cancel denied');c.execute("UPDATE service_res40 SET status='CANCELLED' WHERE id=?",(r['id'],));state='CANCELLED'
   else:
    require(role=='checker' and org==x['sponsor'] and r['status']=='AUTHORIZED','settlement denied');c.execute("UPDATE service_res40 SET status='SETTLED' WHERE id=?",(r['id'],));c.execute('INSERT INTO care_obligations40 VALUES(?,?,?,?,?,?,?)',(r['id'],x['id'],org,s['provider'],x['currency'],r['minor'],'SIMULATED_PAYABLE'));c.execute('INSERT INTO impact40 VALUES(?,?,?,?,?,?,?)',(r['id'],x['id'],s['category'],r['minor'],x['currency'],hashed(r['proof']),now));state='SETTLED'
   return done(r['id'],status=state)
  if a=='social_member_view':
   f('');require(role=='member','denied');gs=[dict(g)|self.grant_state(c,g)|{'digital_use_allowed':bool(c.execute("SELECT 1 FROM eligibility40 e JOIN consent40 co ON co.id=e.consent JOIN programs40 p ON p.id=e.program WHERE e.id=? AND e.ends>? AND co.ends>? AND co.revoked=0 AND p.ends>? AND ? > ?",(g['eligibility'],now,now,now,g['ends'],now)).fetchone())} for g in c.execute('SELECT * FROM grants40 WHERE member=?',(uid,))];rs=[{'program':x['id'],**self.reward_state(c,x['id'],uid)} for x in c.execute("SELECT id FROM programs40 WHERE domain='REWARDS' AND checker IS NOT NULL") if c.execute('SELECT 1 FROM reward_events40 WHERE program=? AND member=?',(x['id'],uid)).fetchone()];res=[dict(r) for r in c.execute('SELECT id,service,program,minor,units,points,deadline,status FROM service_res40 WHERE member=?',(uid,))];catalog=[dict(r) for r in c.execute("SELECT s.id,s.program,s.category,s.minor,s.points,p.currency,p.domain FROM services40 s JOIN programs40 p ON p.id=s.program WHERE s.provider_checker IS NOT NULL AND p.ends>? AND EXISTS(SELECT 1 FROM eligibility40 e JOIN consent40 co ON co.id=e.consent WHERE e.member=? AND e.program=p.id AND e.ends>? AND co.ends>? AND co.revoked=0)",(now,uid,now,now))];protection=[dict(r) for r in c.execute('SELECT id,program,reason,status FROM protection40 WHERE member=?',(uid,))];return dict(grants=gs,rewards=rs,reservations=res,catalog=catalog,protection=protection,synthetic=True,clinical_data=False)
  if a=='social_provider_view':
   f('');require(role in ('checker','cashier','auditor') and self.org_kind(c,org,'PROVIDER'),'denied');return {'rows':[dict(r) for r in c.execute('SELECT r.id,r.service,s.category,r.minor,p.currency,r.deadline,r.status FROM service_res40 r JOIN services40 s ON s.id=r.service JOIN programs40 p ON p.id=r.program WHERE s.provider=?',(org,))],'synthetic':True}
  if a=='social_payables':
   f('program');x=self.program(c,p['program'],False);require(role in ('owner','auditor') and org==x['sponsor'] or role=='auditor' and self.org_kind(c,org,'PROVIDER'),'denied');return {'rows':[dict(r) for r in c.execute('SELECT id,program,sponsor,provider,currency,minor,status FROM care_obligations40 WHERE program=? AND (sponsor=? OR provider=?)',(x['id'],org,org))],'synthetic':True,'funds_verified':False}
  if a=='social_impact':
   f('program');x=self.program(c,p['program'],False);require(role in ('owner','auditor') and org==x['sponsor'],'denied');rows=[dict(r) for r in c.execute('SELECT category,COUNT(*) AS fulfilled_count,SUM(minor) AS total_minor FROM impact40 WHERE program=? GROUP BY category',(x['id'],))];return {'program':x['id'],'domain':x['domain'],'currency':x['currency'],'budget_minor':x['budget'],'committed_minor':self.exposure40(c,x),'rows':rows,'synthetic':True,'funds_verified':False,'clinical_outcome_verified':False}
  raise ValueError('unknown social action')
