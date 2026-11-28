import argparse,getpass,os
from care40 import CareEngine
p=argparse.ArgumentParser();p.add_argument('action',choices=['social','org','user']);p.add_argument('id');p.add_argument('arg');p.add_argument('role',nargs='?');a=p.parse_args();e=CareEngine(os.getenv('LOOI_TRUST_DB','looi040.sqlite3'))
if a.action=='social':e.provision_social(a.id,a.arg,a.role)
elif a.action=='org':e.provision_org(a.id,a.arg)
else:e.provision(a.id,a.arg,a.role,getpass.getpass('Synthetic account password (14+ chars): '))
