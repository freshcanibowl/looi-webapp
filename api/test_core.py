from core import Engine
from datetime import datetime,timezone,timedelta
import pytest,sqlite3
@pytest.fixture
def lab(tmp_path):
 t=[datetime(2026,11,27,tzinfo=timezone.utc)];e=Engine(tmp_path/'db',lambda:t[0]);p=dict(id='p',currency='MYR',budget_minor=1500,rate_bps=500,units_numerator=2,units_denominator=1,expiry_days=30,synthetic=True);o=dict(order_id='o',policy='p',member='member-a',currency='MYR',paid_minor=10000,gross_margin_minor=3500,other_cost_minor=1200,synthetic=True);return e,t,p,o
def ready(l):
 e,t,p,o=l;e.propose('ace-maker-a',p);e.approve('ace-checker-a',{'id':'p','synthetic':True});return e,t,p,o
def test_conversion(lab):
 e,t,p,o=ready(lab);r=e.issue('ace-maker-a',o);assert (r['voucher_minor'],r['looi_units'])==(500,1000);assert not r['cash_value_guaranteed']
def test_no_default(lab):
 e,t,p,o=lab;del p['units_numerator'];
 with pytest.raises(ValueError):e.propose('ace-maker-a',p)
def test_pending(lab):
 e,t,p,o=lab;e.propose('ace-maker-a',p)
 with pytest.raises(ValueError):e.issue('ace-maker-a',o)
def test_self_approval(lab):
 e,t,p,o=lab;e.propose('ace-maker-a',p)
 with pytest.raises(ValueError):e.approve('ace-maker-a',{'id':'p','synthetic':True})
def test_cross_approval(lab):
 e,t,p,o=lab;e.propose('ace-maker-a',p)
 with pytest.raises(ValueError):e.approve('ace-checker-b',{'id':'p','synthetic':True})
def test_currency(lab):
 e,t,p,o=ready(lab)
 with pytest.raises(ValueError):e.issue('ace-maker-a',o|{'currency':'SGD'})
def test_budget(lab):
 e,t,p,o=ready(lab)
 for i in range(3):e.issue('ace-maker-a',o|{'order_id':str(i)})
 with pytest.raises(ValueError):e.issue('ace-maker-a',o)
def test_duplicate(lab):
 e,t,p,o=ready(lab);e.issue('ace-maker-a',o)
 with pytest.raises(sqlite3.IntegrityError):e.issue('ace-maker-a',o)
def test_margin(lab):
 e,t,p,o=ready(lab)
 with pytest.raises(ValueError):e.issue('ace-maker-a',o|{'gross_margin_minor':100})
def test_real(lab):
 e,t,p,o=ready(lab)
 with pytest.raises(ValueError):e.issue('ace-maker-a',o|{'synthetic':False})
def test_scope(lab):
 e,t,p,o=ready(lab);e.issue('ace-maker-a',o);assert not e.view('member-b') and not e.view('ace-maker-b')
def test_release_expiry(lab):
 e,t,p,o=ready(lab);e.issue('ace-maker-a',o);assert e.view('member-a')[0]['unlocked_units']==0;t[0]+=timedelta(days=7);assert e.view('member-a')[0]['unlocked_units']==1000;t[0]+=timedelta(days=23);assert e.view('member-a')[0]['expired']
def test_nonexact(lab):
 e,t,p,o=lab;e.propose('ace-maker-a',p|{'units_numerator':1,'units_denominator':3});e.approve('ace-checker-a',{'id':'p','synthetic':True})
 with pytest.raises(ValueError):e.issue('ace-maker-a',o)
def test_currency_local_not_fx(lab):
 e,t,p,o=lab;e.propose('ace-maker-a',p|{'currency':'JPY'});e.approve('ace-checker-a',{'id':'p','synthetic':True});assert e.issue('ace-maker-a',o|{'currency':'JPY'})['currency']=='JPY'
