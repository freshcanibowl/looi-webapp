"""Offline independent merchant attestations; no bank or actual payment verification."""
import argparse,hashlib,json,os
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from cryptography.hazmat.primitives import serialization
from dual import canonical,require

def pub(k):return k.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw).hex()
def sha(x):return hashlib.sha256(canonical(x)).hexdigest()
def signed(p,k):return {'payload':p,'signature':k.sign(canonical(p)).hex()}
def verify(env,key):
 require(type(env) is dict and set(env)=={'payload','signature'},'invalid envelope');Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(bytes.fromhex(env['signature']),canonical(env['payload']));return env['payload']
def attest(report,app_key,org,merchant_key):
 p=verify(report,app_key);require(p['org']==org and p['synthetic'] is True and p['funds_moved'] is False,'scope');return signed({'org':org,'report':report,'synthetic':True},merchant_key)
def match(a,b,app_key,keys):
 pa,pb=[verify(env,keys[env['payload']['org']]) for env in (a,b)];orgs={pa['org'],pb['org']};require(len(orgs)==2 and keys[pa['org']]!=keys[pb['org']] and app_key not in (keys[pa['org']],keys[pb['org']]),'independent keys required');reports=[]
 for p in (pa,pb):
  r=verify(p['report'],app_key);require(p['synthetic'] is True and r['synthetic'] is True and r['funds_moved'] is False and r['org']==p['org'],'scope');reports.append(r)
 x,y=reports;require(x['currency']==y['currency'],'currency');pairs=[];returns=[]
 for r in reports:
  rows=r['obligations'];require(len({o['id'] for o in rows})==len(rows),'duplicates');require(all(r['org'] in (o['issuer'],o['acceptor']) and o['currency']==r['currency'] and type(o['minor']) is int and o['minor']>0 and type(o['units']) is int and o['units']>0 for o in rows),'obligation scope');p=sorted([o for o in rows if {o['issuer'],o['acceptor']}==orgs],key=lambda o:o['id']);pairs.append(p);ids={o['id'] for o in p};rr=r['returns'];require(len({o['id'] for o in rr})==len(rr) and len({o['obligation'] for o in rr})==len(rr) and all(o['obligation'] in {i['id'] for i in rows} for o in rr),'return scope');returns.append(sorted([o for o in rr if o['obligation'] in ids],key=lambda o:o['id']))
 require(pairs[0]==pairs[1] and returns[0]==returns[1],'mismatch');return {'orgs':sorted(orgs),'currency':x['currency'],'gross_minor':sum(o['minor'] for o in pairs[0]),'report_hashes':{p['org']:sha(p['report']) for p in (pa,pb)},'audit_sequences':{r['org']:r['audit_seq'] for r in reports},'synthetic':True,'funds_verified':False}
def checkpoint(a,b,app_key,keys,verifier_key):
 require(pub(verifier_key) not in [app_key,*keys.values()],'separate verifier required');return signed(match(a,b,app_key,keys),verifier_key)
def check(a,b,app_key,keys,cp,verifier_key):
 try:
  require(verifier_key not in [app_key,*keys.values()],'separate verifier required');return verify(cp,verifier_key)==match(a,b,app_key,keys)
 except Exception:return False

def load(p):return json.loads(Path(p).read_text())
def save(p,v):
 with open(p,'x',encoding='utf8') as f:json.dump(v,f,indent=2)
def private(p):return Ed25519PrivateKey.from_private_bytes(Path(p).read_bytes())
if __name__=='__main__':
 p=argparse.ArgumentParser();s=p.add_subparsers(dest='cmd',required=True);g=s.add_parser('keygen');g.add_argument('path');a=s.add_parser('attest');a.add_argument('report');a.add_argument('org');a.add_argument('key');a.add_argument('output');a.add_argument('--app-key',required=True)
 for cmd in ('checkpoint','verify'):
  a=s.add_parser(cmd);a.add_argument('a');a.add_argument('b');a.add_argument('checkpoint');a.add_argument('--app-key',required=True);a.add_argument('--merchant-keys',required=True);a.add_argument('--verifier-key',required=True)
 a=p.parse_args()
 if a.cmd=='keygen':
  k=Ed25519PrivateKey.generate();fd=os.open(a.path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.write(fd,k.private_bytes(serialization.Encoding.Raw,serialization.PrivateFormat.Raw,serialization.NoEncryption()));os.close(fd);print(pub(k))
 elif a.cmd=='attest':save(a.output,attest(load(a.report),a.app_key,a.org,private(a.key)))
 elif a.cmd=='checkpoint':save(a.checkpoint,checkpoint(load(a.a),load(a.b),a.app_key,load(a.merchant_keys),private(a.verifier_key)))
 else:
  ok=check(load(a.a),load(a.b),a.app_key,load(a.merchant_keys),load(a.checkpoint),a.verifier_key);print('CHECKPOINT='+('PASS' if ok else 'DENIED'));raise SystemExit(0 if ok else 1)
