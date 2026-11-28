import sqlite3,json,hashlib
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
KL=ZoneInfo('Asia/Kuala_Lumpur')
def require(ok,msg):
    if not ok: raise ValueError(msg)
def integer(v,lo=0,hi=100000000):
    require(type(v) is int and lo<=v<=hi,'invalid integer');return v
def digest(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':')).encode()).hexdigest()
class Engine:
    def __init__(self,path,clock=lambda:datetime.now(timezone.utc)):
        self.path=str(path);self.clock=clock
        with self.tx() as c:c.executescript('''
        CREATE TABLE IF NOT EXISTS campaign(id TEXT PRIMARY KEY, merchant TEXT NOT NULL, budget INTEGER NOT NULL, rate INTEGER NOT NULL, margin INTEGER NOT NULL, fees INTEGER NOT NULL, commission INTEGER NOT NULL, other INTEGER NOT NULL, active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS voucher(id TEXT PRIMARY KEY,campaign TEXT NOT NULL REFERENCES campaign(id),member TEXT NOT NULL, paid INTEGER NOT NULL,issued INTEGER NOT NULL, day TEXT NOT NULL, redeemed INTEGER DEFAULT 0,reversed INTEGER DEFAULT 0,refunded INTEGER DEFAULT 0,exception INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS commercial_events(seq INTEGER PRIMARY KEY, actor TEXT,kind TEXT,payload TEXT,prev TEXT,hash TEXT);
        CREATE TABLE IF NOT EXISTS requests(actor TEXT,key TEXT,hash TEXT,result TEXT,PRIMARY KEY(actor,key));
        CREATE TABLE IF NOT EXISTS reward_points(id TEXT PRIMARY KEY,member TEXT,points INTEGER CHECK(points>=0));
        CREATE TABLE IF NOT EXISTS sponsored_benefits(id TEXT PRIMARY KEY,sponsor TEXT,member TEXT,service TEXT,ceiling_sen INTEGER CHECK(ceiling_sen>=0));
        CREATE TABLE IF NOT EXISTS settlement_liability(id TEXT PRIMARY KEY,issuer TEXT,kind TEXT,amount_sen INTEGER CHECK(amount_sen>=0),status TEXT CHECK(status IN ('SIMULATED_DISCOUNT','REFUND_EXCEPTION')));
        CREATE TABLE IF NOT EXISTS outbox(seq INTEGER PRIMARY KEY,event_hash TEXT NOT NULL);
        ''')
    @contextmanager
    def tx(self):
        c=sqlite3.connect(self.path,timeout=10);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');c.execute('BEGIN IMMEDIATE')
        try:yield c;c.commit()
        except BaseException:c.rollback();raise
        finally:c.close()
    def date(self):return self.clock().astimezone(KL).date()
    def audit(self,c,actor,kind,p):
        last=c.execute('SELECT hash FROM commercial_events ORDER BY seq DESC LIMIT 1').fetchone();prev=last[0] if last else 'GENESIS';data=json.dumps(p,sort_keys=True);h=digest([prev,actor,kind,data]);cur=c.execute('INSERT INTO commercial_events(actor,kind,payload,prev,hash) VALUES(?,?,?,?,?)',(actor,kind,data,prev,h));c.execute('INSERT INTO outbox VALUES(?,?)',(cur.lastrowid,h))
    def run(self,actor,key,kind,p,fn):
        require(isinstance(key,str) and 1<=len(key)<=100,'invalid key');require(p.get('synthetic') is True,'synthetic only');h=digest([kind,p])
        with self.tx() as c:
            old=c.execute('SELECT * FROM requests WHERE actor=? AND key=?',(actor,key)).fetchone()
            if old:require(old['hash']==h,'idempotency conflict');return json.loads(old['result'])
            result=fn(c);self.audit(c,actor,kind,p);c.execute('INSERT INTO requests VALUES(?,?,?,?)',(actor,key,h,json.dumps(result)));return result
    def create(self,actor,key,p):
        def f(c):
            budget=integer(p['budget'],1,15000);rate=integer(p['rate'],500,2000);margin=integer(p['margin'],0,10000);fees=integer(p['fees'],0,10000);commission=integer(p['commission'],0,10000);other=integer(p['other'],0,100000);require(margin>rate+fees+commission,'negative margin');require(p.get('local_split')==10000,'local only');cid=p['id'];require(isinstance(cid,str) and 1<=len(cid)<=64,'id');c.execute('INSERT INTO campaign(id,merchant,budget,rate,margin,fees,commission,other) VALUES(?,?,?,?,?,?,?,?)',(cid,actor,budget,rate,margin,fees,commission,other));return {'id':cid,'synthetic':True}
        return self.run(actor,key,'campaign',p,f)
    def issue(self,actor,key,p):
        def f(c):
            a=c.execute('SELECT * FROM campaign WHERE id=? AND merchant=? AND active=1',(p['campaign'],actor)).fetchone();require(a,'campaign denied');paid=integer(p['paid_sen'],1);require(p.get('member') in ('member-a','member-b'),'demo member only');amount=paid*a['rate']//10000;require(amount>0,'zero voucher');require(paid*(a['margin']-a['rate']-a['fees']-a['commission'])//10000-a['other']>0,'margin protection');spent=c.execute('SELECT COALESCE(SUM(issued-reversed),0) FROM voucher WHERE campaign=?',(a['id'],)).fetchone()[0];require(spent+amount<=a['budget'],'budget exhausted');vid=actor+':'+p['order'];c.execute('INSERT INTO voucher(id,campaign,member,paid,issued,day) VALUES(?,?,?,?,?,?)',(vid,a['id'],p['member'],paid,amount,self.date().isoformat()));return {'id':vid,'issued_sen':amount,'synthetic':True}
        return self.run(actor,key,'issue',p,f)
    def view(self,v):
        from datetime import date
        days=max(0,min(7,(self.date()-date.fromisoformat(v['day'])).days));q,r=divmod(v['issued'],7);released=days*q+min(days,r);remaining=v['issued']-v['reversed']-v['redeemed'];available=max(0,min(remaining,released-v['redeemed']));return dict(v)|{'available':available,'locked':remaining-available,'synthetic':True,'schedule':[q+(i<r) for i in range(7)]}
    def redeem(self,actor,key,p):
        def f(c):
            v=c.execute('SELECT v.* FROM voucher v JOIN campaign a ON a.id=v.campaign WHERE v.id=? AND a.merchant=?',(p['id'],actor)).fetchone();require(v and v['member']==p['member'],'voucher denied');amount=integer(p['amount'],1);basket=integer(p['basket'],1);require(amount<=basket and amount<=self.view(v)['available'],'insufficient entitlement');c.execute('UPDATE voucher SET redeemed=redeemed+? WHERE id=?',(amount,v['id']));c.execute('INSERT INTO settlement_liability VALUES(?,?,?,?,?)',(actor+':'+key,actor,'LOCAL_DISCOUNT',amount,'SIMULATED_DISCOUNT'));return {'redeemed':amount,'net_paid':basket-amount,'synthetic':True}
        return self.run(actor,key,'redeem',p,f)
    def refund(self,actor,key,p):
        def f(c):
            v=c.execute('SELECT v.*,a.rate FROM voucher v JOIN campaign a ON a.id=v.campaign WHERE v.id=? AND a.merchant=?',(p['id'],actor)).fetchone();require(v,'voucher denied');amount=integer(p['amount'],1);total=v['refunded']+amount;require(total<=v['paid'],'refund exceeds paid');target=v['issued']-(v['paid']-total)*v['rate']//10000;reverse=min(target,v['issued']-v['redeemed']);exception=max(0,target-reverse);c.execute('UPDATE voucher SET refunded=?,reversed=?,exception=? WHERE id=?',(total,reverse,exception,v['id']));
            if exception>v['exception']:c.execute('INSERT INTO settlement_liability VALUES(?,?,?,?,?)',(actor+':'+key,actor,'REFUND_EXCEPTION',exception-v['exception'],'REFUND_EXCEPTION'))
            return {'reversed':reverse,'exception':exception,'synthetic':True}
        return self.run(actor,key,'refund',p,f)
    def list(self,actor,role):
        with self.tx() as c:
            sql='SELECT v.* FROM voucher v JOIN campaign a ON a.id=v.campaign WHERE '+('a.merchant=?' if role=='merchant' else 'v.member=?');return [self.view(v) for v in c.execute(sql,(actor,))]
    def inspect(self,actor):
        with self.tx() as c:
            prev='GENESIS';ok=True
            for e in c.execute('SELECT * FROM commercial_events ORDER BY seq'):
                ok=ok and e['prev']==prev and e['hash']==digest([prev,e['actor'],e['kind'],e['payload']]);prev=e['hash']
            return {'synthetic':True,'chain_valid':ok,'campaigns':[dict(r) for r in c.execute('SELECT * FROM campaign WHERE merchant=?',(actor,))],'events':[dict(r) for r in c.execute('SELECT kind,hash FROM commercial_events WHERE actor=?',(actor,))],'liabilities':[dict(r) for r in c.execute('SELECT * FROM settlement_liability WHERE issuer=?',(actor,))]}
