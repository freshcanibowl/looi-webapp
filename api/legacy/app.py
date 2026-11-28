import os,secrets,sqlite3
from pathlib import Path
from fastapi import FastAPI,Request,HTTPException
from fastapi.responses import FileResponse,JSONResponse
from engine import Engine
app=FastAPI(); engine=Engine(os.getenv('LOOI_DB','looi_demo.sqlite3'))
roles={n:('merchant' if n.startswith('merchant') else 'member',secrets.token_urlsafe(24)) for n in ['merchant-a','merchant-b','member-a','member-b']}
@app.middleware('http')
async def local(req,call_next):
    if req.url.hostname not in ('localhost','127.0.0.1','testserver') or req.headers.get('origin') not in (None,'http://127.0.0.1:8000','http://localhost:8000'):return JSONResponse({'error':'local only'},403)
    r=await call_next(req);r.headers['Cache-Control']='no-store';return r
@app.get('/')
def home():return FileResponse(Path(__file__).with_name('index.html'))
@app.get('/demo/accounts')
def accounts():return {n:{'role':r,'token':t} for n,(r,t) in roles.items()}
def auth(req,role=None):
    token=req.headers.get('authorization',''); matches=[(n,r) for n,(r,t) in roles.items() if secrets.compare_digest(token,'Bearer '+t)]
    if not matches or (role and matches[0][1]!=role):raise HTTPException(403,'denied')
    return matches[0]
@app.get('/api/vouchers')
def vouchers(req:Request):return engine.list(*auth(req))
@app.get('/api/inspect')
def inspect(req:Request):return engine.inspect(auth(req,'merchant')[0])
@app.post('/api/{action}')
def action(action:str,req:Request,p:dict):
    actor=auth(req,'merchant')[0];f={'campaign':engine.create,'issue':engine.issue,'redeem':engine.redeem,'refund':engine.refund}.get(action)
    if not f:raise HTTPException(404,'unsupported')
    try:return f(actor,req.headers.get('idempotency-key'),p)
    except (ValueError,KeyError,TypeError,sqlite3.IntegrityError):raise HTTPException(400,'invalid or denied operation')
    except sqlite3.Error:raise HTTPException(503,'database unavailable')
