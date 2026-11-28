"""Offline bilateral report integrity and matching, not proof of payment."""
import json,argparse,sys
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from dual import canonical

def need(condition):
 if not condition: raise ValueError("invalid report")

def verify_pair(a,b,key):
 try:
  k=Ed25519PublicKey.from_public_bytes(bytes.fromhex(key));p=[]
  for env in (a,b):
   need(set(env)=={'payload','signature'});v=env['payload'];k.verify(bytes.fromhex(env['signature']),canonical(v));need(v['synthetic'] is True and v['funds_moved'] is False);p.append(v)
  x,y=p;need(x['org']!=y['org']);pair={x['org'],y['org']};totals={}
  for name in ('obligations','disputes'):
   matches=[]
   for v in p:
    rows=v[name];need(len({r['id'] for r in rows})==len(rows))
    for r in rows:need(v['org'] in (r['issuer'],r['acceptor']) and type(r['minor']) is int and r['minor']>0 and type(r['units']) is int and r['units']>0)
    matches.append(sorted([r for r in rows if {r['issuer'],r['acceptor']}==pair],key=lambda r:r['id']))
   need(matches[0]==matches[1])
   if name=='obligations':
    for r in matches[0]:
     code=r['currency'];totals[code]=totals.get(code,0)+r['minor']
  return {'valid':True,'matched_minor_by_currency':totals,'funds_verified':False,'synthetic':True}
 except Exception:return {'valid':False,'funds_verified':False,'synthetic':True}
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('issuer');p.add_argument('acceptor');p.add_argument('--trusted-key',required=True);a=p.parse_args();r=verify_pair(json.load(open(a.issuer)),json.load(open(a.acceptor)),a.trusted_key);print(json.dumps(r));sys.exit(0 if r['valid'] else 1)
