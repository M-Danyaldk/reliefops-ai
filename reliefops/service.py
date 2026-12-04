import hashlib, json, os, sqlite3, time
from pathlib import Path
from datetime import datetime, timezone
from copy import deepcopy
from .ai import GroqExtractor
from .schema import Extraction,Rule,AREAS
from .planner import build_plan,Facts,hm,normalize_saved_plan,number
from .calendar_dates import date_order, valid_day
from .rules import rule_scope, validate_rules
from .grounding import UNVERIFIED_CITATION, exact_source_quote, expand_shared_fleet_claims, explicit_revision, fact_issue, message_header, normalize_claim, record_supported_population, uncovered_requirements
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError: pass

def now(): return datetime.now(timezone.utc).isoformat()
def dump(x): return json.dumps(x,ensure_ascii=False,allow_nan=False,default=str)

def summary_changes(plan,previous):
    before=(previous or {}).get('summary',{})
    return [
        {'field':field,'before':before.get(field),'after':value}
        for field,value in plan['summary'].items() if before.get(field)!=value
    ]

SUMMARY_AREAS={
    'shelter':('people','families','camps','bedding_cost'),
    'food':('ration_demand_kg','ration_allocated_kg','food_cost','food_required_cost'),
    'transport':('transport_trips','transport_cost'),
    'medical':('medicine_cost',),
    'budget':('total_funds','funds_released','spent'),
    'shifts':('volunteers',),
}

def changed_areas(plan,previous,changes):
    previous=previous or {}
    changed_fields={change['field'] for change in changes}
    def area_issues(candidate,area):
        return {(issue['kind'],issue['reason']) for issue in candidate.get('issues',[]) if issue['area']==area}
    return sorted(
        area for area in AREAS
        if previous.get('areas',{}).get(area,[])!=plan['areas'][area]
        or changed_fields.intersection(SUMMARY_AREAS[area])
        or area_issues(previous,area)!=area_issues(plan,area)
        or area=='shifts' and previous.get('areas',{}).get('volunteer_hours',[])!=plan['areas']['volunteer_hours']
    )

def extraction_context(state):
    entities={}
    for item in state['facts']:
        if item['status'] not in ('active','scheduled','historical'):
            continue
        # Keep dated versions for updates within the operation. Evidence stays in the audit record.
        values=entities.setdefault(item['entity'],{}).setdefault(item['field'],[])
        version=[item['value'],item.get('effective_from'),item.get('date')]
        while len(version)>1 and version[-1] is None:
            version.pop()
        values.append(version)
    constraints=[
        {**item['value'],**{field:item[field] for field in ('entity','effective_from','superseded_on') if item.get(field)}}
        for item in state['rules']
        if item.get('status')!='superseded' or item.get('superseded_on')
    ]
    return {'facts':entities,'rules':constraints,'operation_dates':(state['plan'] or {}).get('days',[])}
KNOWN_FIELDS={
 'operation':set('start_date end_date duration_days families people_per_family population women_children_fraction family_count_policy ration_kg_per_family_day bedding_cost_per_family medicine_cost_per_person volunteer_count max_work_hours shift_hours open_time close_time min_volunteers_per_shift restricted_funds separate_women_children doctor_end_time doctor_start_time doctor_name medicine_requires_power ration_price_per_kg food_stock_kg food_supply_sufficient food_reserve_fraction bedding_weight_kg medicine_weight_kg delivery_free food_delivery_blocked_days'.split()),
 'camp':set('name capacity allowed_vehicle_types blocked_vehicle_types women_children_capacity separate_women_children minimum_staff route route_closed priority food_delivery_blocked_days'.split()),
 'vehicle':set('name type count capacity_kg cost_per_trip generator cold_box allowed_camps available_days max_trips_per_day available_from available_until trip_duration_minutes'.split()),
 'fund':set('name amount allowed_areas releases available credit_available'.split()),
 'volunteer':set('name gender available_days max_work_hours'.split()),
 'doctor':set('name start_time end_time available_days'.split())}
class Service:
    def __init__(self,path=None,extractor=None):
        self.path=Path(path or os.getenv('RELIEFOPS_DB','data/reliefops.sqlite3'));self.path.parent.mkdir(parents=True,exist_ok=True);self.extractor=extractor or GroqExtractor()
        with self.connect() as c:
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='state'").fetchone(): return
            c.executescript('''PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS plans(id INTEGER PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS inputs(id INTEGER PRIMARY KEY, raw TEXT NOT NULL, digest TEXT NOT NULL, received_at TEXT NOT NULL);
            INSERT OR IGNORE INTO state VALUES(1,'{"facts":[],"rules":[],"messages":[],"unknowns":[],"plan":null,"last_valid":null,"changes":[],"affected":[]}');''')
    def connect(self):
        c=sqlite3.connect(self.path,timeout=0.5);c.execute('PRAGMA foreign_keys=ON');return c

    @staticmethod
    def empty_initial_versions(runs):
        # Older versions saved an empty plan for a first run with no planning changes.
        return {
            run['plan_version'] for run in runs
            if run['type']=='initial' and run['status']=='needs_review'
            and not run['affected'] and not run.get('plan_created') and run.get('plan_version') is not None
        }

    @staticmethod
    def read_state(connection,empty_versions):
        state=json.loads(connection.execute('SELECT body FROM state WHERE id=1').fetchone()[0])
        if (state['plan'] or {}).get('version') in empty_versions:
            state.update(plan=None,changes=[],affected=[])
        state['plan']=normalize_saved_plan(state['plan'])
        state['last_valid']=normalize_saved_plan(state['last_valid'])
        return state

    def snapshot(self):
        with self.connect() as c:
            c.execute('BEGIN')
            runs=[json.loads(body) for (body,) in c.execute('SELECT body FROM runs ORDER BY id')]
            empty_versions=self.empty_initial_versions(runs)
            s=self.read_state(c,empty_versions)
            facts={item['id']:item for item in s['facts']}
            for message in s['messages']:
                message['sender'],message['date']=message_header(message['raw'],message.get('sender',''),message.get('date'))
                for decision in message['decisions']:
                    fact=facts.get(decision.get('claim'))
                    if fact and decision.get('status')=='accepted':
                        for field in ('entity','field','effective_from'):
                            decision.setdefault(field,fact.get(field))
            s['runs']=runs
            s['history']=[
                normalize_saved_plan(json.loads(body)) for version,body in c.execute('SELECT id,body FROM plans ORDER BY id')
                if version not in empty_versions
            ]
            history={plan['version']:plan for plan in s['history']}
            for run in runs:
                plan=history.get(run.get('plan_version'))
                if plan and 'plan_created' not in run and run['status'] in ('valid','needs_review','infeasible_or_violations'):
                    previous=history.get(plan.get('parent_version'))
                    run['affected']=changed_areas(plan,previous,summary_changes(plan,previous))
            if runs:
                s['latest_run']=runs[-1]
                s['affected']=runs[-1]['affected'] if s['plan'] else []
            if s['changes'] and s['plan']:
                s['changes']=summary_changes(s['plan'],history.get(s['plan'].get('parent_version')))
            s['inputs']=[{'run_id':r[0],'raw':r[1],'received_at':r[2]} for r in c.execute('SELECT id,raw,received_at FROM inputs ORDER BY id')]
            return s
    def ingest(self,raw,chat_id=None):
        start=time.monotonic(); received=now(); digest=hashlib.sha256(raw.encode()).hexdigest()
        if not raw.strip():raise ValueError('Input is empty')
        if len(raw.encode())>300000:raise ValueError('Input exceeds 300 KB')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            runs=[json.loads(body) for (body,) in c.execute('SELECT body FROM runs')]
            s=self.read_state(c,self.empty_initial_versions(runs));old=deepcopy(s)
            run_id=c.execute('SELECT COALESCE(MAX(id),0)+1 FROM runs').fetchone()[0]
            seq=sum(len(run['calls']) for run in runs)
            initial=s['plan'] is None; deadline=start+(120 if initial else 60)
            run={'id':run_id,'type':'initial' if initial else 'update','started_at':received,'calls':[],'decisions':[],'affected':[],'status':'processing'}
            if chat_id is not None:
                run['chat_id']=chat_id
            c.execute('INSERT INTO inputs VALUES(?,?,?,?)',(run_id,raw,digest,received))
            if c.execute('SELECT 1 FROM inputs WHERE digest=? AND id<?',(digest,run_id)).fetchone() and any(m.get('digest')==digest and m['status'] not in ('needs_review','failed') for m in s['messages']):
                run['status']='duplicate';run['decisions'].append({'reason':'Identical input already processed; no model call required'})
                s['messages'].append({'id':f'{run_id}.0','raw':raw,'digest':digest,'sender':'','date':None,'status':'duplicate','decisions':run['decisions'],'run_id':run_id})
                s['changes']=[];s['affected']=[]
            else:
                try:
                    context=extraction_context(s)
                    feedback=''; extracted=None
                    for attempt in range(2):
                        remain=deadline-time.monotonic()-12
                        if remain<=2:break
                        try:
                            extracted=self.extractor.extract(raw,context,min(45 if not initial else 80,remain),run['calls'],feedback)
                            extracted=Extraction.model_validate(extracted)
                            self.check_evidence(raw,extracted,allow_unverified_claims=attempt==1)
                            break
                        except Exception as e:
                            extracted=None;feedback=str(e)[:500];run['decisions'].append({'reason':f'Extraction attempt {attempt+1} failed: {feedback}'})
                    if extracted is None:raise RuntimeError('No verified extraction within call/time budget')
                    rebuild=False; messages=[]
                    # Resolve explicit operation conflict policies before processing competing counts.
                    policy=Facts(s['facts']).entity('operation:main').get('family_count_policy')
                    for m in extracted.messages:
                        for cl in m.claims:
                            if cl.kind=='fact' and cl.entity=='operation:main' and cl.field=='family_count_policy':
                                candidate=cl.model_dump()
                                candidate['value']=json.loads(cl.value_json)
                                if candidate['value'] in ('higher','latest') and not fact_issue(candidate,m.raw):
                                    if not policy or cl.supersedes:
                                        policy=candidate['value']
                    for i,msg in enumerate(extracted.messages):
                        sender,message_date=message_header(msg.raw,msg.sender,msg.date)
                        mid=f'{run_id}.{i+1}';entry={'id':mid,'raw':msg.raw,'sender':sender,'date':message_date,'digest':digest,'run_id':run_id,'decisions':[]}
                        if not msg.claims:
                            reason='No operational facts were confirmed in this message'
                            pending={'id':f'{mid}.0','message_id':mid,'area':'reading','kind':'unknown','evidence':msg.raw,'reason':reason}
                            s['unknowns'].append(pending)
                            rebuild=True
                            entry['decisions'].append({'status':'needs_review','source':mid,'reason':reason})
                            run['decisions'].extend(entry['decisions'])
                        for j,claim in enumerate(expand_shared_fleet_claims(msg.claims)):
                            item=claim.model_dump();item.update(id=f'{mid}.{j+1}',message_id=mid,value=json.loads(claim.value_json),date=entry['date'],status='active');item.pop('value_json')
                            same_entity={row['entity'] for row in s['facts'] if row['entity'].casefold()==item['entity'].casefold()}
                            if len(same_entity)==1:
                                item['entity']=next(iter(same_entity))
                            item=normalize_claim(item,msg.raw,context['operation_dates'])
                            kind=item['kind']
                            decision={'source':mid,'claim':item['id'],'evidence':item['evidence'],'area':item['area'],'reason':item['reason'],'status':'accepted'}
                            if kind=='irrelevant':decision.update(status='irrelevant',reason=item['reason'] or 'Not relevant to relief planning')
                            elif kind=='unknown':decision.update(status='needs_review',reason=item['reason'] or 'Unresolved information');s['unknowns'].append({**item,'reason':decision['reason']});rebuild=True
                            elif kind=='rule':
                                decision.update(self.rule(item,s))
                                if decision['status'] in ('accepted','needs_review'):
                                    rebuild=True
                                if decision['status']=='needs_review':
                                    s['unknowns'].append({**item,'reason':decision['reason']})
                            elif kind=='proposal':
                                decision.update(self.proposal(item,s));
                                if decision['status']=='needs_review':s['unknowns'].append({**item,'reason':decision['reason']});rebuild=True
                            elif kind=='fact':
                                decision.update(self.fact(item,s,policy,msg.raw))
                                if decision['status']=='accepted':
                                    rebuild=True
                                    s['unknowns']=[u for u in s['unknowns'] if not(u.get('entity')==item['entity'] and u.get('field')==item['field'])]
                                elif decision['status']=='needs_review':s['unknowns'].append({**item,'reason':decision['reason']});rebuild=True
                            entry['decisions'].append(decision);run['decisions'].append(decision)
                        for obligation in uncovered_requirements(msg.raw,entry['decisions'],mid):
                            status='accepted' if obligation.get('requirement') else 'needs_review'
                            decision={'status':status,'evidence':obligation['evidence'],'source':mid,'reason':obligation['reason']}
                            entry['decisions'].append(decision)
                            run['decisions'].append(decision)
                            s['unknowns'].append(obligation)
                            rebuild=True
                        statuses={d['status'] for d in entry['decisions']};entry['status']=next(iter(statuses)) if len(statuses)==1 else 'partially_accepted' if statuses else 'needs_review';messages.append(entry)
                    s['messages'].extend(messages)
                    # Mark prior messages whose accepted facts are fully superseded as stale.
                    for m in s['messages']:
                        fs=[x for x in s['facts'] if x['message_id']==m['id']]
                        if fs and all(x['status'] in ('stale','historical') for x in fs) and m['status']=='accepted':m['status']='stale';m['decisions'].append({'status':'stale','reason':'All fact claims superseded by later accepted information'})
                    if rebuild:
                        plan=build_plan(s['facts'],s['rules'],s['unknowns']);plan['version']=c.execute('SELECT COALESCE(MAX(id),0)+1 FROM plans').fetchone()[0];plan['generated_at']=now();plan['parent_version']=(old['plan'] or {}).get('version')
                        if time.monotonic()>deadline:raise TimeoutError('Run exceeded wall-clock limit; candidate not committed')
                        # The full deterministic dependency graph is cheap to recompute. Record actual differences.
                        changes=summary_changes(plan,old['plan'])
                        affected=changed_areas(plan,old['plan'],changes)
                        s.update(plan=plan,changes=changes,affected=affected)
                        if plan['status']=='valid':s['last_valid']=plan
                        c.execute('INSERT INTO plans VALUES(?,?)',(plan['version'],dump(plan)))
                        run.update(status=plan['status'],affected=affected,plan_created=True)
                        run['decisions'].extend(plan['decisions'])
                    else:s['changes']=[];s['affected']=[];run['status']='no_plan_change'
                except Exception as e:
                    s=old;s['messages'].append({'id':f'{run_id}.0','raw':raw,'sender':'','date':None,'digest':digest,'run_id':run_id,'status':'failed','decisions':[{'reason':str(e)[:800]}]});s['changes']=[];s['affected']=[];run['status']='failed';run['decisions'].append({'reason':str(e)[:800]})
            for i,call in enumerate(run['calls']):call['number']=seq+i+1;call['run_id']=run_id
            run['duration_seconds']=round(time.monotonic()-start,3);run['finished_at']=now();run['usage']=usage(run['calls']);run['model_calls']=len(run['calls']);run['plan_version']=(s['plan'] or {}).get('version');s['latest_run']=run
            c.execute('UPDATE state SET body=? WHERE id=1',(dump(s),));c.execute('INSERT INTO runs VALUES(?,?)',(run_id,dump(run)));c.commit()
        return self.snapshot()
    @staticmethod
    def check_evidence(raw,extracted,allow_unverified_claims=False):
        # Whitespace between messages is allowed, but no non-whitespace input may disappear.
        pos=0
        if not extracted.messages:raise ValueError('No messages extracted')
        for m in extracted.messages:
            if not m.raw.strip():raise ValueError('Empty extracted message')
            idx=raw.find(m.raw,pos)
            if idx<0 or raw[pos:idx].strip():raise ValueError('Message raw text must exactly preserve every input character (apart from separators consisting of whitespace)')
            pos=idx+len(m.raw)
            if not m.claims and not allow_unverified_claims:raise ValueError('Each message needs a disposition')
            for cl in m.claims:
                quotation=exact_source_quote(cl.evidence,m.raw)
                if quotation is None:
                    if not allow_unverified_claims:
                        raise ValueError('Claim evidence must be an exact nonempty substring')
                    cl.kind='unknown'
                    cl.evidence=m.raw
                    cl.reason=UNVERIFIED_CITATION
                    cl.value_json='null'
                    continue
                cl.evidence=quotation
                if cl.kind=='fact':
                    entity_type=cl.entity.split(':',1)[0]
                    pools=[kind for kind,fields in KNOWN_FIELDS.items() if cl.field in fields]
                    if len(pools)==1 and pools[0]=='operation' and cl.entity!='operation:main' and entity_type in KNOWN_FIELDS:
                        raise ValueError(f'Claim {cl.field} belongs to operation:main. If it is a local restriction instead, describe it with an appropriately scoped field or rule.')
        if raw[pos:].strip():raise ValueError('Unprocessed text at end of input')
    @staticmethod
    def rule(item,s):
        try:
            rule=Rule.model_validate(item['value'])
        except ValueError as e:
            return {'status':'needs_review','reason':f'Unsupported rule syntax: {str(e)[:300]}'}
        if rule.effective_to and not valid_day(rule.effective_to):
            return {'status':'needs_review','reason':'Provide a valid calendar date for the end of this constraint.'}
        scope=rule_scope(rule)
        matching=[
            previous for previous in s['rules']
            if previous.get('status','active')=='active'
            and previous['entity']==item['entity']
            and rule_scope(Rule.model_validate(previous['value']))==scope
        ]
        for previous in matching:
            if not item['supersedes'] and (
                Rule.model_validate(previous['value'])==rule
                and previous.get('effective_from')==item.get('effective_from')
            ):
                return {'status':'duplicate','reason':f'Identical constraint already recorded at {previous["id"]}'}
        reason='Registered active constraint: '+dump(item['value'])
        if item['supersedes'] and matching:
            if len(matching)!=1:
                return {'status':'needs_review','reason':'Replacement matches multiple active constraints. Specify which constraint it replaces.'}
            previous=matching[0]
            effective=item.get('effective_from')
            if effective and previous.get('effective_from') and date_order(effective,previous['effective_from'])<0:
                return {'status':'needs_review','reason':'Replacement starts before the constraint it replaces.'}
            previous['status']='superseded'
            previous['superseded_by']=item['id']
            previous['superseded_on']=effective
            reason=f'Replaced constraint {previous["id"]} from message {previous["message_id"]}: '+dump(item['value'])
        s['rules'].append(item)
        return {'status':'accepted','reason':reason}

    @staticmethod
    def fact(item,s,policy,raw):
        value=item['value'];field=item['field'];existing=[x for x in s['facts'] if x['entity']==item['entity'] and x['field']==field and x['status'] in ('active','scheduled')]
        # Unknown attributes must not silently disappear from a certified plan.
        kind=item['entity'].split(':',1)[0]
        if field not in KNOWN_FIELDS.get(kind,set()):return {'status':'needs_review','reason':f'No implemented planning semantics for {item["entity"]}.{field}'}
        # Reject obviously invalid numerical facts, but do not reject a legitimate resource reduction.
        numeric_fields={'families','population','people_per_family','capacity','capacity_kg','count','amount','ration_kg_per_family_day','ration_price_per_kg','bedding_cost_per_family','medicine_cost_per_person','volunteer_count','max_work_hours','shift_hours','min_volunteers_per_shift','women_children_fraction','cost_per_trip','food_stock_kg','food_reserve_fraction','bedding_weight_kg','medicine_weight_kg','women_children_capacity','minimum_staff','max_trips_per_day'}
        if field in numeric_fields:
            try:number(value)
            except ValueError as e:return {'status':'rejected','reason':str(e)}
        if field in {'families','population','capacity','count','volunteer_count','min_volunteers_per_shift','minimum_staff','max_trips_per_day','women_children_capacity','duration_days'} and (not isinstance(value,int) or isinstance(value,bool)):
            return {'status':'needs_review','reason':f'{field} requires a whole number'}
        if field in {'people_per_family','shift_hours','duration_days'} and (not isinstance(value,(int,float)) or value<=0):return {'status':'rejected','reason':f'{field} must be positive'}
        if field in ('women_children_fraction','food_reserve_fraction') and value>1:return {'status':'rejected','reason':'Fraction must be between zero and one'}
        if field=='population' and not record_supported_population(item) and 'per family' in item['evidence'].lower():
            return {'status':'derived','reason':'Population will be recalculated from the confirmed family count and size'}
        if issue:=fact_issue(item,raw):
            return {'status':'needs_review','reason':issue}
        if existing:
            prev=existing[-1]
            if value==prev['value']:return {'status':'duplicate','reason':f'Identical fact already recorded at {prev["id"]}'}
            if field=='families' and policy=='higher':
                if value<prev['value']:return {'status':'stale','reason':f'Active higher-count rule retains {prev["value"]} rather than {value} (source {prev["message_id"]})'}
            elif item['date'] and prev['date'] and date_order(item['date'],prev['date'])<0:
                return {'status':'stale','reason':f'Older fact conflicts with {prev["id"]}'}
            elif not item['supersedes'] and not(field=='families' and policy=='latest') and not explicit_revision(item,raw):
                if field=='ration_price_per_kg' and not item.get('effective_from'):
                    return {'status':'needs_review','reason':'Price change has ambiguous effective date or authority'}
                return {'status':'needs_review','reason':f'Conflicting {field}; no explicit replacement or applicable conflict policy for {prev["id"]}'}
            if item['effective_from'] and field!='families':prev['status']='historical'
            else:prev['status']='stale'
            s['facts'].append(item);return {'status':'accepted','reason':f'Updated {field} from {prev["value"]} to {value}; previous evidence {prev["id"]}','field':field,'entity':item['entity'],'effective_from':item.get('effective_from'),'before':prev['value'],'after':value}
        s['facts'].append(item);return {'status':'accepted','reason':f'Registered {item["entity"]}.{field} = {value}','field':field,'entity':item['entity'],'effective_from':item.get('effective_from'),'after':value}
    @staticmethod
    def proposal(item,s):
        v=item['value'];f=Facts(s['facts']);fleet=f.group('vehicle');op=f.entity('operation:main')
        if not isinstance(v,dict):return {'status':'needs_review','reason':'Proposal is not a structured action'}
        if v.get('from_fund') and v.get('to_fund') and v['from_fund']!=v['to_fund'] and op.get('restricted_funds') is not False:
            return {'status':'rejected','reason':'A transfer between separate donor funds requires explicit authorization under their spending restrictions'}
        if item['area']=='shifts' and isinstance(v.get('shifts'),list):
            try:
                intervals=sorted((hm(x.get('start') or x['start_time']),hm(x.get('end') or x['end_time'])) for x in v['shifts'])
            except (AttributeError,KeyError,TypeError,ValueError):
                return {'status':'needs_review','reason':'Start and end times are needed to check the proposed shifts'}
            if 'same volunteer' in item['evidence'].lower() and any(b>c for (_,b),(c,_) in zip(intervals,intervals[1:])):
                return {'status':'rejected','reason':'The same volunteer cannot work overlapping shifts'}
        options=[(id,x) for id,x in fleet.items() if id==item['entity'] or v.get('vehicle')==id or (v.get('vehicle_type') and x.get('type')==v['vehicle_type'])]
        load=v.get('load_kg');basis=''
        if load is None and v.get('cargo')=='food' and op.get('families') is not None and op.get('ration_kg_per_family_day') is not None:
            period=v.get('quantity_days'); label=v.get('quantity_period')
            if period is None: period={'week':7,'month':28,'operation':op.get('duration_days') or len((s.get('plan') or {}).get('days',[]))}.get(label)
            if isinstance(period,(int,float)) and period>0:
                load=op['families']*op['ration_kg_per_family_day']*period
                basis=f' (derived from {op["families"]} families x {op["ration_kg_per_family_day"]} kg/day x {period} days'+('; conservative minimum calendar month' if label=='month' else '')+')'
        if options and isinstance(load,(int,float)):
            maximum=max(x.get('capacity_kg',0) for _,x in options); trips=v.get('number_of_trips',1)
            if not isinstance(trips,int) or trips<1:return {'status':'needs_review','reason':'Invalid or unknown trip count'}
            if load>maximum*trips:
                ids=[r['message_id'] for r in s['facts'] if r['entity'] in [i for i,_ in options] and r['field']=='capacity_kg' and r['status']=='active']
                return {'status':'rejected','reason':f'Vehicle weight limit: proposed {load} kg exceeds maximum {maximum} kg per trip'+(f' across {trips} trips' if trips>1 else '')+f'.{basis} Capacity source(s): {ids}'}
        if v.get('cargo')=='medicine' and op.get('medicine_requires_power') and options and not any(x.get('generator') and x.get('cold_box') for _,x in options):return {'status':'rejected','reason':'Medicine requires powered cold storage; proposed vehicle lacks generator/cold box'}
        if v.get('camp'):
            c=f.entity(v['camp']);allowed=c.get('allowed_vehicle_types')
            if c.get('route_closed') or (allowed is not None and v.get('vehicle_type') and v['vehicle_type'] not in allowed):return {'status':'rejected','reason':'Proposed vehicle violates destination route access restriction'}
        results=validate_rules({item['area']:[v]},[r for r in s['rules'] if r['value'].get('table')==item['area'] and r['value'].get('aggregate','each')=='each'])
        failed=[r for r in results if r['status']=='failed']
        if failed:return {'status':'rejected','reason':dump(failed)}
        return {'status':'needs_review','reason':'Proposal not established as an authorized fact; cannot certify execution from available information'}

def usage(calls):
    fields=('prompt_tokens','completion_tokens','total_tokens');reported={k:sum(c['usage'][k] for c in calls if c.get('usage') and c['usage'].get(k) is not None) for k in fields}
    return {**reported,'unreported_calls':sum(not c.get('usage') or any(c['usage'].get(k) is None for k in fields) for c in calls),'complete':all(c.get('usage') and all(c['usage'].get(k) is not None for k in fields) for c in calls)}
