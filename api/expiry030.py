"""One-shot sweep, synthetic local database only."""
import argparse,json
from alliance import Alliance
p=argparse.ArgumentParser();p.add_argument('--db',required=True);a=p.parse_args();e=Alliance(a.db)
with e.tx() as c:
 ids=[r[0] for r in c.execute('SELECT id FROM avouchers ORDER BY id')]
 for id in ids:e.sweep_a(c,e.order(c,id))
print(json.dumps({'scanned':len(ids),'synthetic':True}))
