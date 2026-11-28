import os,sqlite3
from fastapi import FastAPI,Request,HTTPException
from fastapi.responses import FileResponse,JSONResponse
from pathlib import Path
from checkout23 import SecureCheckout
app=FastAPI(title='ACE Merchant Build 02.3 — SYNTHETIC ONLY'); e=SecureCheckout(os.getenv('LOOI_TRUST_DB','looi023.sqlite3'))
@app.middleware('http')
async def local(req,call_next):
 if req.url.hostname not in ('localhost','127.0.0.1','testserver') or req.headers.get('origin') not in (None,'http://localhost:8000','http://127.0.0.1:8000'):return JSONResponse({'error':'local only'},403)
 r=await call_next(req);r.headers['Cache-Control']='no-store';return r
@app.get('/')
def home():return FileResponse(Path(__file__).with_name('checkout23.html'))
@app.post('/login')
def login(p:dict):
 try:return {'token':e.login(p['id'],p['password'])}
 except (ValueError,KeyError,TypeError):raise HTTPException(403,'denied')
@app.post('/api/{action}')
def action(action:str,req:Request,p:dict):
 try:return e.call(req.headers.get('authorization','').removeprefix('Bearer '),action,p)
 except (ValueError,KeyError,TypeError,sqlite3.IntegrityError,OverflowError):raise HTTPException(400,'invalid or denied')
 except sqlite3.Error:raise HTTPException(503,'database unavailable')
