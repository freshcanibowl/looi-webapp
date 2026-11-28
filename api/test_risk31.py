import pytest
from datetime import datetime,timezone,timedelta
from risk31 import RiskAlliance
from test_trust import PW
from test_alliance import issue,advance,reserve,authorize,ready
from merchant_reconcile31 import attest,checkpoint,check,pub
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
@pytest.fixture
def lab(tmp_path):
 t=[datetime(2026,11,27,tzinfo=timezone.utc)];e=RiskAlliance(tmp_path/'r.db',lambda:t[0]);tokens={}
 for org in 'ABC':
  e.provision_org(org,org)
  for role in ['owner','maker','checker','cashier','auditor']:
   u=org+role;e.provision(u,org,role,PW);tokens[u]=e.login(u,PW)
 for u in ['member-a','member-b']:e.provision(u,u,'member',PW);tokens[u]=e.login(u,PW)
 def c(u,a,**p):return e.call(tokens[u],a,{'synthetic':True,**p})
 for org in 'ABC':c(org+'owner','alliance_register')
 c('Aowner','budget_propose',id='b',currency='MYR',amount=3000);c('Achecker','budget_approve',id='b')
 c('Aowner','coverage_propose',id='cover',currency='MYR',amount=1000,expires=(t[0]+timedelta(days=90)).isoformat(),reference='SYNTHETIC-ONLY');c('Achecker','coverage_approve',id='cover')
 L=e,t,c,tokens;contract(L,'ab','B');policy(L,'p','ab');return L

def contract(l,id,acceptor,family=None,version=1,days=30):
 e,t,c,_=l;c('Aowner','contract_propose',id=id,family=family or id,version=version,acceptor=acceptor,currency='MYR',cap=1000,start_at=t[0].isoformat(),end_at=(t[0]+timedelta(days=days)).isoformat(),due_days=7)
 for u in ['Achecker',acceptor+'owner',acceptor+'checker']:c(u,'alliance_approve',id=id)
def policy(l,id,agreement):
 c=l[2];c('Amaker','propose',id=id,currency='MYR',budget_minor=2000,rate_bps=500,units_numerator=2,units_denominator=1,expiry_days=60);c('Achecker','approve',id=id);c('Amaker','alliance_split',policy=id,agreement=agreement,alliance_bps=3000);c('Achecker','alliance_split_approve',policy=id)
def settle(l):
 r=ready(l);authorize(l,r);return l[2]('Bcashier','alliance_confirm',id='pos')
def risk(l):return l[2]('Aauditor','risk_report',currency='MYR')
def test_coverage(lab):
 issue(lab);issue(lab,'o2');assert risk(lab)['outstanding_minor']==1000
 with pytest.raises(ValueError):issue(lab,'o3')
def test_multi(lab):
 contract(lab,'ac','C');policy(lab,'pc','ac');issue(lab,policy='pc');advance(lab,7);c=lab[2];env=c('Cchecker','alliance_receipt',id='cpos',voucher='A:o:ALLIANCE',invoice=2000,currency='MYR',member='member-a',issued_at=lab[1][0].isoformat());r=c('Ccashier','alliance_reserve',envelope=env,units=200);authorize(lab,r,'cpos');assert c('Ccashier','alliance_confirm',id='cpos')['minor']==100;assert c('Cauditor','risk_report',currency='MYR')['gross_receivable_minor']==100;assert c('Bauditor','risk_report',currency='MYR')['gross_receivable_minor']==0
 def unused():pass

def test_contract_version(lab):
 issue(lab);contract(lab,'ab2','B','ab',2);policy(lab,'p2','ab2');
 with pytest.raises(ValueError):issue(lab,'o2')
 assert issue(lab,'o2','p2')['alliance_minor']==150
 advance(lab,7);r=reserve(lab);authorize(lab,r);assert lab[2]('Bcashier','alliance_confirm',id='pos')['minor']==100

def test_contract_expiry(lab):
 issue(lab);advance(lab,31)
 with pytest.raises(ValueError):issue(lab,'o2')
 r=reserve(lab);authorize(lab,r);assert lab[2]('Bcashier','alliance_confirm',id='pos')['minor']==100

def test_aging_and_simulation(lab):
 settle(lab);c=lab[2];assert risk(lab)['outstanding_minor']==500;c('Aowner','alliance_settlement_propose',id='pos');c('Bchecker','alliance_settlement_ack',id='pos');advance(lab,8);assert risk(lab)['overdue_minor']==100 and not risk(lab)['issuance_allowed'];assert c('Aauditor','risk_aging',currency='MYR')['rows'][0]['bucket']=='1-30'
 c('Achecker','risk_default',currency='MYR');assert risk(lab)['default_recorded'];c('Aowner','reactivate_propose',id='react')
 with pytest.raises(ValueError):c('Achecker','reactivate_approve',id='react')
def test_pause_reactivate(lab):
 issue(lab);c=lab[2];c('Bowner','alliance_status',status='PAUSED');assert c('Bauditor','risk_protection',currency='MYR')['rows'][0]['minor']==150;c('Bowner','reactivate_propose',id='r');assert c('Bchecker','reactivate_approve',id='r')['status']=='ACTIVE'
def test_return(lab):
 settle(lab);c=lab[2];p=c('Bchecker','return_fixture',id='r',obligation='pos',issued_at=lab[1][0].isoformat());c('Bowner','return_propose',envelope=p)
 with pytest.raises(ValueError):c('Bchecker','return_ack',id='r')
 assert c('Achecker','return_ack',id='r')['consumer_debt_minor']==0;assert risk(lab)['gross_payable_minor']==100;assert c('Bauditor','risk_protection',currency='MYR')['rows'][0]['reason']=='ACCEPTOR_RETURN'
def test_independent_checkpoint(lab):
 settle(lab);e,t,c,_=lab;ka,kb,kv=[Ed25519PrivateKey.generate() for _ in range(3)];keys={'A':pub(ka),'B':pub(kb)};key=e.public_key();a=attest(c('Aauditor','risk_signed_report',currency='MYR'),key,'A',ka);b=attest(c('Bauditor','risk_signed_report',currency='MYR'),key,'B',kb);cp=checkpoint(a,b,key,keys,kv);assert check(a,b,key,keys,cp,pub(kv));advance(lab,1);a2=attest(c('Aauditor','risk_signed_report',currency='MYR'),key,'A',ka);assert not check(a2,b,key,keys,cp,pub(kv));a['payload']['report']['payload']['obligations'][0]['minor']=1;assert not check(a,b,key,keys,cp,pub(kv))
def test_coverage_approval(lab):
 issue(lab);c=lab[2];c('Aowner','coverage_propose',id='bad',currency='MYR',amount=499,expires=(lab[1][0]+timedelta(days=1)).isoformat(),reference='TEST')
 for u in ('Aowner','Bchecker','Achecker'):
  with pytest.raises(ValueError):c(u,'coverage_approve',id='bad')
def test_old_endpoint_denied(lab):
 with pytest.raises(ValueError):lab[2]('Aowner','alliance_agreement',id='old',acceptor='B',currency='MYR',cap=100)

def test_old_local_path(lab):
 e,t,c,_=lab;c('Amaker','propose',id='local',currency='MYR',budget_minor=1000,rate_bps=500,units_numerator=2,units_denominator=1,expiry_days=60);c('Achecker','approve',id='local');issue(lab,'local-order','local','issue');advance(lab,7);env=c('Achecker','pos_fixture',receipt_id='lpos',tenant='A',member='member-a',currency='MYR',invoice_minor=2000,voucher='A:local-order',issued_at=t[0].isoformat());r=c('Acashier','reserve',key='lres',id='lres',checkout_id='lcheckout',units=200,envelope=env);q=c('member-a','checkout_view',checkout_id='lcheckout');c('member-a','member_confirm',key='lcons',id='lres',checkout_id='lcheckout',qr_token=r['qr_token'],quote_hash=q['quote_hash'],accepted=True);assert c('Acashier','confirm',key='lconf',id='lres',checkout_id='lcheckout')['state']=='SETTLED';assert risk(lab)['outstanding_minor']==400

def test_coverage_expiry(lab):
 advance(lab,91)
 assert risk(lab)['coverage_minor']==0 and not risk(lab)['issuance_allowed']
 with pytest.raises(ValueError):issue(lab)

def test_contract_scope(lab):
 contract(lab,'ac','C');c=lab[2];assert len(c('Aauditor','contract_list')['rows'])==2;assert len(c('Bauditor','contract_list')['rows'])==1;assert c('Cauditor','contract_list')['rows'][0]['id']=='ac'
 with pytest.raises(ValueError):c('member-a','contract_list')

def test_http(tmp_path,monkeypatch):
 import importlib
 from fastapi.testclient import TestClient
 monkeypatch.setenv('LOOI_TRUST_DB',str(tmp_path/'http31.db'));m=importlib.import_module('secure_app031');m=importlib.reload(m);m.e.provision_org('C','C');m.e.provision('Cowner','C','owner',PW);cl=TestClient(m.app);assert cl.get('/').status_code==200;assert cl.post('/api/risk_report',json={'currency':'MYR','synthetic':True}).status_code==400;t=cl.post('/login',json={'id':'Cowner','password':PW}).json()['token'];h={'Authorization':'Bearer '+t};assert cl.post('/api/alliance_register',json={'synthetic':True},headers=h).status_code==200;assert cl.post('/api/risk_report',json={'currency':'MYR','synthetic':True},headers=h).json()['funds_verified'] is False;assert cl.post('/api/alliance_agreement',json={'synthetic':True},headers=h).status_code==400
