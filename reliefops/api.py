from fastapi import FastAPI,HTTPException,Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from pathlib import Path
from uuid import UUID
from starlette.concurrency import run_in_threadpool
import json,sqlite3,os
from .service import Service
from .reports import report,text_report,pdf_report,save_reports
app=FastAPI(title='ReliefOps AI',version='0.1.0')
app.add_middleware(CORSMiddleware,allow_origins=['http://localhost:5173','http://127.0.0.1:5173'],allow_methods=['GET','POST'],allow_headers=['Content-Type'])
def state():return Service().snapshot()
@app.get('/api/health')
def health():return {'status':'ok','model':'openai/gpt-oss-120b','key_configured':bool(os.getenv('GROQ_API_KEY')),'chat_sessions':True}
@app.get('/api/state')
def get_state():return state()
@app.post('/api/messages')
async def ingest(request:Request,chat_id:UUID|None=None):
    try:
        content_type=request.headers.get('content-type','')
        if 'multipart/form-data' in content_type:
            form=await request.form();file=form.get('file');raw=(await file.read(300001)).decode('utf-8-sig') if file else str(form.get('text',''))
        elif 'application/json' in content_type:raw=(await request.json()).get('text','')
        else:raw=(await request.body()).decode('utf-8-sig')
        if not isinstance(raw,str):raise ValueError('Expected text')
        chat={'chat_id':chat_id.hex} if chat_id else {}
        s=await run_in_threadpool(Service().ingest,raw,**chat)
        await run_in_threadpool(save_reports,s,os.getenv('RELIEFOPS_OUTPUT','data/reports'))
        return s
    except (ValueError,UnicodeError) as e:raise HTTPException(400,str(e))
    except sqlite3.OperationalError as e:raise HTTPException(409,'Another operation is processing; retry after it finishes') from e
@app.get('/api/plan')
def plan():return state()['plan']
@app.get('/api/plan/{area}')
def area(area:str):
    p=state()['plan'] or {};a=p.get('areas',{})
    if area not in a:raise HTTPException(404,'Area has no plan')
    return a[area]
@app.get('/api/plans/history')
def history():return state()['history']
@app.get('/api/messages')
def messages():return state()['messages']
@app.get('/api/trace')
def trace():return state()['runs']
@app.get('/api/changes')
def changes():
    s=state();return {'changes':s['changes'],'affected':s['affected']}
@app.get('/api/runs/{id}')
def run(id:int):
    for r in state()['runs']:
        if r['id']==id:return r
    raise HTTPException(404,'Run not found')
@app.get('/api/export')
def export(format:str='txt'):
    s=state();v=(s.get('plan') or {}).get('version',0)
    if format=='pdf':body=pdf_report(s);mime='application/pdf'
    elif format=='json':body=json.dumps(report(s),ensure_ascii=False,indent=2);mime='application/json'
    elif format=='txt':body=text_report(s);mime='text/plain; charset=utf-8'
    else:raise HTTPException(400,'Use pdf, json or txt')
    return Response(body,media_type=mime,headers={'Content-Disposition':f'attachment; filename="reliefops-v{v}.{format}"'})
DIST=Path(__file__).resolve().parents[1]/'frontend'/'dist'
if DIST.exists():app.mount('/',StaticFiles(directory=DIST,html=True),name='frontend')
