import os,secrets,sqlite3
from fastapi import FastAPI,Request,HTTPException
from fastapi.responses import FileResponse,JSONResponse
from pathlib import Path
from dual import Engine,ACTORS
app=FastAPI(title='ACE Merchant / Looi Merchant — synthetic policy lab');e=Engine(os.getenv('LOOI_DB','looi021.sqlite3'));tokens={k:secrets.token_urlsafe(32) for k in ACTORS}
@app.middleware('http')
async def local(req,call_next):
 if req.url.hostname not in ('localhost','127.0.0.1','testserver') or req.headers.get('origin') not in (None,'http://localhost:8000','http://127.0.0.1:8000'):return JSONResponse({'error':'local only'},403)
 r=await call_next(req);r.headers['Cache-Control']='no-store';return r
@app.get('/')
def home():return FileResponse(Path(__file__).with_name('index.html'))
@app.get('/demo/accounts')
def accounts():return tokens

def actor(req):
 for k,v in tokens.items():
  if secrets.compare_digest(req.headers.get('authorization',''),'Bearer '+v):return k
 raise HTTPException(403,'denied')
@app.get('/api/vouchers')
def view(req:Request):return e.view(actor(req))
@app.post('/api/{action}')
def action(action:str,req:Request,p:dict):
 a=actor(req);f={'propose':e.propose,'approve':e.approve,'issue':e.issue,'cap_propose':e.cap_propose,'cap_approve':e.cap_approve,'fixture':e.fixture,'reserve':e.reserve,'member_confirm':e.member_confirm,'confirm':e.confirm,'cancel':e.cancel,'refund':e.refund}.get(action)
 if not f:raise HTTPException(404,'unsupported')
 try:return f(a,p)
 except (ValueError,KeyError,TypeError,sqlite3.IntegrityError):raise HTTPException(400,'invalid or denied')
 except sqlite3.Error:raise HTTPException(503,'database unavailable')
