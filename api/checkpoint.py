"""Independent operator key, never stored in application DB. Pin checkpoint key separately."""
import argparse,json,os
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from cryptography.hazmat.primitives import serialization
from dual import canonical
from verify_audit import verify

def create(pack,app_key,signer):
 if not verify(pack,app_key):raise ValueError('audit denied')
 p={'app_key':app_key,'count':pack['head']['count'],'last_hash':pack['head']['last_hash'],'synthetic':True};return {'payload':p,'signature':signer.sign(canonical(p)).hex()}
def check(pack,app_key,cp,checkpoint_key):
 try:
  if not verify(pack,app_key):return False
  p=cp['payload'];Ed25519PublicKey.from_public_bytes(bytes.fromhex(checkpoint_key)).verify(bytes.fromhex(cp['signature']),canonical(p));n=p['count'];return p['synthetic'] is True and p['app_key']==app_key and type(n) is int and 0<n<=len(pack['rows']) and json.loads(pack['rows'][n-1]['payload'])['hash']==p['last_hash']
 except Exception:return False
if __name__=='__main__':
 p=argparse.ArgumentParser();s=p.add_subparsers(dest='cmd',required=True);g=s.add_parser('keygen');g.add_argument('key');c=s.add_parser('create');c.add_argument('audit');c.add_argument('key');c.add_argument('output');c.add_argument('--app-key',required=True);v=s.add_parser('verify');v.add_argument('audit');v.add_argument('checkpoint');v.add_argument('--app-key',required=True);v.add_argument('--checkpoint-key',required=True);a=p.parse_args()
 if a.cmd=='keygen':
  k=Ed25519PrivateKey.generate();fd=os.open(a.key,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.write(fd,k.private_bytes(serialization.Encoding.Raw,serialization.PrivateFormat.Raw,serialization.NoEncryption()));os.close(fd);print(k.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw).hex())
 elif a.cmd=='create':
  r=create(json.loads(Path(a.audit).read_text()),a.app_key,Ed25519PrivateKey.from_private_bytes(Path(a.key).read_bytes()));
  with open(a.output,'x') as f:json.dump(r,f,indent=2)
 else:
  ok=check(json.loads(Path(a.audit).read_text()),a.app_key,json.loads(Path(a.checkpoint).read_text()),a.checkpoint_key);print('CHECKPOINT='+('PASS' if ok else 'DENIED'));raise SystemExit(0 if ok else 1)
