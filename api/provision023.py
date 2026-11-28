import argparse,getpass,os,json
from checkout23 import SecureCheckout
p=argparse.ArgumentParser();p.add_argument('action',choices=['org','user','export']);p.add_argument('id');p.add_argument('org_or_name',nargs='?');p.add_argument('role',nargs='?');a=p.parse_args();e=SecureCheckout(os.getenv('LOOI_TRUST_DB','looi023.sqlite3'))
if a.action=='org':e.provision_org(a.id,a.org_or_name)
elif a.action=='user':e.provision(a.id,a.org_or_name,a.role,getpass.getpass('Password (14+ chars): '))
else:
 with open(a.id,'x',encoding='utf8') as f:json.dump(e.export_audit(),f,indent=2)
