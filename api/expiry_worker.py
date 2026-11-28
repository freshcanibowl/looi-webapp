import argparse, os, json
from checkout23 import SecureCheckout
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--db',required=True);p.add_argument('--batch',type=int,default=100);a=p.parse_args();e=SecureCheckout(a.db);cursor='';total=0
 while True:
  r=e.expire_batch(a.batch,cursor);total+=r['scanned'];cursor=r['next_cursor']
  if not cursor:break
 print(json.dumps({'scanned':total,'synthetic':True,'worker_pass':True}))
