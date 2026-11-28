"""One-shot local social expiry sweep; no background scheduler."""
import argparse,json
from care40 import CareEngine
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--db',required=True);a=p.parse_args();e=CareEngine(a.db)
 with e.tx() as c:n=e.sweep40(c)
 print(json.dumps({'processed':n,'synthetic':True,'funds_moved':False}))
