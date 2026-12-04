import io,json
from datetime import datetime,timezone
from pathlib import Path
from xml.sax.saxutils import escape
from .service import usage
from .schema import AREAS

def report(s):
    return {**s,'generated_at':datetime.now(timezone.utc).isoformat(),'total_usage':usage([c for r in s['runs'] for c in r['calls']])}
def text_report(s):
    r=report(s);plan=s.get('plan');lines=['RELIEFOPS AI | Relief operation and audit','Generated '+r['generated_at'],'Plan status: '+str((plan or {}).get('status','not generated'))]
    if plan:
        lines+=['PLAN',json.dumps(plan,ensure_ascii=False,indent=2)]
    lines+=['ORIGINAL INPUTS',json.dumps(s.get('inputs',[]),ensure_ascii=False,indent=2),'MESSAGES AND DECISIONS',json.dumps(s['messages'],ensure_ascii=False,indent=2),'FULL MODEL TRACE']
    for run in s['runs']:
        lines += [f'RUN {run["id"]} ({run["type"]}) {run["status"]} | {run["duration_seconds"]} s']
        for c in run['calls']:
            lines += [f'CALL {c["number"]} | {c["model"]} | {c["area"]}','INPUT:',json.dumps(c['input'],ensure_ascii=False,indent=2),'OUTPUT:',json.dumps(c['output'],ensure_ascii=False,indent=2),'USAGE (provider-reported): '+json.dumps(c['usage']),'ERROR: '+str(c.get('error'))]
        lines+=['DECISIONS:',json.dumps(run['decisions'],ensure_ascii=False,indent=2),'RUN TOKEN TOTAL: '+json.dumps(run['usage'])]
    lines+=['OVERALL REPORTED TOKEN TOTAL: '+json.dumps(r['total_usage'])]
    return '\n'.join(lines)+'\n'
def pdf_report(s):
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
    from reportlab.lib.enums import TA_LEFT
    from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,PageBreak
    from reportlab.lib.pagesizes import A4
    styles=getSampleStyleSheet();styles.add(ParagraphStyle(name='SmallReport',fontName='Helvetica',fontSize=8,leading=11,spaceAfter=4,wordWrap='CJK'))
    b=io.BytesIO();doc=SimpleDocTemplate(b,pagesize=A4,rightMargin=40,leftMargin=40,topMargin=48,bottomMargin=48);story=[]
    def p(t,sty='BodyText'):story.append(Paragraph(escape(str(t)).replace('\n','<br/>'),styles[sty]))
    p('ReliefOps AI','Title');p('Flood relief operation | Plan and audit report','Heading2');p('Generated '+datetime.now(timezone.utc).isoformat());plan=s.get('plan') or {};p('Status: '+plan.get('status','not generated'));p('Operation dates: '+', '.join(plan.get('days',[])));p('Executive summary','Heading1')
    for k,v in plan.get('summary',{}).items():p(f'{k.replace("_"," ").title()}: {v}')
    for area in AREAS:
        p(area.title(),'Heading1')
        for row in plan.get('areas',{}).get(area,[]):p(' | '.join(f'{k}: {v}' for k,v in row.items()),'SmallReport')
    p('Validation and unmet requirements','Heading1')
    for x in plan.get('issues',[]):p(x,'SmallReport')
    for x in plan.get('constraint_results',[]):p(x,'SmallReport')
    p('Messages and source decisions','Heading1')
    for m in s['messages']:p(f'{m["id"]} | {m["status"]} | {m["raw"]}','SmallReport');p(m['decisions'],'SmallReport')
    story.append(PageBreak());p('Model trace appendix','Heading1')
    # Wrap lengthy JSON into short independently splittable paragraphs.
    for run in s['runs']:
        p(f'Run {run["id"]} | {run["type"]} | {run["status"]} | {run["duration_seconds"]} sec','Heading2');p(run['usage'],'SmallReport')
        for c in run['calls']:
            p(f'Call {c["number"]} | {c["model"]} | {c["area"]}','Heading3');p(c.get('usage'),'SmallReport')
            for key in ('input','output','error'):
                p(key.title(),'Heading4');content=json.dumps(c.get(key),ensure_ascii=False,indent=2)
                for line in content.splitlines():
                    for i in range(0,max(1,len(line)),600):p(line[i:i+600],'SmallReport')
    p('Overall reported usage: '+json.dumps(report(s)['total_usage']));
    def footer(canvas,doc):
        canvas.setFont('Helvetica',8);canvas.setFillColor(colors.HexColor('#64748b'));canvas.drawString(40,25,'ReliefOps AI | Operational report');canvas.drawRightString(A4[0]-40,25,str(doc.page))
    doc.build(story,onFirstPage=footer,onLaterPages=footer);return b.getvalue()
def save_reports(s,directory):
    path=Path(directory);path.mkdir(parents=True,exist_ok=True);base=path/f'reliefops-v{(s.get("plan") or {}).get("version",0)}-run{s["runs"][-1]["id"]}'
    base.with_suffix('.json').write_text(json.dumps(report(s),ensure_ascii=False,indent=2),encoding='utf-8');base.with_suffix('.txt').write_text(text_report(s),encoding='utf-8');return base
