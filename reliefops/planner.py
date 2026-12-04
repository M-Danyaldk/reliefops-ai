"""Deterministic planners. All operational values originate from extracted facts."""
from collections import defaultdict
from datetime import date,timedelta
from decimal import Decimal, ROUND_FLOOR
from math import ceil, floor, isfinite
import re
from .grounding import blocked_vehicle_types, record_supported_population, vehicle_type
from .calendar_dates import date_order, includes_day, nearest_year
from .rules import applies_on, bound, selected_rules, compare, validate_rules, compile_linear
from .schema import AREAS, Rule
try:
    from ortools.sat.python import cp_model
except ImportError:
    cp_model=None

def number(x):
    if isinstance(x,bool) or not isinstance(x,(int,float)) or x<0 or (isinstance(x,float) and not isfinite(x)):
        raise ValueError(f'Expected finite nonnegative number, got {x!r}')
    return x

def money(x): return Decimal(str(x))
def hm(x):
    h,m=map(int,x.split(':'))
    if not (0<=h<=24 and 0<=m<60 and (h<24 or m==0)): raise ValueError('invalid time')
    return h*60+m

def time_str(x): return f'{x//60:02}:{x%60:02}'

def dates(start,end,duration):
    if not start: return []
    start_yearless=len(start)==5
    end_dated=bool(end and len(end)==10)
    if start_yearless and end_dated:
        first=nearest_year(start,date.fromisoformat(end))
    else:
        first=date.fromisoformat('2000-'+start if start_yearless else start)
    if end:
        last=nearest_year(end,first) if len(end)==5 else date.fromisoformat(end)
        count=(last-first).days+1
        if duration is not None and count!=duration: raise ValueError('operation dates and duration disagree')
    else: count=int(duration or 0)
    if count!=5: raise ValueError('operation must cover five days')
    return [(first+timedelta(days=i)).strftime('%m-%d' if start_yearless and not end_dated else '%Y-%m-%d') for i in range(count)]

class Facts:
    def __init__(self,records): self.records=[r for r in records if r['status'] in ('active','scheduled','historical')]
    def effective_records(self,id,day=None):
        out={}
        for r in self.records:
            if r['entity']!=id: continue
            start=r.get('effective_from')
            if day is not None and start and date_order(start,day)>0: continue
            if day is None and r['status']=='historical': continue
            previous=out.get(r['field'],{}).get('effective_from')
            if day is not None and start and previous and date_order(start,previous)<0: continue
            out[r['field']]=r
        return out
    def entity(self,id,day=None):
        return {field:r['value'] for field,r in self.effective_records(id,day).items()}
    def group(self,prefix,day=None):
        return {id:self.entity(id,day) for id in dict.fromkeys(r['entity'] for r in self.records) if id.startswith(prefix+':')}

class Ledger:
    def __init__(self,funds,days,issue):
        self.funds=funds; self.days=days; self.issue=issue; self.entries=[]
        self.releases={}
        self.known_releases=set()
        for id,f in funds.items():
            commitment=f.get('amount')
            amount=money(number(commitment)) if commitment is not None else None
            releases=f.get('releases')
            if releases is None:
                if amount==0:
                    releases=[]
                elif amount is not None and f.get('available') is True and days:
                    releases=[{'date':days[0],'amount':float(amount)}]
                else:
                    issue('budget',f'{id}: availability or release dates unknown','unknown')
            if releases is not None and amount is not None:
                if sum((money(number(r['amount'])) for r in releases),Decimal(0))>amount:
                    issue('budget',f'{id}: releases exceed commitment')
                    releases=None
                else:
                    self.known_releases.add(id)
            if amount is None:
                issue('budget',f'{id}: commitment amount unknown','unknown')
                releases=None
            self.releases[id]=releases or []
            if not f.get('allowed_areas'): issue('budget',f'{id}: allowed purposes missing','unknown')
    def released(self,id,day): return sum((money(r['amount']) for r in self.releases[id] if date_order(r['date'],day)<=0),Decimal(0))
    def balance(self,id,day):
        # Reserve all commitments already made, including future spending, when scheduling out of order.
        spent=sum((money(x['spent']) for x in self.entries if x['fund']==id),Decimal(0))
        return max(Decimal(0),self.released(id,day)-spent)
    def eligible(self,area): return sorted((i for i,f in self.funds.items() if area in f.get('allowed_areas',[])),key=lambda i:(len(self.funds[i]['allowed_areas']),i))
    def available(self,area,day): return sum((self.balance(i,day) for i in self.eligible(area)),Decimal(0))
    def spend(self,area,day,cost):
        cost=money(cost)
        if cost>self.available(area,day): return False
        for i in self.eligible(area):
            take=min(cost,self.balance(i,day))
            if take>0: self.entries.append({'day':day,'fund':i,'area':area,'spent':float(take)}); cost-=take
            if cost==0: break
        return True
    def rows(self):
        out=[]
        for id,f in self.funds.items():
            for day in self.days:
                released=self.released(id,day)
                spent=sum((money(x['spent']) for x in self.entries if x['fund']==id and date_order(x['day'],day)<=0),Decimal(0))
                entries=[x for x in self.entries if x['fund']==id and x['day']==day]
                for x in entries or [{'day':day,'fund':id,'area':'none','spent':0}]:
                    known=id in self.known_releases
                    out.append({**x,'released':float(released) if known else None,'balance':float(released-spent) if known else None,'committed':f.get('amount'),'allowed_areas':f.get('allowed_areas',[])})
        return out

def summarize_plan(plan,ledger=None):
    """Use saved source facts and allocations to distinguish missing data from zero."""
    summary={**plan['summary']}
    facts=Facts(plan['facts'])
    days=plan['days']
    areas=plan['areas']
    if ledger is None:
        ledger=Ledger(facts.group('fund'),days,lambda *_: None)
    funds=ledger.funds
    amounts=[fund.get('amount') for fund in funds.values()]
    summary['total_funds']=(
        float(sum((money(amount) for amount in amounts),Decimal(0)))
        if amounts and all(amount is not None for amount in amounts) else None
    )
    release_known=bool(funds and days and ledger.known_releases==set(funds))
    summary['funds_released']=(
        float(sum((ledger.released(fund,days[-1]) for fund in funds),Decimal(0))) if release_known else None
    )
    if not release_known and summary['spent']==0:
        summary['spent']=None

    food=areas['food']
    if not days or {row['day'] for row in food}!=set(days):
        summary.update(ration_demand_kg=None,ration_allocated_kg=None,food_cost=None,food_required_cost=None)
    elif any(row.get('price') is None for row in food):
        summary.update(food_cost=None,food_required_cost=None)
    else:
        summary['food_required_cost']=float(sum(money(row['price'])*money(row['demand_kg']) for row in food).quantize(Decimal('.01')))

    if not any(facts.group('camp').values()):
        summary['camps']=None
    start=days[0] if days else None
    operation=facts.entity('operation:main',start)
    if operation.get('volunteer_count') is None and not any(facts.group('volunteer').values()):
        summary['volunteers']=None
    transport_unknown=any(issue['area']=='transport' and issue['kind']=='unknown' for issue in plan['issues'])
    if not areas['transport'] and (not days or not facts.group('vehicle') or transport_unknown):
        summary.update(transport_trips=None,transport_cost=None)
    return summary

def normalize_saved_plan(plan):
    if plan is None: return None
    facts=Facts(plan['facts'])
    ledger=Ledger(facts.group('fund'),plan['days'],lambda *_: None)
    camps=facts.group('camp')
    areas={**plan['areas'],'shelter':[
        {**row,'capacity':None,'remaining_capacity':None} if camps.get(row['camp'],{}).get('capacity') is None else row
        for row in plan['areas']['shelter']
    ],'food':[
        {**row,'cost':None} if row.get('price') is None else row for row in plan['areas']['food']
    ],'budget':[
        row if row['fund'] in ledger.known_releases else {**row,'released':None,'balance':None}
        for row in plan['areas']['budget']
    ]}
    summary=plan['summary'] if 'funds_released' in plan['summary'] else summarize_plan(plan,ledger)
    rule_areas=rule_sections(plan.get('rules',[]))
    issues=[
        {**issue,'area':rule_areas.get(issue['reason'].partition(':')[0],'rules')}
        if issue['area']=='rules' else issue for issue in plan['issues']
    ]
    return {**plan,'areas':areas,'summary':summary,'issues':issues}

def rule_sections(rules):
    return {
        item['id']:'shifts' if item['value']['table']=='volunteer_hours'
        else item['value']['table'] if item['value']['table'] in AREAS else 'rules'
        for item in rules
    }

def delivery_allowed(day,kind,camp,operation):
    return kind!='food' or not any(includes_day(source.get('food_delivery_blocked_days',[]),day) for source in (operation,camp))

def vehicle_can_access(day,camp_id,camp,vehicle):
    kind=vehicle_type(vehicle.get('type',''))
    allowed=camp.get('allowed_vehicle_types')
    blocked=camp.get('blocked_vehicle_types',[])
    destinations=vehicle.get('allowed_camps')
    days=vehicle.get('available_days')
    return (bool(camp) and not camp.get('route_closed')
            and not any(kind==vehicle_type(v) for v in blocked)
            and (allowed is None or any(kind==vehicle_type(v) for v in allowed))
            and (destinations is None or camp_id in destinations)
            and (days is None or includes_day(days,day)))

def transport_hold(day,camp,vehicle,kind,unknowns):
    for claim in unknowns:
        evidence=claim.get('evidence','')
        entity=claim.get('entity','')
        area=claim.get('area')
        if claim.get('requirement') or area not in ('transport','medical') or not re.search(r'\b(?:must|may not|cannot|unavailable|broken down|forbidden|prohibited|banned|no .{0,50}(?:may|allowed|permitted)|requires)\b', evidence, re.I):
            continue
        if claim.get('effective_from') and date_order(day,claim['effective_from'])<0:
            continue
        if entity.startswith('vehicle:') and entity!=vehicle:
            continue
        if entity.startswith('camp:') and entity!=camp:
            continue
        if kind!='medicine' and re.search(r'\b(?:medicines?|cold (?:box|chain))\b',evidence,re.I) and not re.search(r'\b(?:food|rations?|bedding)\b',evidence,re.I):
            continue
        return claim.get('id')
    return None

def build_plan(records,rules,unknowns=()):
    tables={a:[] for a in AREAS}; tables['volunteer_hours']=[]
    issues=[]; decisions=[]
    def issue(area,reason,kind='violation'): issues.append({'area':area,'reason':reason,'kind':kind})
    def need(obj,k,area):
        if k not in obj or obj[k] is None: issue(area,f'Missing {k}','unknown'); return None
        return obj[k]
    f=Facts(records); op=f.entity('operation:main'); camps=f.group('camp'); funds=f.group('fund')
    try: days=dates(op.get('start_date'),op.get('end_date'),op.get('duration_days'))
    except (ValueError,TypeError) as e: days=[]; issue('reading',str(e))
    if not days: issue('reading','Operation dates not established','unknown')
    # Use date-effective operational facts for the beginning of the operation.
    if days: op=f.entity('operation:main',days[0])
    daily_facts={day:f.entity('operation:main',day) for day in days}
    transport_camps={day:f.group('camp',day) for day in days}
    transport_fleets={day:f.group('vehicle',day) for day in days}
    shelter_rules=[]
    for item in rules:
        rule=Rule.model_validate(item['value'])
        if rule.table!='shelter':
            continue
        applicable=[day for day in days if applies_on(item,rule,day)]
        if applicable and len(applicable)!=len(days):
            issue('shelter',f'Rule {item["id"]} changes during the operation. The shelter allocation covers all days and needs review.','unknown')
        if not days or days[0] in applicable:
            shelter_rules.append(item)
    families=need(op,'families','shelter'); size=op.get('people_per_family'); people=op.get('population')
    day=days[0] if days else None
    reported=f.effective_records('operation:main',day).get('population')
    if reported and not record_supported_population(reported):
        people=None
    if families is not None: families=int(number(families))
    if people is None and size is not None and families is not None: people=ceil(number(size)*families)
    if people is None: issue('shelter','Population cannot be calculated','unknown')
    if not camps: issue('shelter','No camps established','unknown')
    if not funds: issue('budget','No donor funds established','unknown')
    ledger=Ledger(funds,days,issue)
    # Shelter: integer family allocation, estimated family size; solver respects explicit row bounds.
    if people is not None and families is not None and families>0 and camps:
        rows=[]; capacities=[]
        for id,c in camps.items():
            cap=int(number(c.get('capacity',0)))
            if 'capacity' not in c: issue('shelter',f'{id}: capacity missing','unknown')
            row={'camp':id,'capacity':cap,'name':c.get('name',id),'people':0,'families':0,'women_children':0,'women_children_capacity':c.get('women_children_capacity')}
            rule_row={**row,'day':days[0] if days else None}
            lo,hi=bound(shelter_rules,'shelter',rule_row,'people',0,cap)
            rows.append((row,lo,hi)); capacities.append(cap)
        if cp_model:
            model=cp_model.CpModel(); pv=[]; fv=[]; wv=[]
            fraction=op.get('women_children_fraction'); women=ceil(people*fraction) if fraction is not None else None
            for i,(row,lo,hi) in enumerate(rows):
                p=model.NewIntVar(0,row['capacity'],f'p{i}'); n=model.NewIntVar(0,families,f'f{i}'); w=model.NewIntVar(0,row['capacity'],f'w{i}')
                model.Add(p>=lo); model.Add(p<=hi); model.Add(w<=p)
                if size is not None and float(size).is_integer() and people==families*int(size): model.Add(p==n*int(size))
                else: model.Add(p*families>=n*people-families); model.Add(p*families<=n*people+families)
                if row['women_children_capacity'] is not None: model.Add(w<=int(row['women_children_capacity']))
                for fld,var,upper in [('families',n,families),('women_children',w,row['capacity'])]:
                    rule_row={**row,'day':days[0] if days else None}
                    a,b=bound(shelter_rules,'shelter',rule_row,fld,0,upper); model.Add(var>=a); model.Add(var<=b)
                pv.append(p);fv.append(n);wv.append(w)
            model.Add(sum(pv)<=people);model.Add(sum(fv)<=families)
            compile_linear(model,'shelter',[{**row,'day':days[0] if days else None} for row,_,_ in rows],{'people':pv,'families':fv,'women_children':wv},shelter_rules)
            if women is not None: model.Add(sum(wv)<=women); model.Add(sum(pv)-sum(wv)<=people-women)
            else: model.Add(sum(wv)==0)
            priority=[int(camps[row['camp']].get('priority',0)) for row,_,_ in rows];offset=min(priority,default=0);priority=[p-offset for p in priority];scale=(max(priority,default=0)+1)*max(people,1)+families+1
            model.Maximize(sum(pv)*scale+sum(p*priority[i] for i,p in enumerate(pv))+sum(fv));solver=cp_model.CpSolver();solver.parameters.max_time_in_seconds=2;solver.parameters.num_search_workers=1
            status=solver.Solve(model)
            if status in (cp_model.OPTIMAL,cp_model.FEASIBLE):
                for i,(row,_,_) in enumerate(rows): row.update(people=solver.Value(pv[i]),families=solver.Value(fv[i]),women_children=solver.Value(wv[i]))
            else: issue('shelter','No feasible shelter assignment found')
        else:
            # Safe deterministic fallback, not a proof of optimality.
            remaining=families; rem_people=people; rem_women=ceil(people*op.get('women_children_fraction',0))
            for row,lo,hi in sorted(rows,key=lambda x:-camps[x[0]['camp']].get('priority',0)):
                n=min(remaining, floor(hi/(size or people/families))); p=min(rem_people,ceil(n*(size or people/families)))
                w=min(rem_women,p,row['women_children_capacity'] if row['women_children_capacity'] is not None else p)
                row.update(people=p,families=n,women_children=w);remaining-=n;rem_people-=p;rem_women-=w
        for row,_,_ in rows:
            row['remaining_capacity']=row['capacity']-row['people']; row['separate_section']=bool(op.get('separate_women_children') or camps[row['camp']].get('separate_women_children')); row['other_people']=row['people']-row['women_children']; tables['shelter'].append(row)
            if camps[row['camp']].get('capacity') is None:
                row.update(capacity=None,remaining_capacity=None)
        if sum(x['people'] for x in tables['shelter'])!=people or sum(x['families'] for x in tables['shelter'])!=families:
            issue('shelter',f'{people-sum(x["people"] for x in tables["shelter"])} people and {families-sum(x["families"] for x in tables["shelter"])} families remain without a confirmed shelter placement')
        if any(row['separate_section'] for row,_,_ in rows) and op.get('women_children_fraction') is None: issue('shelter','Women/children demographic share unknown','unknown')
        if op.get('women_children_fraction') is not None and sum(x['women_children'] for x in tables['shelter'])!=ceil(people*op['women_children_fraction']): issue('shelter','Women/children allocation incomplete')
    shelter=tables['shelter']; bedding=op.get('bedding_cost_per_family'); bedding_cost=None
    if families is not None and days:
        if bedding is None: issue('shelter','Bedding price missing','unknown')
        else:
            bedding_cost=money(number(bedding))*families
            if not ledger.spend('shelter',days[0],bedding_cost): issue('shelter','Insufficient released shelter funds for bedding')
    # Food: day-specific prices, fair round-robin ration allocation, independent restricted pools.
    stock=op.get('food_stock_kg')
    if stock is not None:
        stock=money(number(stock));reserve=op.get('food_reserve_fraction',0)
        if reserve:stock*=1-money(number(reserve))
    elif op.get('food_reserve_fraction'):issue('food','Emergency stock reserve cannot be calculated: stock quantity unknown','unknown')
    if families is not None:
        targets=shelter or [{'camp':'unassigned','families':families}]
        unassigned=families-sum(x['families'] for x in targets)
        if unassigned>0:
            targets=targets+[{'camp':'unassigned','families':unassigned}]
        for day in days:
            daily=daily_facts[day];price=daily.get('ration_price_per_kg')
            ration=daily.get('ration_kg_per_family_day')
            if ration is None:
                issue('food',f'{day}: daily ration quantity missing','unknown')
                continue
            ration=money(number(ration))
            if price is None:
                issue('food',f'{day}: price missing; purchasing cannot be confirmed','unknown')
                for target in targets:
                    demand=float(ration*target['families'])
                    tables['food'].append({'day':day,'camp':target['camp'],'families':target['families'],'demand_kg':demand,'allocated_kg':0,'price':None,'cost':None,'shortfall_kg':demand})
                continue
            price=money(number(price)); demand=ration*families
            limit=ledger.available('food',day)/price if price else demand
            if stock is not None: limit=min(limit,stock)
            allocs=[]
            tiers=defaultdict(list)
            for target in targets:
                camp=transport_camps[day].get(target['camp'])
                if camp and delivery_allowed(day,'food',camp,daily):
                    tiers[camp.get('priority',0)].append(target)
            tier_alloc={};remaining_limit=max(Decimal(0),limit)
            for priority in sorted(tiers,reverse=True):
                total=sum((money(ration)*t['families'] for t in tiers[priority]),Decimal(0));take=min(total,remaining_limit)
                for target in tiers[priority]:tier_alloc[target['camp']]=take*money(ration)*target['families']/total if total else Decimal(0)
                remaining_limit-=take
            for s in targets:
                needkg=money(ration)*s['families']; row={'day':day,'camp':s['camp'],'families':s['families'],'demand_kg':float(needkg),'price':float(price)}
                lo,hi=bound(rules,'food',row,'allocated_kg',0,int(needkg))
                # 0.001 kg precision, equal proportion per camp when limited.
                alloc=min(needkg,money(hi) if hi<int(needkg) else needkg,tier_alloc.get(s['camp'],Decimal(0))).quantize(Decimal('.001'),rounding=ROUND_FLOOR)
                if alloc<lo: issue('food',f'{day} {s["camp"]}: minimum allocation unmet')
                allocs.append((row,alloc))
            for row,alloc in allocs:
                cost=(alloc*price).quantize(Decimal('.01'))
                if not ledger.spend('food',day,cost): alloc=Decimal(0);cost=Decimal(0)
                if stock is not None: stock-=alloc
                row.update(allocated_kg=float(alloc),cost=float(cost),shortfall_kg=float(money(row['demand_kg'])-alloc)); tables['food'].append(row)
                if row['shortfall_kg']>0:
                    camp=transport_camps[day].get(row['camp'])
                    reason='; no confirmed delivery destination' if not camp else '; delivery is prohibited and no earlier stock allocation was verified' if not delivery_allowed(day,'food',camp,daily) else ''
                    issue('food',f'{day} {row["camp"]}: ration shortfall {row["shortfall_kg"]} kg{reason}')
    decisions.append({'reason':'Shortage policy: explicit camp priority tiers first, proportional family ration allocation within equal-priority tiers; dedicated donor pools before shared pools; safety constraints before cost. Explicit supported input rules override defaults.'})
    # Medical supply demand charged once; daily doctor coverage shown separately.
    def doctors_on(day):
        named_doctors={id:d for id,d in f.group('doctor',day).items() if d}
        available=[{'name':d.get('name',id),'start':d.get('start_time'),'end':d.get('end_time')} for id,d in named_doctors.items() if d.get('available_days') is None or includes_day(d['available_days'],day)]
        daily=daily_facts[day]
        if not named_doctors and (daily.get('doctor_name') or daily.get('doctor_end_time')):available=[{'name':daily.get('doctor_name'),'start':daily.get('doctor_start_time'),'end':daily.get('doctor_end_time')}]
        return available
    doctor_coverage={day:doctors_on(day) for day in days}
    for day,doctor_windows in doctor_coverage.items():
        if not any(row['people'] for row in shelter):
            continue
        if not doctor_windows:
            issue('medical',f'{day}: no doctor available','unknown')
        elif not any(valid_doctor_window(window) for window in doctor_windows):
            issue('medical',f'{day}: no doctor has confirmed start and end times','unknown')
    medprice=op.get('medicine_cost_per_person'); medical_cost=None
    if people is not None and days:
        if medprice is None: issue('medical','Medicine pack price missing','unknown')
        else:
            medprice=money(number(medprice));medical_cost=medprice*people
            remaining=people if not medprice else min(people,int(ledger.available('medical',days[0])/medprice))
            for s in shelter:
                packs=min(remaining,s['people']);remaining-=packs;cost=medprice*packs;ledger.spend('medical',days[0],cost)
                if packs<s['people']: issue('medical',f'{s["camp"]}: medicine shortage')
                for day in days:
                    daily=daily_facts[day]
                    tables['medical'].append({'day':day,'camp':s['camp'],'people':s['people'],'packs':packs if day==days[0] else 0,'cost':float(cost) if day==days[0] else 0,'doctor_start':daily.get('doctor_start_time'),'doctor_end':daily.get('doctor_end_time'),'doctor':daily.get('doctor_name'),'doctor_availability':doctor_coverage[day],'powered_cold_chain_required':daily.get('medicine_requires_power')})
    # Transport: known cargo only. Never invent bedding/medicine weight or route/transfer capability.
    cargo=[]
    for row in tables['food']:
        if row['allocated_kg']>0: cargo.append((row['day'],row['camp'],'food',row['allocated_kg']))
    for label,weightkey,qtykey,rows in [('bedding','bedding_weight_kg','families',shelter),('medicine','medicine_weight_kg','packs',[x for x in tables['medical'] if days and x['day']==days[0]])]:
        if rows and days:
            if op.get(weightkey) is None: issue('transport',f'{label} cargo weight is unknown; transport cannot be certified','unknown')
            else:
                for x in rows:
                    if x[qtykey]: cargo.append((days[0],x['camp'],label,x[qtykey]*number(op[weightkey])))
    trips=defaultdict(int)
    def cargo_priority(x):
        day,camp,kind,_=x;c=transport_camps[day].get(camp,{})
        powered=kind=='medicine' and daily_facts[day].get('medicine_requires_power')
        eligible=sum(1 for v in transport_fleets[day].values() if vehicle_can_access(day,camp,c,v) and (not powered or (v.get('generator') and v.get('cold_box'))))
        return (day,eligible,0 if kind=='medicine' else 1,camp)
    # Most restricted destinations/cargo first, preserving scarce specialized vehicles.
    for day,camp,kind,kg in sorted(cargo,key=cargo_priority):
        c=transport_camps[day].get(camp)
        if not c:
            issue('transport',f'{day}: {kg} kg {kind} requires a confirmed delivery destination')
            continue
        if not delivery_allowed(day,kind,c,daily_facts[day]):
            issue('transport',f'{day} {camp}: {kind} delivery prohibited')
            continue
        powered=kind=='medicine' and daily_facts[day].get('medicine_requires_power')
        options=[]
        for vid,v in transport_fleets[day].items():
            cap=number(v.get('capacity_kg',0));cost=v.get('cost_per_trip');typ=v.get('type')
            if not cap or cost is None or not v.get('count'): continue
            if not vehicle_can_access(day,camp,c,v): continue
            if transport_hold(day,camp,vid,kind,unknowns): continue
            if powered and not(v.get('generator') and v.get('cold_box')): continue
            row={'day':day,'camp':camp,'vehicle':vid,'type':typ,'cargo':kind,'capacity_kg':cap,'cost':cost,'generator':v.get('generator',False),'cold_box':v.get('cold_box',False),'start_time':None,'end_time':None,'availability_start':v.get('available_from'),'availability_end':v.get('available_until'),'route':c.get('route')}
            # Enforce row eligibility rules before trip allocation, including allowed sets.
            blocked=False
            for r in selected_rules(rules,'transport',row):
                if r.aggregate=='each' and r.field not in ('load_kg','start_time','end_time'):
                    try: blocked |= not compare(row.get(r.field),r.op,r.value)
                    except (ValueError,TypeError): blocked=True
            if blocked: continue
            # A window is not a travel duration. Schedule only when a trip duration is established.
            if v.get('trip_duration_minutes') is not None and v.get('available_from') is not None and v.get('available_until') is not None:
                a=hm(v['available_from'])+(trips[(day,vid)]//v['count'])*int(v['trip_duration_minutes']);b=a+int(v['trip_duration_minutes'])
                if b>hm(v['available_until']):continue
                row.update(start_time=time_str(a),end_time=time_str(b))
            lo,hi=bound(rules,'transport',row,'load_kg',0,int(cap))
            if hi>0: options.append((float(cost)/hi,vid,row,lo,hi,v))
        remaining=money(kg)
        while remaining>0:
            candidates=[]
            for _,vid,row,lo,hi,v in options:
                maxtrips=v.get('max_trips_per_day'); used=trips[(day,vid)]
                if maxtrips is not None and used>=maxtrips*v['count']: continue
                if maxtrips is None and used>=v['count']: continue # conservative one trip per vehicle/day unless established
                row=dict(row)
                if v.get('trip_duration_minutes') is not None and v.get('available_from') is not None and v.get('available_until') is not None:
                    a=hm(v['available_from'])+(used//v['count'])*int(v['trip_duration_minutes']);b=a+int(v['trip_duration_minutes'])
                    if b>hm(v['available_until']):continue
                    row.update(start_time=time_str(a),end_time=time_str(b))
                invalid_time=False
                for r in selected_rules(rules,'transport',row):
                    if r.aggregate=='each' and r.field in ('start_time','end_time'):
                        try:invalid_time |= not compare(row.get(r.field),r.op,r.value)
                        except (ValueError,TypeError):invalid_time=True
                if invalid_time:continue
                load=min(remaining,money(hi))
                if load<lo or money(row['cost'])>ledger.available('transport',day): continue
                candidates.append((money(row['cost'])/load, -load,vid,row,load))
            if not candidates: issue('transport',f'{day} {camp}: {remaining} kg {kind} not assigned (capacity, route, equipment, trip availability or funds)');break
            _,_,vid,row,load=min(candidates,key=lambda x:x[:3]); ledger.spend('transport',day,row['cost']); trips[(day,vid)]+=1
            tables['transport'].append({**row,'load_kg':float(load),'trip':trips[(day,vid)]});remaining-=load
    # Check cold chain route existence independently even when weight unknown.
    if days and daily_facts[days[0]].get('medicine_requires_power'):
        medical_day=days[0]
        for s in shelter:
            if not s['people']: continue
            camp=transport_camps[medical_day].get(s['camp'],{})
            if not any(v.get('count') and v.get('generator') and v.get('cold_box') and vehicle_can_access(medical_day,s['camp'],camp,v) and not transport_hold(medical_day,s['camp'],vid,'medicine',unknowns) for vid,v in transport_fleets[medical_day].items()):
                issue('transport',f'{s["camp"]}: no confirmed route for powered cold-chain medicine')
    # Shifts: CP-SAT assigns volunteers, respects daily hours, eligibility and shift bounds.
    named=f.group('volunteer'); count=op.get('volunteer_count'); volunteers=list(named)
    if count is not None: volunteers += [f'V{i+1:03d}' for i in range(max(0,int(number(count))-len(named)))]
    if not volunteers: issue('shifts','Volunteer availability missing','unknown')
    for day in days:
        daily=daily_facts[day]
        try:
            start=hm(daily['open_time']);end=hm(daily['close_time']); length=int(number(daily['shift_hours'])*60); maxminutes=int(number(daily['max_work_hours'])*60)
            if length<=0 or end<=start: raise ValueError('invalid shift window')
        except (KeyError,ValueError,TypeError) as e: issue('shifts',f'{day}: shift configuration missing or invalid: {e}','unknown');continue
        rows=[]
        for cid,c in camps.items():
            for idx,a in enumerate(range(start,end,length)):
                b=min(a+length,end); minimum=c.get('minimum_staff',daily.get('min_volunteers_per_shift'))
                if minimum is None: issue('shifts',f'{cid}: minimum staffing unknown','unknown');minimum=0
                row={'day':day,'camp':cid,'shift':idx+1,'start':time_str(a),'end':time_str(b),'required':minimum,'staff':0,'volunteers':[],'doctor_end':daily.get('doctor_end_time'),'doctor_start':daily.get('doctor_start_time'),'doctor_availability':doctor_coverage[day]}
                lo,hi=bound(rules,'shifts',row,'staff',int(minimum),len(volunteers));rows.append((row,a,b,lo,hi))
        if cp_model and volunteers:
            model=cp_model.CpModel();var={}; short=[]; staff_vars=[]
            for j,(row,a,b,lo,hi) in enumerate(rows):
                for i,v in enumerate(volunteers):
                    x=model.NewBoolVar(f'x{i}_{j}');var[i,j]=x
                    attr=named.get(v,{})
                    if attr.get('available_days') is not None and not includes_day(attr['available_days'],day):model.Add(x==0)
                    for r in selected_rules(rules,'shifts',row):
                        if r.aggregate=='each' and r.field=='volunteer_gender':
                            try: allowed=compare(attr.get('gender'),r.op,r.value)
                            except (ValueError,TypeError): allowed=False
                            if not allowed:model.Add(x==0)
                n=model.NewIntVar(0,len(volunteers),f'staff{j}');model.Add(n==sum(var[i,j] for i in range(len(volunteers))));staff_vars.append(n); missing=model.NewIntVar(0,max(0,lo),f'miss{j}');model.Add(n+missing>=lo);model.Add(n<=max(0,hi));short.append(missing)
            compile_linear(model,'shifts',[x[0] for x in rows],{'staff':staff_vars},rules)
            for i,v in enumerate(volunteers):
                model.Add(sum(var[i,j]*(b-a) for j,(_,a,b,_,_) in enumerate(rows))<=min(maxminutes,int(named.get(v,{}).get('max_work_hours',maxminutes/60)*60)))
                for j,(_,a,b,_,_) in enumerate(rows):
                    for k,(_,c,d,_,_) in enumerate(rows[:j]):
                        if a<d and c<b:model.Add(var[i,j]+var[i,k]<=1)
            model.Minimize(sum(short)*(len(rows)*len(volunteers)+1)+sum(var.values()));solver=cp_model.CpSolver();solver.parameters.max_time_in_seconds=1;solver.parameters.num_search_workers=1
            status=solver.Solve(model)
            if status in (cp_model.OPTIMAL,cp_model.FEASIBLE):
                for j,(row,*_) in enumerate(rows):row['volunteers']=[v for i,v in enumerate(volunteers) if solver.Value(var[i,j])]
            else:issue('shifts',f'{day}: solver could not assign volunteers')
        else:
            hours=defaultdict(int); intervals=defaultdict(list)
            for row,a,b,lo,hi in rows:
                for v in volunteers:
                    if len(row['volunteers'])>=min(lo,hi):break
                    if hours[v]+b-a>maxminutes or any(a<d and c<b for c,d in intervals[v]):continue
                    if named.get(v,{}).get('available_days') is not None and not includes_day(named[v]['available_days'],day):continue
                    row['volunteers'].append(v);hours[v]+=b-a;intervals[v].append((a,b))
        hours=defaultdict(int)
        for row,a,b,lo,hi in rows:
            row['staff']=len(row['volunteers']);row['shortfall']=max(0,lo-row['staff']);tables['shifts'].append(row)
            for v in row['volunteers']:hours[v]+=b-a
            if row['shortfall']:issue('shifts',f'{day} {row["camp"]} shift {row["shift"]}: {row["shortfall"]} volunteers missing')
        tables['volunteer_hours'] += [{'day':day,'volunteer':v,'hours':hours[v]/60} for v in volunteers]
    tables['budget']=ledger.rows()
    # Independent post-plan validation.
    issues.extend(independent_validation(tables,daily_facts,transport_camps,transport_fleets,funds))
    rule_tables={**tables,'shelter':[{**row,'day':days[0] if days else None} for row in shelter]}
    results=validate_rules(rule_tables,[r for r in rules if r['value']['table']!='shelter']+shelter_rules,days)
    rule_areas=rule_sections(rules)
    for r in results:
        if r['status']!='passed': issue(rule_areas[r['rule']],f'{r["rule"]}: {r["reason"]}', 'unknown' if r['status']=='unknown' else 'violation')
    for x in unknowns:
        if x.get('requirement')=='first_day_arrival':
            reasons=[]
            status='passed'
            for kind in x['cargo']:
                count=people if kind=='medicine' else families
                weight=op.get(f'{kind}_weight_kg')
                if not days or count is None or weight is None:
                    reasons.append(f'Cannot verify first-day {kind}: date, quantities or cargo weight missing')
                    if status=='passed':
                        status='unknown'
                    continue
                required=money(count)*money(weight)
                delivered=sum(money(row['load_kg']) for row in tables['transport'] if row['cargo']==kind and row['day']==days[0])
                if delivered<required:
                    status='failed'
                    reasons.append(f'First-day {kind} delivery covers {delivered} kg of {required} kg required')
            reason='; '.join(reasons) or 'All required cargo is scheduled on the first operation day'
            if reasons:
                issue('transport',reason,'unknown' if status=='unknown' else 'violation')
            results.append({'rule':x['id'],'source':x['message_id'],'status':status,'reason':reason,'evidence':x['evidence']})
            continue
        issue(x.get('area','reading'),x.get('reason','Unresolved claim'),'unknown')
        results.append({'rule':x['id'],'source':x['message_id'],'status':'unknown','reason':x.get('reason','Unresolved claim'),'evidence':x.get('evidence','')})
    if any(not tables[a] for a in AREAS): issue('reading','At least one planning area lacks data','unknown')
    totals={'families':families,'people':people,'camps':len(camps),'ration_demand_kg':sum(x['demand_kg'] for x in tables['food']),'ration_allocated_kg':sum(x['allocated_kg'] for x in tables['food']),'food_cost':round(sum(x['cost'] or 0 for x in tables['food']),2),'bedding_cost':float(bedding_cost) if bedding_cost is not None else None,'medicine_cost':float(medical_cost) if medical_cost is not None else None,'transport_trips':len(tables['transport']),'transport_cost':round(sum(x['cost'] for x in tables['transport']),2),'total_funds':None,'spent':round(sum(x['spent'] for x in tables['budget']),2),'volunteers':len(volunteers)}
    for area in AREAS:
        evidence=[r['message_id'] for r in records if r['area'] in (area,'reading') and r['status'] in ('active','historical')]
        decisions.append({'area':area,'source_messages':sorted(set(evidence)),'rule_ids':[r['id'] for r in rules if r['area']==area],'reason':f'{area.title()} plan calculated from active source facts and checked against applicable constraints.','rows':len(tables[area])})
    plan={'status':'infeasible_or_violations' if any(x['kind']=='violation' for x in issues) else 'needs_review' if issues else 'valid','days':days,'summary':totals,'areas':tables,'issues':issues,'constraint_results':results,'decisions':decisions,'facts':records,'rules':rules,'solver':'OR-Tools CP-SAT' if cp_model else 'deterministic fallback (OR-Tools unavailable)'}
    plan['summary']=summarize_plan(plan,ledger)
    return plan

def valid_doctor_window(window):
    try:
        return hm(window['start'])<hm(window['end'])
    except (AttributeError, TypeError, ValueError):
        return False

def independent_validation(tables,daily_facts,transport_camps,transport_fleets,funds):
    out=[]
    def bad(area,reason): out.append({'area':area,'reason':reason,'kind':'violation'})
    for r in tables['shelter']:
        if not 0<=r['people']<=(r['capacity'] if r['capacity'] is not None else 0):bad('shelter',f'{r["camp"]}: capacity exceeded')
        if not 0<=r['women_children']<=r['people']:bad('shelter','Invalid separate section size')
    for r in tables['food']:
        if not 0<=r['allocated_kg']<=r['demand_kg']:bad('food','Invalid ration allocation')
    for r in tables['transport']:
        day=r['day']
        v=transport_fleets[day][r['vehicle']];c=transport_camps[day].get(r['camp'],{})
        if not 0<r['load_kg']<=v['capacity_kg']:bad('transport','Vehicle weight limit violated')
        if not vehicle_can_access(day,r['camp'],c,v):bad('transport','Unknown destination, closed route or unavailable vehicle')
        if not delivery_allowed(day,r['cargo'],c,daily_facts[day]):bad('transport','Prohibited delivery scheduled')
        if r['cargo']=='medicine' and daily_facts[day].get('medicine_requires_power') and not(v.get('generator') and v.get('cold_box')):bad('transport','Powered cold chain violated')
    for r in tables['budget']:
        if (r['balance'] is not None and r['balance']<0) or (r['spent'] and r['area'] not in funds[r['fund']].get('allowed_areas',[])):bad('budget','Restricted donor pool or release violated')
    busy=defaultdict(list)
    for r in tables['shifts']:
        if len(set(r['volunteers']))!=r['staff'] or r['staff']<r['required']:bad('shifts','Minimum staffing or unique assignment violated')
        for v in r['volunteers']:
            a,b=hm(r['start']),hm(r['end']);key=(r['day'],v)
            if any(a<d and c<b for c,d in busy[key]):bad('shifts',f'{v}: overlapping shifts')
            busy[key].append((a,b))
    for key,intervals in busy.items():
        if sum(b-a for a,b in intervals)>daily_facts[key[0]].get('max_work_hours',0)*60:bad('shifts',f'{key}: daily hours exceeded')
    return out
