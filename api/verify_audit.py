import json,argparse,sys
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from dual import canonical,digest
def verify(pack,pinned_key):
 try:
  if pack['public_key']!=pinned_key or pack['complete_chain'] is not True or pack['synthetic'] is not True: return False
  key=Ed25519PublicKey.from_public_bytes(bytes.fromhex(pinned_key));prev='GENESIS'
  for i,r in enumerate(pack['rows'],1):
   p=json.loads(r['payload']);key.verify(bytes.fromhex(r['signature']),canonical(p));
   if not (r['seq']==p['seq']==i and p['prev']==prev and p['hash']==digest([prev,p['actor'],p['kind'],p['payload']])):return False
   prev=p['hash']
  head=pack['head'];key.verify(bytes.fromhex(pack['head_signature']),canonical(head));return bool(pack['rows']) and head=={'count':len(pack['rows']),'last_hash':prev,'synthetic':True}
 except Exception:return False
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('file');p.add_argument('--trusted-key',required=True);a=p.parse_args();ok=verify(json.load(open(a.file,encoding='utf8')),a.trusted_key);print('AUDIT_SIGNATURE_CHAIN='+('PASS' if ok else 'REJECTED'));sys.exit(0 if ok else 1)
