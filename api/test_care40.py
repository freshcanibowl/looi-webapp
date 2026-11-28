import shutil,sqlite3,copy
from datetime import datetime,timezone,timedelta
from pathlib import Path
import pytest
from care40 import CareEngine
PW='Synthetic-Test-Password-40!'

@pytest.fixture(scope='module')
def template(tmp_path_factory):
 path=tmp_path_factory.mktemp('template')/'base.sqlite';t=[datetime(2026,11,27,tzinfo=timezone.utc)];e=CareEngine(path,lambda:t[0]);tokens={}
 for org,kind in [('S','SPONSOR'),('PAIR','PAIR'),('V','PROVIDER'),('X','SPONSOR'),('W','PROVIDER')]:e.provision_social(org,org,kind)
 for uid,org,role in [('so','S','owner'),('sc','S','checker'),('sa','S','auditor'),('pc','PAIR','checker'),('vc','V','checker'),('wc','W','checker'),('xc','X','checker'),('xo','X','owner'),('member-a','member-a','member'),('member-b','member-b','member')]:e.provision(uid,org,role,PW);tokens[uid]=e.login(uid,PW)
 def call(u,a,**p):return e.call(tokens[u],a,{'synthetic':True,**p})
 for domain,pid,n,d in [('CARE','care',3,2),('REWARDS','rewards',0,0)]:
  end=(t[0]+timedelta(days=30)).isoformat();call('so','social_program_propose',id=pid,authority='PAIR',domain=domain,currency='MYR',budget=1000,ends=end,numerator=n,denominator=d);call('sc','social_program_approve',id=pid)
  call('so','social_service_propose',id=pid+'-service',program=pid,provider='V',category='TRANSPORT' if domain=='CARE' else 'ESSENTIALS',minor=200,points=0 if domain=='CARE' else 30,stock=2);call('sc','social_service_approve',id=pid+'-service');call('vc','social_service_approve',id=pid+'-service')
  end=(t[0]+timedelta(days=20)).isoformat();call('member-a','social_consent',id=pid+'-consent',program=pid,ends=end,accepted=True);ev=call('pc','social_eligibility_fixture',id=pid+'-elig',program=pid,member='member-a',consent=pid+'-consent',ends=end,issued_at=t[0].isoformat());call('sc','social_eligibility_accept',envelope=ev)
 return path,t[0],tokens

@pytest.fixture
def lab(tmp_path,template):
 src,clock,tokens=template;db=tmp_path/'test.sqlite';shutil.copyfile(src,db);t=[clock];e=CareEngine(db,lambda:t[0]);tokens=dict(tokens)
 def c(u,a,**p):return e.call(tokens[u],a,{'synthetic':True,**p})
 return e,t,c,tokens

def advance(l,delta):
 e,t,c,tokens=l;t[0]+=delta
 for u in tokens:tokens[u]=e.login(u,PW)
def grant(l,id='g',minor=600):return l[2]('sc','social_grant',id=id,program='care',member='member-a',eligibility='care-elig',minor=minor,ends=(l[1][0]+timedelta(days=5)).isoformat())
def reserve(l,id='r',domain='care',grant_id='g'):return l[2]('member-a','social_reserve',id=id,service=domain+'-service',eligibility=domain+'-elig',grant_id=grant_id)
def prove(l,id='r'):
 c=l[2];proof=c('vc','social_fulfil_fixture',id=id,issued_at=l[1][0].isoformat());c('vc','social_fulfil',envelope=proof);return proof
def settle(l,id='r'):
 prove(l,id);l[2]('member-a','social_confirm',id=id,accepted=True);return l[2]('sc','social_settle',id=id)
def earn(l,id='e',points=60):
 c=l[2];p=c('pc','social_activity_fixture',id=id,program='rewards',member='member-a',eligibility='rewards-elig',activity='EDUCATION',points=points,issued_at=l[1][0].isoformat());return c('sc','social_earn',envelope=p)
def view(l):return l[2]('member-a','social_member_view')
def denied(fn):
 with pytest.raises((ValueError,sqlite3.IntegrityError)):fn()

def test_care_without_purchase(lab):
 g=grant(lab);assert g['units']==900;reserve(lab);settle(lab);v=view(lab)['grants'][0];assert (v['used_minor'],v['used_units'],v['available_minor'],v['available_units'])==(200,300,400,600);assert not view(lab)['rewards'];r=lab[2]('sa','social_impact',program='care');assert r['rows'][0]['fulfilled_count']==1 and not r['funds_verified']
def test_rewards_independent(lab):
 earn(lab);reserve(lab,domain='rewards',grant_id=None);settle(lab);v=view(lab);assert not v['grants'];assert v['rewards'][0]['available_points']==30 and v['rewards'][0]['used_points']==30;assert lab[2]('sa','social_impact',program='rewards')['committed_minor']==200

def test_budget_and_exact_ratio(lab):
 denied(lambda:grant(lab,minor=601));grant(lab);denied(lambda:grant(lab,'g2',402));assert lab[2]('sa','social_impact',program='care')['committed_minor']==600

def test_dual_authority(lab):
 c=lab[2];denied(lambda:c('so','social_grant',id='g',program='care',member='member-a',eligibility='care-elig',minor=200,ends=(lab[1][0]+timedelta(days=1)).isoformat()));denied(lambda:c('xc','social_program_approve',id='care'));denied(lambda:c('vc','social_eligibility_fixture',id='bad',program='care',member='member-a',consent='care-consent',ends=(lab[1][0]+timedelta(days=1)).isoformat(),issued_at=lab[1][0].isoformat()))

def test_monthly_cap_and_replay(lab):
 earn(lab,points=150);denied(lambda:earn(lab,'e2',51));denied(lambda:earn(lab,'e',10));earn(lab,'e2',50);assert view(lab)['rewards'][0]['earned_points']==200

def test_no_cross_domain(lab):
 grant(lab);earn(lab);denied(lambda:reserve(lab,domain='rewards',grant_id='g'));denied(lambda:reserve(lab,domain='care',grant_id=None));denied(lambda:lab[2]('so','budget_propose',id='bad',currency='MYR',amount=1000));assert view(lab)['grants'][0]['available_minor']==600

def test_no_cross_member_or_provider(lab):
 grant(lab);reserve(lab);c=lab[2];denied(lambda:c('member-b','social_reserve',id='bad',service='care-service',eligibility='care-elig',grant_id='g'));denied(lambda:c('wc','social_fulfil_fixture',id='r',issued_at=lab[1][0].isoformat()));prove(lab);denied(lambda:c('member-b','social_confirm',id='r',accepted=True));assert c('member-b','social_member_view')['grants']==[];assert c('wc','social_provider_view')['rows']==[]

def test_signed_proof_and_confirmation(lab):
 grant(lab);reserve(lab);c=lab[2];p=c('vc','social_fulfil_fixture',id='r',issued_at=lab[1][0].isoformat());bad=copy.deepcopy(p);bad['payload']['minor']=1;denied(lambda:c('vc','social_fulfil',envelope=bad));denied(lambda:c('sc','social_settle',id='r'));c('vc','social_fulfil',envelope=p);denied(lambda:c('vc','social_fulfil',envelope=p));denied(lambda:c('member-a','social_confirm',id='r',accepted=False));c('member-a','social_confirm',id='r',accepted=True);denied(lambda:c('xc','social_settle',id='r'));c('sc','social_settle',id='r');denied(lambda:c('sc','social_settle',id='r'))

def test_cancel_and_expiry(lab):
 grant(lab);reserve(lab);lab[2]('member-a','social_cancel',id='r');assert view(lab)['grants'][0]['available_minor']==600;reserve(lab,'r2');advance(lab,timedelta(hours=25));v=view(lab);assert v['grants'][0]['available_minor']==600 and v['reservations'][1]['status']=='EXPIRED'

def test_delivered_expiry_hold(lab):
 grant(lab);reserve(lab);prove(lab);advance(lab,timedelta(hours=25));v=view(lab);assert v['reservations'][0]['status']=='REVIEW_REQUIRED' and v['grants'][0]['reserved_minor']==200;denied(lambda:lab[2]('sc','social_settle',id='r'))

def test_consent_revoked_retains_entitlement(lab):
 grant(lab);reserve(lab);c=lab[2];c('member-a','social_revoke',id='care-consent');v=view(lab);assert v['grants'][0]['issued_minor']==600 and v['reservations'][0]['status']=='EXPIRED' and not any(x['program']=='care' for x in v['catalog']);denied(lambda:reserve(lab,'r2'))

def test_minimal_data_and_strict_synthetic(lab):
 grant(lab);reserve(lab);c=lab[2];r=c('vc','social_provider_view')['rows'][0];assert set(r)=={'id','service','category','minor','currency','deadline','status'};denied(lambda:c('member-a','social_consent',id='bad',program='care',ends=(lab[1][0]+timedelta(days=1)).isoformat(),accepted=True,diagnosis='test'));denied(lambda:lab[0].call(lab[3]['member-a'],'social_member_view',{'synthetic':False}));denied(lambda:c('xc','social_impact',program='care'))

def test_stock_and_concurrent_reservation(lab):
 from concurrent.futures import ThreadPoolExecutor
 grant(lab,minor=600)
 def run(i):
  try:reserve(lab,'r'+str(i));return True
  except ValueError:return False
 with ThreadPoolExecutor(max_workers=3) as ex:assert sum(ex.map(run,range(3)))==2
 assert view(lab)['grants'][0]['reserved_minor']==400

def test_http_auth(lab,monkeypatch):
 import importlib,sys
 from fastapi.testclient import TestClient
 monkeypatch.setenv('LOOI_TRUST_DB',lab[0].path);mod=importlib.import_module('secure_app040');monkeypatch.setattr(mod,'e',lab[0]);client=TestClient(mod.app);assert client.get('/').status_code==200;assert client.post('/api/social_member_view',json={'synthetic':True}).status_code==400;h={'Authorization':'Bearer '+lab[3]['member-a']};assert client.post('/api/social_member_view',headers=h,json={'synthetic':True}).status_code==200

def test_reward_expiry_hold_and_budget(lab):
 earn(lab,points=60);reserve(lab,domain='rewards',grant_id=None);prove(lab);advance(lab,timedelta(hours=25));v=view(lab);assert v['rewards'][0]['reserved_points']==30;assert lab[2]('sa','social_impact',program='rewards')['committed_minor']==200

def test_reward_correction_append_only(lab):
 earn(lab,points=100);c=lab[2];env=c('pc','social_reward_reverse_fixture',id='fix',event='e',reason='INCORRECT_ACTIVITY',issued_at=lab[1][0].isoformat());denied(lambda:c('xc','social_reward_reverse',envelope=env));assert c('sc','social_reward_reverse',envelope=env)['reversed_points']==100;denied(lambda:c('sc','social_reward_reverse',envelope=env));assert view(lab)['rewards'][0]['available_points']==0;denied(lambda:earn(lab,'new',101));earn(lab,'new',100)

def test_no_correction_of_spent_or_held_points(lab):
 earn(lab,points=60);reserve(lab,domain='rewards',grant_id=None);c=lab[2];env=c('pc','social_reward_reverse_fixture',id='fix',event='e',reason='INCORRECT_ACTIVITY',issued_at=lab[1][0].isoformat());denied(lambda:c('sc','social_reward_reverse',envelope=env));settle(lab);denied(lambda:c('sc','social_reward_reverse',envelope=env));assert view(lab)['rewards'][0]['used_points']==30

def test_protection_and_payables(lab):
 grant(lab);reserve(lab);settle(lab);c=lab[2];assert c('sa','social_payables',program='care')['rows'][0]['minor']==200;c('member-a','social_revoke',id='care-consent');v=view(lab);assert not v['grants'][0]['digital_use_allowed'] and v['protection'][0]['reason']=='CONSENT_REVOKED_MANUAL_ACCESS';assert c('sa','social_payables',program='care')['rows'][0]['status']=='SIMULATED_PAYABLE'

from test_risk31 import lab as commercial_lab
from test_alliance import issue as commercial_issue

def test_commercial_and_social_same_database(commercial_lab):
 old,t,_,tokens=commercial_lab;e=CareEngine(old.path,lambda:t[0]);
 def c(u,a,**p):return e.call(tokens[u],a,{'synthetic':True,**p})
 new=e,t,c,tokens;commercial_issue(new);before=c('Aauditor','risk_report',currency='MYR')['outstanding_minor'];assert before==500
 e.provision_social('S','Synthetic Sponsor','SPONSOR');e.provision_social('PAIR','Synthetic PAIR','PAIR');e.provision('so','S','owner',PW);e.provision('sc','S','checker',PW);e.provision('sa','S','auditor',PW)
 for u in ('so','sc','sa'):tokens[u]=e.login(u,PW)
 end=(t[0]+timedelta(days=7)).isoformat();c('so','social_program_propose',id='care',authority='PAIR',domain='CARE',currency='MYR',budget=1000,ends=end,numerator=3,denominator=2);c('sc','social_program_approve',id='care');assert c('Aauditor','risk_report',currency='MYR')['outstanding_minor']==before;assert c('sa','social_impact',program='care')['committed_minor']==0;denied(lambda:c('Aowner','social_program_propose',id='mix',authority='PAIR',domain='CARE',currency='MYR',budget=1000,ends=end,numerator=3,denominator=2));denied(lambda:c('so','alliance_register'))
