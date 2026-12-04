import React,{useEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {LayoutDashboard,Tent,Utensils,Truck,HeartPulse,Wallet,Users,MessagesSquare,Activity,FileDown,Upload,PanelRightOpen,PanelRightClose,Sun,Moon,Menu,X,Send,ShieldCheck,AlertTriangle,Clock3,ChevronRight,ChevronDown,RefreshCw,FileText,CheckCircle2,Search,ArrowUpRight,Database,Radio,Info,MapPin,Package,ExternalLink} from 'lucide-react';
import {ResponsiveContainer,BarChart,Bar,CartesianGrid,XAxis,YAxis,Tooltip,Legend} from 'recharts';
import {MessageSquarePlus} from 'lucide-react';
import {Card,Button,Badge,cn} from './components/ui/primitives';
import './style.css';
const NAV=[['overview','Overview',LayoutDashboard],['shelter','Shelter',Tent],['food','Food & rations',Utensils],['transport','Transport',Truck],['medical','Medical',HeartPulse],['budget','Budget',Wallet],['shifts','Volunteer shifts',Users],['messages','Messages',MessagesSquare],['trace','AI trace',Activity],['reports','Reports',FileDown]];
const DESC={overview:'Monitor the relief operation, resource allocation and current constraints.',shelter:'Camp capacity, family allocation and separate protected sections.',food:'Five-day ration demand, allocation, cost and shortages.',transport:'Vehicle assignments, payloads, access restrictions and cold-chain checks.',medical:'Medicine allocation and doctor coverage for each day.',budget:'Restricted donor pools, spending and release schedules.',shifts:'Daily volunteer assignments and doctor coverage.',messages:'Original source messages and the decisions made on each claim.',trace:'Actual model requests, responses, token counts and decision audit.',reports:'Download the plan, source evidence and full trace.'};
const fmt=(x)=>x===null||x===undefined?'Unknown':typeof x==='number'?new Intl.NumberFormat('en-PK',{maximumFractionDigits:3}).format(x):Array.isArray(x)?x.map(v=>typeof v==='object'?JSON.stringify(v):v).join(', '):typeof x==='boolean'?(x?'Yes':'No'):typeof x==='object'?JSON.stringify(x):String(x);
const title=s=>s.replaceAll('_',' ').replace(/^./,c=>c.toUpperCase());
const areaName=area=>NAV.find(([id])=>id===area)?.[1]||title(area);
const fieldLabels={
  ration_price_per_kg:'Ration price',ration_kg_per_family_day:'Daily ration per family',ration_demand_kg:'Rations required',
  ration_allocated_kg:'Rations allocated',food_required_cost:'Cost to meet ration demand',people_per_family:'People per family',
  families:'Displaced families',people:'People',population:'Reported population',amount:'Donor commitment',
  capacity:'Camp capacity',capacity_kg:'Vehicle payload limit',food_stock_kg:'Ration stock',volunteer_count:'Volunteer count',
  medicine_requires_power:'Powered cold chain required',delivery_free:'Free delivery',cost_per_trip:'Cost per trip',
  food_delivery_blocked_days:'Food delivery blackout dates',available_days:'Available dates',spent:'Planned spend',
};
const fieldLabel=field=>fieldLabels[field]||title(field);
const dateFormat=new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'long',timeZone:'UTC'});
function displayDay(value){
  if(typeof value!=='string'||!/^\d{2}-\d{2}$|^\d{4}-\d{2}-\d{2}$/.test(value))return fmt(value);
  const short=value.length===5, date=new Date((short?'2000-':'')+value+'T00:00:00Z');
  return Number.isNaN(+date)?value:dateFormat.format(date)+(short?' (year unspecified)':' '+date.getUTCFullYear());
}
function fieldValue(field,value){
  if(value==null)return fmt(value);
  if(['start_date','end_date'].includes(field))return displayDay(value);
  if(['available_days','food_delivery_blocked_days'].includes(field)&&Array.isArray(value))return value.map(displayDay).join(', ')||'None';
  if(field==='allowed_areas'&&Array.isArray(value))return value.map(areaName).join(', ');
  if(field==='releases'&&Array.isArray(value))return value.map(r=>`PKR ${fmt(r.amount)} on ${displayDay(r.date)}`).join(', ')||'None';
  if(field==='ration_price_per_kg')return `PKR ${fmt(value)}/kg`;
  if(field.endsWith('_cost')||field.startsWith('funds_')||['amount','total_funds','spent','cost_per_trip','bedding_cost_per_family','medicine_cost_per_person'].includes(field))return 'PKR '+fmt(value);
  if(field.endsWith('_kg')||field==='ration_kg_per_family_day')return fmt(value)+' kg';
  return fmt(value);
}
function decisionText(decision){
  if(!decision)return '';
  const legacy=decision.reason?.match(/^Updated (\w+) from |^Registered [^\s=]+\.(\w+) = /);
  const field=decision.field||legacy?.[1]||legacy?.[2];
  if(decision.status!=='accepted'||!field||!Object.hasOwn(decision,'after'))return decision.reason;
  const subject=decision.entity&&!decision.entity.startsWith('operation:')?` for ${decision.entity.split(':').slice(1).join(':')}`:'';
  const label=fieldLabel(field)+subject;
  const after=fieldValue(field,decision.after);
  const sentence=Object.hasOwn(decision,'before')
    ? `${label} changed from ${fieldValue(field,decision.before)} to ${after}.`
    : `${label} recorded as ${after}.`;
  return sentence+(decision.effective_from?` Effective ${displayDay(decision.effective_from)}.`:'');
}
function nextInputs(issues=[]){
  const prompts=[
    [/operation dates not established/i,'Share the start and end dates of the five-day operation.'],
    [/missing families|population cannot be calculated/i,'Share the number of displaced families and either their average family size or a confirmed total headcount.'],
    [/no camps established|camp.*capacity missing/i,'Share the camp names and the maximum number of people each can shelter.'],
    [/no donor funds|availability or release dates|allowed purposes|commitment amount/i,'Share each donor’s confirmed amount, what it can pay for, and when funds are available.'],
    [/daily ration quantity/i,'Share the daily ration allowance in kilograms per family.'],
    [/price missing.*purchasing/i,'Share the ration price per kilogram and when it applies.'],
    [/bedding price missing/i,'Share the bedding cost per family.'],
    [/medicine.*(?:price|cost|weight)|doctor.*(?:unknown|missing)/i,'Share the medicine cost and weight, and the doctor’s hours and dates.'],
    [/vehicle|cold chain/i,'Share the available vehicles, their payload limits, and any route or cold-chain restrictions.'],
    [/volunteer|staff|shift/i,'Share volunteer availability, work-hour limits, and the staffing needed per shift.'],
  ];
  const unknown=issues.filter(issue=>issue.kind==='unknown');
  return prompts.filter(([pattern])=>unknown.some(issue=>pattern.test(issue.reason))).map(([,prompt])=>prompt);
}
const statusText={valid:'Validated plan',processing:'Processing',needs_review:'Needs review',infeasible_or_violations:'Constraints unmet',failed:'Processing failed',no_plan_change:'No plan change',partially_accepted:'Partially accepted',accepted:'Accepted',rejected:'Rejected',stale:'Stale',irrelevant:'Irrelevant',duplicate:'Duplicate'};
function Status({value}){let v=value||'not_started';return <Badge className={cn('status-pill',['valid','accepted'].includes(v)?'status-good':['failed','rejected','infeasible_or_violations'].includes(v)?'status-bad':['needs_review','partially_accepted'].includes(v)?'status-warn':'status-neutral')}><span className="status-dot" aria-hidden="true"/>{statusText[v]||title(v)}</Badge>}
async function api(path,opts){const r=await fetch('/api/'+path,opts);if(!r.ok){let detail;try{detail=(await r.json()).detail}catch{}throw new Error(detail||`Request failed (${r.status})`)}return r.json()}
function Metric({label,value,sub,icon:Icon}){return <Card className="metric"><div className="metric-head"><span>{label}</span>{Icon&&<span className="metric-icon"><Icon size={17}/></span>}</div><strong className={value==null?'metric-unknown':undefined}>{fmt(value)}</strong><small>{sub}</small></Card>}
function Empty({text='No records yet.'}){return <div className="empty-small"><FileText size={23}/><span>{text}</span></div>}
function Table({rows=[],columns,label='Records'}){
  const [q,setQ]=useState('');
  const cols=columns||Array.from(new Set(rows.flatMap(Object.keys)));
  const filtered=rows.filter(row=>JSON.stringify(row).toLowerCase().includes(q.toLowerCase()));
  return <Card className="table-card">
    <div className="table-head">
      <span className="text-sm font-semibold">{rows.length} {rows.length===1?'record':'records'}</span>
      <label className="search">
        <Search size={15} aria-hidden="true"/>
        <input aria-label={'Search '+label.toLowerCase()} placeholder="Search records" value={q} onChange={e=>setQ(e.target.value)}/>
      </label>
    </div>
    {!filtered.length?<Empty text={rows.length?'No matching records.':'No records yet.'}/>:<div className="table-scroll" tabIndex={0} role="region" aria-label={label+' table'}>
      <table>
        <thead><tr>{cols.map(c=><th key={c} scope="col">{title(c)}</th>)}</tr></thead>
        <tbody>{filtered.map((row,i)=><tr key={i}>{cols.map(c=><td key={c}>{fmt(row[c])}</td>)}</tr>)}</tbody>
      </table>
    </div>}
  </Card>;
}
function Issues({issues=[],validated=false}){
  if(!issues.length){
    return validated
      ? <Card className="success-block"><ShieldCheck size={20}/><div><b>All implemented checks passed</b><p>No outstanding validation issues were recorded.</p></div></Card>
      : <Card><Empty text="No validation result is available for this view."/></Card>;
  }
  return <Card className="issues"><h3><AlertTriangle size={18}/> Validation & unmet requirements <Badge className="status-warn">{issues.length}</Badge></h3><IssueList issues={issues}/></Card>
}

function IssueList({issues}){
  return <div className="issue-list">{issues.map((x,i)=><div key={i}><Badge className={x.kind==='unknown'?'status-warn':'status-bad'}>{x.kind==='unknown'?'Unknown':'Unmet'}</Badge><span><b>{title(x.area)}</b> · {x.reason}</span></div>)}</div>;
}
function OverviewStatus({plan}){
  const urgent=plan.issues.filter(issue=>issue.kind==='violation');
  const ranked=urgent.length?urgent:plan.issues;
  const highlights=[];
  for(const issue of ranked){
    if(highlights.some(item=>item.area===issue.area))continue;
    highlights.push(issue);
    if(highlights.length===3)break;
  }
  const missing=nextInputs(plan.issues);
  return <Card className="plan-overview">
    <div className="plan-overview-header">
      <h2>Plan status</h2>
      <Status value={plan.status}/>
    </div>
    {highlights.length>0?<div className="plan-priority">
      <h3>{urgent.length?'Urgent issues':'Missing information'}</h3>
      <ul>{highlights.map(issue=><li key={issue.area}><strong>{title(issue.area)}</strong> {issue.reason}</li>)}</ul>
      <a className="text-link" href="#plan-checks">View all {plan.issues.length} {plan.issues.length===1?'issue':'issues'} <ChevronRight size={13}/></a>
    </div>:<p className="muted-text">No outstanding issues were recorded.</p>}
    {missing.length>0&&<div className="plan-priority">
      <h3>What to send next</h3>
      <ul>{missing.slice(0,3).map(prompt=><li key={prompt}>{prompt}</li>)}</ul>
    </div>}
  </Card>;
}

function Overview({s}){const p=s.plan,t=p.summary;const food=p.areas.food.reduce((a,r)=>{const v=a[r.day]||{day:r.day,demand:0,allocated:0};v.demand+=r.demand_kg;v.allocated+=r.allocated_kg;a[r.day]=v;return a},{});return <><OverviewStatus plan={p}/><div className="metric-grid"><Metric label="Displaced families" value={t.families} sub="Resolved source count" icon={Users}/><Metric label="People" value={t.people} sub="Reported / estimated population" icon={HeartPulse}/><Metric label="Relief camps" value={t.camps} sub="From active messages" icon={Tent}/><Metric label="Rations required" value={t.ration_demand_kg} sub="Kilograms across five days" icon={Package}/></div><div className="overview-grid"><Card className="panel"><div className="panel-heading"><div><h3>Camp occupancy</h3><p>Allocated people versus available capacity</p></div><Tent size={20}/></div>{p.areas.shelter.length?p.areas.shelter.map(r=><div key={r.camp} className="occupancy"><div><b>{r.name||r.camp}</b><span>{fmt(r.people)} / {fmt(r.capacity)}</span></div><div className="progress"><span style={{width:`${r.capacity?Math.min(100,r.people/r.capacity*100):0}%`}}/></div><small>{fmt(r.remaining_capacity)} spaces available · {fmt(r.women_children)} women / children</small></div>):<Empty/>}</Card><Card className="panel"><div className="panel-heading"><div><h3>Daily food allocation</h3><p>Demand versus planned supply · kg</p></div><Utensils size={20}/></div><div className="chart">{Object.values(food).length?<ResponsiveContainer width="100%" height="100%"><BarChart data={Object.values(food)}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="hsl(var(--border))"/><XAxis dataKey="day" tick={{fontSize:11,fill:'hsl(var(--muted-foreground))'}}/><YAxis tick={{fontSize:11,fill:'hsl(var(--muted-foreground))'}} width={34}/><Tooltip contentStyle={{background:'hsl(var(--card))',border:'1px solid hsl(var(--border))',borderRadius:10,color:'hsl(var(--foreground))'}}/><Legend wrapperStyle={{fontSize:12}}/><Bar dataKey="demand" fill="#a0b7b0" radius={[4,4,0,0]}/><Bar dataKey="allocated" fill="#087f70" radius={[4,4,0,0]}/></BarChart></ResponsiveContainer>:<Empty/>}</div></Card></div><div className="metric-grid secondary"><Metric label="Funds committed (PKR)" value={t.total_funds} icon={Wallet}/><Metric label="Funds released (PKR)" value={t.funds_released} sub="By the end of the operation" icon={Wallet}/><Metric label="Planned spend (PKR)" value={t.spent} icon={Wallet}/><Metric label="Transport trips" value={t.transport_trips} icon={Truck}/><Metric label="Volunteers" value={t.volunteers} icon={Users}/></div><section id="plan-checks" tabIndex={-1} aria-label="Plan validation"><Issues issues={p.issues} validated={p.status==='valid'}/><ConstraintChecks checks={p.constraint_results}/></section><Card className="panel"><h3>Recent messages</h3>{s.messages.slice(-5).reverse().map(m=><div className="recent" key={m.id}><div><b>{m.sender||'Unknown sender'} · #{m.id}</b><p>{m.raw}</p></div><Status value={m.status}/></div>)}</Card></>}

function ConstraintChecks({checks=[]}){
  if(!checks.length)return null;
  const outcomes={passed:'Enforced',failed:'Violated',unknown:'Unverified'};
  const rows=checks.map(check=>({rule:check.rule,source:check.source,outcome:outcomes[check.status]||check.status,reason:check.reason,evidence:check.evidence}));
  return <details className="panel"><summary>Rule checks ({checks.length})</summary><Table rows={rows} label="Rule checks"/></details>;
}
const areaCols={shelter:['name','capacity','people','families','women_children','other_people','separate_section','remaining_capacity'],food:['day','camp','families','demand_kg','allocated_kg','shortfall_kg','price','cost'],transport:['day','camp','vehicle','type','cargo','load_kg','capacity_kg','cost','generator','cold_box','route','start_time','end_time'],medical:['day','camp','people','packs','cost','doctor','doctor_start','doctor_end','doctor_availability','powered_cold_chain_required'],budget:['day','fund','area','spent','released','balance','committed','allowed_areas'],shifts:['day','camp','shift','start','end','staff','required','volunteers','doctor_start','doctor_end','doctor_availability','shortfall']};
const areaInputHelp={
  shelter:'Add the family count, camp capacities, and any separate shelter requirements.',
  food:'Add the daily ration, supplier pricing, and available food funds.',
  transport:'Add vehicles, load limits, routes, and any required equipment.',
  medical:'Add medicine requirements and doctor availability.',
  budget:'Add donor amounts, spending restrictions, and fund release dates.',
  shifts:'Add volunteer availability, operating hours, and staffing requirements.',
};

function AreaEmpty({area,issues=[]}){
  return <Card className="panel area-empty">
    <h2>No planning records yet</h2>
    <p>{areaInputHelp[area]}</p>
    {issues.length>0&&<IssueList issues={issues}/>}
  </Card>;
}

function Area({s,area}){
  const plan=s.plan;
  const rows=plan.areas[area]||[];
  const hours=area==='shifts'?plan.areas.volunteer_hours:[];
  const facts=plan.facts.filter(f=>f.area===area&&f.status==='active');
  const rules=plan.rules.filter(r=>r.area===area);
  const issues=plan.issues.filter(i=>i.area===area||i.area==='rules');
  return <>
    {area==='food'&&plan.summary.food_required_cost!=null&&plan.summary.food_required_cost!==plan.summary.food_cost&&<Card className="panel area-empty">
      <h2>Full ration demand costs PKR {fmt(plan.summary.food_required_cost)}</h2>
      <p>PKR {fmt(plan.summary.food_cost)} is allocated in the current plan.</p>
    </Card>}
    {rows.length>0
      ? <><Table key={area} rows={rows} columns={areaCols[area]} label={NAV.find(n=>n[0]===area)[1]}/><Issues issues={issues} validated={plan.status==='valid'}/></>
      : <AreaEmpty area={area} issues={issues}/>}
    {hours.length>0&&<><h3 className="section-title">Volunteer daily hours</h3><Table rows={hours} label="Volunteer hours"/></>}
    {(facts.length>0||rules.length>0)&&<h3 className="section-title">Source facts & constraints</h3>}
    {facts.length>0&&<Table rows={facts} columns={['id','entity','field','value','evidence','message_id']} label="Source facts"/>}
    {rules.length>0&&<Table rows={rules} columns={['id','value','evidence','message_id']} label="Constraints"/>}
  </>;
}
function MessageList({messages}){const [filter,setFilter]=useState('all'),[q,setQ]=useState('');return <><div className="filters"><label className="search"><Search size={16}/><input value={q} onChange={e=>setQ(e.target.value)} placeholder="Search original messages"/></label><select value={filter} onChange={e=>setFilter(e.target.value)} aria-label="Message status"><option value="all">All statuses</option>{[...new Set(messages.map(m=>m.status))].map(v=><option key={v}>{v}</option>)}</select></div>{messages.filter(m=>(filter==='all'||m.status===filter)&&JSON.stringify(m).toLowerCase().includes(q.toLowerCase())).slice().reverse().map(m=><Card key={m.id} className="message-card"><div className="message-meta"><div><b>{m.sender||'Unknown sender'} · #{m.id}</b><p>{m.date?displayDay(m.date):'Date not provided'}</p></div><Status value={m.status}/></div><pre className="raw">{m.raw}</pre><details><summary>Claim decisions ({m.decisions.length})</summary>{m.decisions.map((d,i)=><div className="decision" key={i}><Status value={d.status}/><p>{decisionText(d)}</p>{d.evidence&&<small>Source: {d.evidence}</small>}</div>)}</details></Card>)}{!messages.length&&<Empty text="Upload the first message pack to begin."/>}</>}
function Trace({runs}){const total=runs.reduce((n,r)=>n+(r.usage?.total_tokens||0),0),missing=runs.reduce((n,r)=>n+(r.usage?.unreported_calls||0),0);return <><div className="metric-grid"><Metric label="Model calls" value={runs.reduce((n,r)=>n+r.calls.length,0)} icon={Activity}/><Metric label="Reported tokens" value={total} sub={missing?`${missing} calls missing usage`:'Actual provider usage'} icon={Database}/><Metric label="Runs" value={runs.length} icon={Radio}/><Metric label="Last duration (s)" value={runs.at(-1)?.duration_seconds} icon={Clock3}/></div>{runs.slice().reverse().map(r=><Card className="trace-card" key={r.id}><div className="message-meta"><div><h3>Run #{r.id} · {title(r.type)}</h3><p>{r.duration_seconds}s · {r.calls.length} calls · {fmt(r.usage?.total_tokens)} reported tokens {r.usage?.unreported_calls?'(partial)':''}</p></div><Status value={r.status}/></div><p className="muted-text"><b>Plan sections changed</b> · {r.affected.map(areaName).join(', ')||'None'}</p>{r.calls.map(c=><details key={c.number} className="call"><summary><span>Call {c.number} · {c.area} · {c.model}</span><span>{c.usage?`${fmt(c.usage.total_tokens)} tokens`:'Usage unavailable'}</span></summary><div className="call-body"><p>Input: {fmt(c.usage?.prompt_tokens)} · Output: {fmt(c.usage?.completion_tokens)} · Duration: {fmt(c.duration_seconds)}s</p>{c.error&&<p className="error">{c.error}</p>}<h4>Actual input</h4><pre>{JSON.stringify(c.input,null,2)}</pre><h4>Actual output</h4><pre>{JSON.stringify(c.output,null,2)}</pre></div></details>)}<details><summary>Deterministic decisions and errors</summary><pre>{JSON.stringify(r.decisions,null,2)}</pre></details></Card>)}</>}
function Reports({s}){return <><Card className="panel"><h3>Export complete report</h3><p className="muted-text">No additional AI calls. Includes plan, messages, decisions and complete trace.</p><div className="report-grid">{[['pdf','PDF report','Printable operation report'],['json','JSON data','Machine-readable complete state'],['txt','TXT trace','Judging submission · all model calls']].map(([f,n,d])=><a key={f} href={'/api/export?format='+f} className="report-link"><FileDown size={24}/><div><b>{n}</b><small>{d}</small></div><ArrowUpRight size={16}/></a>)}</div></Card><h3 className="section-title">Plan version history</h3><Table rows={s.history.map(p=>({version:p.version,parent_version:p.parent_version,status:p.status,generated_at:p.generated_at,issues:p.issues.length}))}/>{s.last_valid&&s.last_valid.version!==s.plan?.version&&<Card className="panel"><h3>Historical last valid plan</h3><p>Version {s.last_valid.version} is outdated under current facts. Do not treat it as current.</p><details><summary>View snapshot</summary><pre>{JSON.stringify(s.last_valid,null,2)}</pre></details></Card>}</>}
const attentionStatuses=['failed','rejected','needs_review','partially_accepted'];

function LatestInput({submission,latest,messages,plan,elapsed}){
  let result;
  if(submission){
    result=submission.error
      ? <><Status value="failed"/><p>{submission.error}</p></>
      : <><span className="input-progress"><RefreshCw className="animate-spin" size={14} aria-hidden="true"/><Status value="processing"/></span><span className="input-elapsed" aria-hidden="true">{elapsed}s</span></>;
  }else if(latest){
    const message=messages.find(m=>attentionStatuses.includes(m.status))||messages[0];
    const decisions=message?.decisions||[];
    const decision=decisions.find(d=>attentionStatuses.includes(d.status))
      ||decisions.find(d=>d.status==='accepted'&&Object.hasOwn(d,'before'))
      ||decisions[0];
    const status=message?.status||latest.status;
    const reason=decisionText(decision)||latest.decisions[0]?.reason;
    result=<><Status value={status}/>{reason&&<p>{reason}</p>}</>;
  }
  const prompt=nextInputs(plan?.issues)[0];
  return <div className="latest-input" role="status" aria-live="polite">
    {result&&<div className="latest-input-result"><h4>Latest message</h4>{result}</div>}
    {plan&&<div className="latest-input-result"><h4>Plan status</h4><Status value={plan.status}/>{prompt&&<p>{prompt}</p>}</div>}
  </div>;
}

function MessageText({text}){
  const preview=text.split('\n').slice(0,4).join('\n').slice(0,240);
  if(preview.length===text.length)return <p>{text}</p>;
  return <details className="original-text">
    <summary>Read full message</summary>
    <p className="original-preview">{preview}…</p>
    <p className="original-full">{text}</p>
  </details>;
}

function RunDetails({run,changes,onNavigate}){
  const usage=run.usage;
  const counts=usage?.unreported_calls
    ? usage.unreported_calls===run.calls.length?'Token usage unavailable':fmt(usage.total_tokens)+' reported tokens (partial)'
    : fmt(usage?.total_tokens)+' reported tokens';
  return <details className="run-summary" key={run.id}>
    <summary>Run details</summary>
    <p>Run #{run.id} · {run.duration_seconds}s · {run.calls.length} calls · {counts}</p>
    <p><b>Plan sections changed</b> · {run.affected.map(areaName).join(', ')||'None'}</p>
    {changes.map(c=><div key={c.field} className="change"><b>{fieldLabel(c.field)}</b><span>{fieldValue(c.field,c.before)} → {fieldValue(c.field,c.after)}</span></div>)}
    <button className="text-link" onClick={()=>onNavigate('trace')}>Inspect full trace <ChevronRight size={13}/></button>
  </details>;
}

function MessagePanel({latest,messages,history,changes,plan,submission,elapsed,onNavigate,onClose,onNewChat,canStartChat,headingRef,children}){
  const feed=useRef(null);
  const pending=Boolean(submission);
  useEffect(()=>{if(pending)feed.current.scrollTop=0},[pending]);
  return <aside id="incoming-panel" className="message-panel" aria-labelledby="incoming-heading" onKeyDown={e=>{
    if(e.key==='Escape'){e.stopPropagation();onClose()}
  }}>
    <div className="panel-top">
      <div className="panel-icon"><MessagesSquare size={19}/></div>
      <h3 id="incoming-heading" tabIndex={-1} ref={headingRef}>Incoming messages</h3>
      <button type="button" className="new-chat-button" onClick={onNewChat} disabled={!canStartChat}><MessageSquarePlus size={15}/> New chat</button>
      <button type="button" className="panel-close-button" onClick={onClose} aria-label="Close message panel"><X size={18}/></button>
    </div>
    <LatestInput submission={submission} latest={latest} messages={messages} plan={plan} elapsed={elapsed}/>
    <div className="panel-feed" ref={feed}>
      {submission&&<div className="chat-bubble"><small>{submission.file?'Uploaded file':'Original message'}</small><MessageText text={submission.content}/></div>}
            {latest&&<RunDetails key={latest.id} run={latest} changes={changes} onNavigate={onNavigate}/>}
            {history.map(m=><div key={m.id} className="chat-entry">
              <div className="chat-bubble"><small>{m.sender||'Unknown sender'}</small><MessageText text={m.raw}/></div>
              <details className="chat-response">
                <summary>Message decisions <Status value={m.status}/></summary>
                {m.decisions.slice(0,4).map((d,i)=><p key={i}>{decisionText(d)}</p>)}
                {m.decisions.length>4&&<button className="text-link" onClick={()=>onNavigate('messages')}>View all decisions</button>}
              </details>
            </div>)}
            {!latest&&!submission&&<div className="assistant-note"><Info size={17}/><div>
              <p>Paste a message in English or Roman Urdu, or upload a TXT pack.</p>
              {plan&&<p>Messages in this chat update your current relief plan.</p>}
              <button type="button" className="text-link" onClick={()=>onNavigate('messages')}>View message history <ChevronRight size={13}/></button>
            </div></div>}
    </div>
    {children}
  </aside>;
}

function App(){
  const [s,setS]=useState(null);
  const [page,setPage]=useState('overview');
  const [panel,setPanel]=useState(()=>window.innerWidth>1000);
  const [nav,setNav]=useState(false);
  const [dark,setDark]=useState(()=>localStorage.getItem('relief-theme')==='dark');
  const [text,setText]=useState('');
  const [chatId,setChatId]=useState(()=>localStorage.getItem('reliefops-active-chat'));
  const [submission,setSubmission]=useState(null);
  const [elapsed,setElapsed]=useState(0);
  const [err,setErr]=useState('');
  const [health,setHealth]=useState(null);
  const file=useRef(null);
  const composer=useRef(null);
  const running=useRef(false);
  const revision=useRef(0);
  const heading=useRef(null);
  const panelHeading=useRef(null);
  const panelToggle=useRef(null);
  const menuToggle=useRef(null);
  const menuClose=useRef(null);
  const focusNextPage=useRef(false);
  const focusPanelOnOpen=useRef(false);
  const busy=Boolean(submission&&!submission.error);
  const chatBackendReady=health?.chat_sessions===true;

  const refresh=async()=>{
    if(running.current)return;
    const startedAt=revision.current;
    try{
      const [data,keyHealth]=await Promise.all([api('state'),api('health')]);
      if(startedAt===revision.current){
        setS(data);
        setHealth(keyHealth);
        setErr('');
      }
    }catch(e){
      if(startedAt===revision.current)setErr(e.message);
    }
  };

  useEffect(()=>{
    refresh();
    const id=setInterval(refresh,4000);
    return()=>clearInterval(id);
  },[]);
  useEffect(()=>{
    document.documentElement.classList.toggle('dark',dark);
    localStorage.setItem('relief-theme',dark?'dark':'light');
  },[dark]);
  useEffect(()=>{
    window.scrollTo({top:0,left:0,behavior:'instant'});
    if(focusNextPage.current){
      heading.current?.focus({preventScroll:true});
      focusNextPage.current=false;
    }
  },[page]);
  useEffect(()=>{
    if(panel&&focusPanelOnOpen.current){
      panelHeading.current?.focus({preventScroll:true});
      focusPanelOnOpen.current=false;
    }
  },[panel]);
  useEffect(()=>{if(nav)menuClose.current?.focus({preventScroll:true})},[nav]);
  useEffect(()=>{
    if(!busy)return;
    const start=Date.now();
    const id=setInterval(()=>setElapsed(Math.floor((Date.now()-start)/1000)),500);
    return()=>clearInterval(id);
  },[busy]);

  function navigate(next){
    if(next===page){
      window.scrollTo({top:0,left:0,behavior:'instant'});
      heading.current?.focus({preventScroll:true});
    }else{
      focusNextPage.current=true;
    }
    setPage(next);
    setNav(false);
    if(window.matchMedia('(max-width: 1000px)').matches)setPanel(false);
  }

  function openPanel(){
    if(panel){
      panelHeading.current?.focus({preventScroll:true});
    }else{
      focusPanelOnOpen.current=true;
      setPanel(true);
    }
  }

  function closePanel(){
    setPanel(false);
    panelToggle.current?.focus({preventScroll:true});
  }

  function startChat(){
    if(running.current)return;
    if(text.trim()&&!window.confirm('Discard the unsent message and start a new chat?'))return;
    const id=Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join('');
    localStorage.setItem('reliefops-active-chat',id);
    setChatId(id);
    setText('');
    setSubmission(null);
    composer.current?.focus({preventScroll:true});
  }

  function closeNav(){
    setNav(false);
    menuToggle.current?.focus({preventScroll:true});
  }

  async function submit(body){
    if(running.current)return;
    if(chatId&&!chatBackendReady){
      openPanel();
      setErr('Restart the backend to send messages in this chat.');
      return;
    }
    running.current=true;
    revision.current++;
    const isText=typeof body==='string';
    const pending={content:isText?body:body.get('file').name,file:!isText};
    setElapsed(0);
    setSubmission(pending);
    openPanel();
    setErr('');
    if(isText)setText('');
    try{
      const opts=isText
        ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:body})}
        : {method:'POST',body};
      const data=await api(chatId?`messages?chat_id=${encodeURIComponent(chatId)}`:'messages',opts);
      setS(data);
      setSubmission(null);
      if(isText&&data.latest_run?.status==='failed')setText(body);
    }catch(e){
      setSubmission({...pending,error:e.message});
      if(isText)setText(body);
    }finally{
      running.current=false;
    }
  }

  function upload(e){
    const selectedFile=e.target.files?.[0];
    if(selectedFile){
      const body=new FormData();
      body.append('file',selectedFile);
      submit(body);
    }
    e.target.value='';
  }

  const p=s?.plan;
  const chatRuns=s?.runs.filter(run=>(run.chat_id??null)===chatId)||[];
  const latest=chatRuns.at(-1);
  const chatRunIds=new Set(chatRuns.map(run=>run.id));
  const chatMessages=s?.messages.filter(message=>chatRunIds.has(message.run_id))||[];
  const recent=chatMessages.filter(message=>message.run_id===latest?.id);
  const pageTitle=NAV.find(n=>n[0]===page)?.[1];
  return <div className="app">
    <a className="skip-link" href="#main-content">Skip to main content</a>
    <aside id="workspace-nav" className={cn('sidebar',nav&&'mobile-open')} onKeyDown={e=>{
      if(nav&&e.key==='Escape'){e.stopPropagation();closeNav()}
    }}>
      <div className="brand">
        <div className="brand-mark"><ShieldCheck size={25}/></div>
        <div><b>ReliefOps<span> AI</span></b><small>OPERATIONS CONSOLE</small></div>
        <button className="mobile-close" ref={menuClose} onClick={closeNav} aria-label="Close navigation"><X size={20}/></button>
      </div>
      <div className="nav-label">WORKSPACE</div>
      <nav aria-label="Workspace">{NAV.map(([id,label,Icon],i)=><React.Fragment key={id}>
        {i===7&&<div className="nav-label audit">MONITOR & AUDIT</div>}
        <button className={cn('nav-item',page===id&&'active')} onClick={()=>navigate(id)} aria-current={page===id?'page':undefined}>
          <Icon size={18}/><span>{label}</span>{page===id&&<ChevronRight size={15} className="ml-auto"/>}
        </button>
      </React.Fragment>)}</nav>
      <div className="sidebar-bottom">
        <div className="model-label">
          <span className={cn('connection-dot',health?.key_configured?'connected':'')}/>
          <div><b>GPT-OSS 120B</b><small>{health?.key_configured?'Groq key configured':'Groq key not configured'}</small></div>
        </div>
        <p>Local relief workspace · v0.1</p>
      </div>
    </aside>
    <div className="workspace">
      <header className="topbar">
        <Button className="menu-button" ref={menuToggle} variant="ghost" onClick={()=>setNav(true)} aria-label="Menu" aria-expanded={nav} aria-controls="workspace-nav"><Menu size={20}/></Button>
        <div className="breadcrumb">Operations <ChevronRight size={14}/> <b>{pageTitle}</b></div>
        <div className="top-actions">
          <Button variant="ghost" onClick={refresh} aria-label="Refresh"><RefreshCw size={17}/></Button>
          <Button variant="ghost" onClick={()=>setDark(!dark)} aria-label="Toggle theme">{dark?<Sun size={19}/>:<Moon size={19}/>}</Button>
          <Button variant="outline" ref={panelToggle} onClick={panel?closePanel:openPanel} aria-label="Toggle message panel" aria-expanded={panel} aria-controls="incoming-panel">
            {panel?<PanelRightClose size={18}/>:<PanelRightOpen size={18}/>}<span className="desktop-label">Messages</span>
          </Button>
          <Button onClick={()=>file.current?.click()} disabled={busy}><Upload size={17}/><span className="desktop-label">Upload TXT</span></Button>
          <input type="file" accept=".txt,text/plain" ref={file} className="hidden" onChange={upload}/>
        </div>
      </header>
      <div className="body-layout">
        <main id="main-content" tabIndex={-1}>
          <div className="page-header">
            <div><div className="eyebrow"><span className="tiny-dot"/> FLOOD RELIEF · 5-DAY OPERATION</div><h1 ref={heading} tabIndex={-1}>{pageTitle}</h1><p>{DESC[page]}</p></div>
            <div className="plan-meta">
              {(!p||page!=='overview')&&<Status value={p?.status}/>}
              {p&&<small>Version {p.version} · {p.days.length>0?p.days[0]+' to '+p.days.at(-1):'Operation dates unknown'}</small>}
            </div>
          </div>
          {err&&<div role="alert" className="error-banner"><AlertTriangle size={18}/>{err}<button onClick={()=>setErr('')} aria-label="Dismiss"><X size={16}/></button></div>}
          {!submission&&latest?.status==='failed'&&<div className="error-banner"><AlertTriangle size={18}/> Latest input could not be processed. The displayed plan has not been checked against it.</div>}
          {!panel&&submission&&<div className={submission.error?'error-banner':'running'} role="status">
            {submission.error?<AlertTriangle size={18}/>:<RefreshCw className="animate-spin" size={17}/>}
            {submission.error||<>Processing message <span aria-hidden="true">· {elapsed}s</span></>}
            <button className="text-link" onClick={openPanel}>View message</button>
          </div>}
          {!s?<Empty text="Connecting to the local backend..."/>
            :page==='messages'?<MessageList messages={s.messages}/>
            :page==='trace'?<Trace runs={s.runs}/>
            :page==='reports'?<Reports s={s}/>
            :!p&&page!=='overview'?<AreaEmpty area={page}/>
            :!p?<Card className="welcome">
                <div className="welcome-icon"><Tent size={36}/></div>
                <h2>Start your relief operation</h2>
                <p>Upload the original message pack or paste it into the message panel. GPT-OSS reads the messages; the planning engine calculates and validates six operational areas.</p>
                <Button onClick={()=>file.current?.click()} disabled={busy}><Upload size={18}/> Upload message pack</Button>
                <div className="welcome-grid">{NAV.slice(1,7).map(([id,label,Icon])=><div key={id}><Icon size={20}/>{label}</div>)}</div>
                {health&&!health.key_configured&&<div className="key-warning"><Info size={17}/> Set GROQ_API_KEY in .env before processing real messages.</div>}
              </Card>
            :page==='overview'?<Overview s={s}/>
            :<Area key={page} s={s} area={page}/>}
        </main>
        {panel&&<MessagePanel
          latest={latest} messages={recent} history={chatMessages.slice(-30).reverse()}
          changes={latest?.id===s?.latest_run?.id?s?.changes||[]:[]} plan={p}
          submission={submission} elapsed={elapsed} onNavigate={navigate} onClose={closePanel}
          onNewChat={startChat} canStartChat={chatBackendReady&&!busy} headingRef={panelHeading}
        >
          <form className="composer" onSubmit={e=>{e.preventDefault();if(text.trim())submit(text)}}>
            {health&&!chatBackendReady&&<small role="status">Restart the backend to use New chat.</small>}
            <label htmlFor="incoming">Original message</label>
            <textarea ref={composer} id="incoming" placeholder="Paste a new message or the original pack..." value={text} onChange={e=>setText(e.target.value)} disabled={busy}/>
            <div>
              <Button variant="outline" type="button" onClick={()=>file.current?.click()} disabled={busy} aria-label="Upload text file"><Upload size={16}/></Button>
              <Button type="submit" disabled={busy||!text.trim()}>Process <Send size={15}/></Button>
            </div>
            <small>Updates: at most 5 model calls · 60 seconds</small>
          </form>
        </MessagePanel>}
      </div>
    </div>
  </div>;
}
createRoot(document.getElementById('root')).render(<App/>);
