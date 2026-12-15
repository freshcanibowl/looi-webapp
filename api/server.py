"""$Looi Build 04.0 deployable server.

Synthetic-only care & rewards engine. No real funds, no patient data.
Defaults to localhost-only; set LOOI_SERVE_ALL=1 only behind a trusted reverse proxy.
"""
import os, secrets, json
from pathlib import Path
from datetime import datetime, timezone, timedelta
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from care40 import CareEngine

WWW = Path(__file__).resolve().parent.parent / 'www'
DB_PATH = os.getenv('LOOI_DB', str(Path(__file__).resolve().parent / 'looi040.sqlite3'))
SEED_DEMO = os.getenv('LOOI_SEED_DEMO', '1') == '1'
SERVE_ALL = os.getenv('LOOI_SERVE_ALL', '0') == '1'
ORIGIN = os.getenv('LOOI_ORIGIN', 'http://localhost:8080')

app = FastAPI(title='PAIR / AI Missy $Looi Build 04.0 — SYNTHETIC ONLY')
_needs_seed = SEED_DEMO and not Path(DB_PATH).exists()
engine = CareEngine(DB_PATH)

def _seed_demo():
    """Seed the same synthetic scenario demo040.py validates, with known logins."""
    now = datetime.now(timezone.utc)
    e = engine
    creds = {}
    for org, kind in [('S', 'SPONSOR'), ('PAIR', 'PAIR'), ('V', 'PROVIDER')]:
        e.provision_social(org, 'Synthetic ' + org, kind)
    for uid, org, role in [('so', 'S', 'owner'), ('sc', 'S', 'checker'), ('sa', 'S', 'auditor'),
                           ('pc', 'PAIR', 'checker'), ('vc', 'V', 'checker'),
                           ('member-a', 'member-a', 'member')]:
        pw = 'demo-' + secrets.token_urlsafe(12)
        e.provision(uid, org, role, pw)
        creds[uid] = pw
    tokens = {u: e.login(u, p) for u, p in creds.items()}

    def c(u, a, **p):
        return e.call(tokens[u], a, {'synthetic': True, **p})

    end = (now + timedelta(days=10)).isoformat()
    for pid, domain, n, d, category, minor, points in [
            ('care-v1', 'CARE', 3, 2, 'TRANSPORT', 2000, 0),
            ('rewards-v1', 'REWARDS', 0, 0, 'ESSENTIALS', 500, 30)]:
        c('so', 'social_program_propose', id=pid, authority='PAIR', domain=domain,
          currency='MYR', budget=10000, ends=end, numerator=n, denominator=d)
        c('sc', 'social_program_approve', id=pid)
        c('so', 'social_service_propose', id=pid + '-service', program=pid, provider='V',
          category=category, minor=minor, points=points, stock=2)
        c('sc', 'social_service_approve', id=pid + '-service')
        c('vc', 'social_service_approve', id=pid + '-service')
        c('member-a', 'social_consent', id=pid + '-consent', program=pid, ends=end, accepted=True)
        p = c('pc', 'social_eligibility_fixture', id=pid + '-eligible', program=pid,
              member='member-a', consent=pid + '-consent', ends=end, issued_at=now.isoformat())
        c('sc', 'social_eligibility_accept', envelope=p)
    c('sc', 'social_grant', id='care-grant', program='care-v1', member='member-a',
      eligibility='care-v1-eligible', minor=5000, ends=end)

    def fulfill(pid, grant):
        r = pid + '-reservation'
        c('member-a', 'social_reserve', id=r, service=pid + '-service',
          eligibility=pid + '-eligible', grant_id=grant)
        proof = c('vc', 'social_fulfil_fixture', id=r, issued_at=now.isoformat())
        c('vc', 'social_fulfil', envelope=proof)
        c('member-a', 'social_confirm', id=r, accepted=True)
        return c('sc', 'social_settle', id=r)

    fulfill('care-v1', 'care-grant')
    p = c('pc', 'social_activity_fixture', id='activity1', program='rewards-v1',
          member='member-a', eligibility='rewards-v1-eligible', activity='EDUCATION',
          points=60, issued_at=now.isoformat())
    c('sc', 'social_earn', envelope=p)
    fulfill('rewards-v1', None)
    (Path(DB_PATH)).parent.joinpath('demo-credentials.json').write_text(
        json.dumps(creds, indent=2), encoding='utf-8')

if _needs_seed:
    _seed_demo()

@app.middleware('http')
async def local_guard(req, call_next):
    if not SERVE_ALL:
        host_ok = req.url.hostname in ('localhost', '127.0.0.1')
        origin = req.headers.get('origin')
        origin_ok = origin in (None, 'http://localhost:8080', 'http://127.0.0.1:8080',
                               'http://localhost:8000', 'http://127.0.0.1:8000')
        if not (host_ok and origin_ok):
            return JSONResponse({'error': 'local only — set LOOI_SERVE_ALL=1 behind a trusted proxy'}, 403)
    r = await call_next(req)
    r.headers['Cache-Control'] = 'no-store'
    return r

@app.get('/')
def home():
    return FileResponse(WWW / 'index.html')

@app.get('/manifest.webmanifest')
def manifest():
    return FileResponse(WWW / 'manifest.webmanifest', media_type='application/manifest+json')

@app.get('/sw.js')
def sw():
    return FileResponse(WWW / 'sw.js', media_type='application/javascript')

@app.get('/app.js')
def appjs():
    return FileResponse(WWW / 'app.js', media_type='application/javascript')

@app.post('/login')
def login(p: dict):
    try:
        return {'token': engine.login(p['id'], p['password'])}
    except (ValueError, KeyError, TypeError):
        raise HTTPException(403, 'denied')

@app.post('/api/{action}')
def action(action: str, req: Request, p: dict):
    try:
        return engine.call(req.headers.get('authorization', '').removeprefix('Bearer '), action, p)
    except (ValueError, KeyError, TypeError, OverflowError) as ex:
        raise HTTPException(400, str(ex) or 'invalid or denied')
    except OverflowError:
        raise HTTPException(400, 'invalid or denied')
    except Exception:
        raise HTTPException(400, 'invalid or denied')

app.mount('/icons', StaticFiles(directory=WWW / 'icons'), name='icons')
app.mount('/static', StaticFiles(directory=WWW), name='static')

if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='0.0.0.0' if SERVE_ALL else '127.0.0.1', port=8000)
