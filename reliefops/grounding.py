"""Deterministic checks for evidence behind high-impact operational claims."""
import re
from decimal import Decimal
from datetime import date
from calendar import month_abbr, month_name
from .calendar_dates import valid_day

UNVERIFIED_CITATION = 'The extracted citation could not be found in the original message; this claim was not applied'


SMALL_NUMBERS = dict(zip(
    'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split(),
    range(20),
))
SMALL_NUMBERS.update(zip('sifr aik do teen chaar paanch chhay saat aath nau das gyarah barah'.split(), range(13)))
SMALL_NUMBERS['ek'] = 1
SMALL_NUMBERS['char'] = 4
SMALL_NUMBERS['panch'] = 5
TENS = dict(zip('twenty thirty forty fifty sixty seventy eighty ninety'.split(), range(20, 100, 10)))
SCALES = {'hundred': 100, 'thousand': 1000, 'lakh': 100000, 'lac': 100000, 'million': 1000000, 'crore': 10000000}
NUMBER_WORDS = '|'.join((*SMALL_NUMBERS, *TENS, *SCALES))
DIGITS = r'-?(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?'
NUMBER = rf'(?<![\w.])(?:(?:{DIGITS})(?:\s+(?:thousand|lakh|lac|million|crore))?|(?:{NUMBER_WORDS})(?:(?:[ -]+)(?:{NUMBER_WORDS}|and))*)(?![\w.])'
FAMILIES = r'famil(?:y|ies)|khandaan|khandan|gharane'
PEOPLE = r'people|persons?|residents?|individuals?|log|afraad|afrad'
WEIGHT = r'kg|kilos?|kilogram(?:s|mes?)?|tonnes?|metric tons?'
CURRENCY = r'pkr|rs\.?|rupees?|rupey|rupay|rupeay|rupaye'
VEHICLES = r'(?:\b(?:trucks?|pick[- ]?ups?|vans?|buses?|tractors?|trailers?|ambulances?|motorcycles?|boats?))\b'
UNCONFIRMED = re.compile(r'\b(?:unverified|unconfirmed|rumou?r|allegedly|shayad|suna hai|maybe|pending confirmation|confirmation (?:baad|pending)|cannot provide (?:the |an? )?original|no original (?:notice|source|record))\b', re.I)
RELEASED = r'\b(?:releas(?:ed|e|es)|receiv(?:ed|e)|disburs(?:ed|e)|paid|already held|in (?:our |the )?account)\b'
UNAVAILABLE = r'\b(?:unavailable|broke down|broken down|out of service|off the road|not available|cannot operate|grounded|become unusable|withdrawn)\b'
REOPENED = r'\b(?:repaired|back in service|returned to service|available again|now available|restored)\b'
SCOPED_BLOCK = rf'(?P<vehicles>{VEHICLES}(?:\s*(?:,|and|or|aur)\s*{VEHICLES})*)\s+(?:(?:are|is)\s+)?(?:cannot\b|can not\b|may not\b|must not\b|are not\b|forbidden\b|banned\b|prohibited\b|not allowed\b)'
CURRENCY_FIELDS = {'amount','ration_price_per_kg','bedding_cost_per_family','medicine_cost_per_person','cost_per_trip'}
UNIT_FIELDS={
    'families':FAMILIES, 'population':PEOPLE, 'capacity':PEOPLE, 'women_children_capacity':PEOPLE,
    'people_per_family':PEOPLE, 'capacity_kg':WEIGHT, 'food_stock_kg':WEIGHT,
    'ration_kg_per_family_day':WEIGHT, 'bedding_weight_kg':WEIGHT, 'medicine_weight_kg':WEIGHT,
    'duration_days':r'days?', 'shift_hours':r'hours?|ghant(?:ay|e)', 'max_work_hours':r'hours?|ghant(?:ay|e)',
    'volunteer_count':r'volunteers?', 'min_volunteers_per_shift':r'volunteers?', 'minimum_staff':r'volunteers?|people|staff',
    'count':VEHICLES, 'max_trips_per_day':r'trips?', 'trip_duration_minutes':r'minutes?|mins?',
}


def quantity(text):
    tokens = re.findall(rf'{DIGITS}|[a-z]+', text.lower())
    total = group = Decimal(0)
    for token in tokens:
        if re.fullmatch(DIGITS, token):
            group += Decimal(token.replace(',', ''))
        elif token in SCALES:
            scaled = (group or Decimal(1)) * SCALES[token]
            if token == 'hundred':
                group = scaled
            else:
                total += scaled
                group = Decimal(0)
        elif token != 'and':
            group += SMALL_NUMBERS.get(token, TENS.get(token, 0))
    return total + group


def exact_source_quote(quotation,raw):
    if quotation and quotation in raw:
        return quotation
    parts=re.split(r'\s*(?:\.\.\.|…)\s*',quotation.strip())
    if not all(parts):
        return None
    escaped=[r'\s+'.join(re.escape(word) for word in part.split()) for part in parts]
    matches=list(re.finditer(r'[^.;\r\n]{0,100}?'.join(escaped),raw))
    return matches[0].group() if len(matches)==1 else None


def quantities(text, unit):
    pattern = rf'(?P<amount>{NUMBER})\s*(?:-\s*)?(?P<unit>{unit})(?!\w)'
    for match in re.finditer(pattern, text, re.I):
        yield quantity(match['amount']), match['unit'].lower()


def money_values(text):
    yield from (value for value, _ in quantities(text, CURRENCY))
    pattern = rf'(?<!\w)(?:{CURRENCY})\s*(?P<amount>{NUMBER})'
    yield from (quantity(match['amount']) for match in re.finditer(pattern, text, re.I))


def ration_prices(text):
    amounts=set(money_values(text))
    basis=re.search(rf'(?:/|per\b|fi\b)\s*(?P<weight>{NUMBER})\s*(?:{WEIGHT})(?!\w)',text,re.I)
    divisor=quantity(basis['weight']) if basis else Decimal(1)
    values={amount/divisor for amount in amounts} if divisor>0 else set()
    if re.search(r'\b(?:free ration|ration is free|ration is donated at no cost)\b',text,re.I):
        values.add(Decimal(0))
    return values


def unit_values(text, unit):
    return {value*1000 if unit==WEIGHT and 'ton' in label else value for value,label in quantities(text,unit)}


def normalize_number(field,value,evidence):
    if not isinstance(value,str):
        return value
    if re.fullmatch(DIGITS,value.strip()):
        return quantity(value)
    if field in CURRENCY_FIELDS:
        read = ration_prices if field=='ration_price_per_kg' else lambda text: set(money_values(text))
        candidates=read(value) & read(evidence)
    elif field in UNIT_FIELDS:
        candidates=unit_values(value,UNIT_FIELDS[field]) & unit_values(evidence,UNIT_FIELDS[field])
    elif field in ('women_children_fraction','food_reserve_fraction'):
        if re.search(r'\bhalf\b',value,re.I) and re.search(r'\bhalf\b',evidence,re.I):
            return Decimal('.5')
        candidates={n/100 for n in unit_values(value,r'%|percent') & unit_values(evidence,r'%|percent')}
    else:
        return value
    return next(iter(candidates)) if len(candidates)==1 else value


def vehicle_type(value):
    value = str(value).lower().strip().replace('pick-up', 'pickup').replace('pick up', 'pickup')
    return {
        'trucks': 'truck', 'pickups': 'pickup', 'vans': 'van', 'buses': 'bus', 'tractors': 'tractor',
        'trailers': 'trailer', 'ambulances': 'ambulance', 'motorcycles': 'motorcycle', 'boats': 'boat',
    }.get(value, value)


def blocked_vehicle_types(text):
    return list(dict.fromkeys(
        vehicle_type(kind.group())
        for match in re.finditer(SCOPED_BLOCK, text, re.I)
        for kind in re.finditer(VEHICLES, match['vehicles'], re.I)
    ))


def source_role(raw):
    header = re.split(r'[:,\n]', raw, 1)[0].lower()
    return next((role for role, pattern in (
        ('budget', r'financ|accounts|treasur|donor|trust|fund|foundation'),
        ('transport', r'transport|logistics|fleet|driver'),
        ('food', r'supplier|ration|procurement'),
        ('shelter', r'shelter|camp (?:lead|manager)|district|relief office'),
        ('medical', r'medical|health|doctor'),
        ('shifts', r'volunteer|staff|personnel'),
    ) if re.search(pattern, header)), None)

def stated_day(value, text):
    if not isinstance(value,str) or not re.fullmatch(r'(?:\d{4}-)?\d{2}-\d{2}',value):
        return False
    try:
        stamp=date.fromisoformat(value if len(value)>5 else '2000-'+value)
    except ValueError:
        return False
    if re.search(rf'(?<!\d){re.escape(value)}(?!\d)',text):
        return True
    day=str(stamp.day)
    month=stamp.strftime('%B')
    names=rf'(?:{month}|{month[:3]}\.?)'
    dates=re.finditer(rf'\b(?:0?{day}\s+{names}|{names}\s+0?{day})\b(?:[, ]+(\d{{4}})\b)?',text,re.I)
    return any(len(value)==5 or not match[1] or int(match[1])==stamp.year for match in dates)

def normalize_day(value,text):
    if not isinstance(value,str) or not re.fullmatch(r'\d{2}-\d{2}',value):
        return value
    first,second=value.split('-')
    swapped=f'{second}-{first}'
    if stated_day(swapped,text) and not stated_day(value,text):
        return swapped
    if int(first)>12 and int(second)<=12:
        try:
            date.fromisoformat('2000-'+swapped)
        except ValueError:
            return value
        return swapped
    return value


MONTHS={name.lower():index for index in range(1,13) for name in (month_name[index],month_abbr[index])}
NAMED_DAY=re.compile(r'\b(\d{1,2})\s+('+'|'.join(MONTHS)+r')\b(?:\s+(\d{4})\b)?',re.I)

def message_header(raw, suggested_sender='', suggested_date=None):
    """Recover sender and date when the original message contains a header."""
    first=next((line.strip() for line in raw.splitlines() if line.strip()),'')
    date_pattern=rf'(?:\d{{4}}-\d{{2}}-\d{{2}}|\d{{2}}-\d{{2}}|{NAMED_DAY.pattern})'
    dated=re.match(rf'^(?P<label>[^:–—]{{2,90}}?)\s*(?:[–—,|]|\s-\s)\s*(?P<day>{date_pattern})(?=\s*(?:[:|]|$))',first,re.I)
    if dated:
        label=dated['label'].split(',')[0].strip()
        value=dated['day']
        named=NAMED_DAY.fullmatch(value)
        if named:
            day,month,year=named.groups()
            value=f'{year}-' if year else ''
            value+=f'{MONTHS[month.lower()]:02d}-{int(day):02d}'
        value=normalize_day(value,value)
        if valid_day(value):
            return label,value
    label=re.split(r'[:,]',first,1)[0].strip()
    role_label=re.fullmatch(r'[\w .&/-]{2,70}',label) and re.search(
        r'\b(?:supplier|donor|doctor|driver|manager|lead|office|team|partner|foundation|trust|coordinator)\b',label,re.I
    )
    grounded=bool(suggested_sender and suggested_sender.strip().casefold()==label.casefold() and label.casefold() not in ('unknown','unknown sender'))
    has_delimiter=bool(re.search(r'[:,]',first))
    day=normalize_day(suggested_date,raw)
    return label if has_delimiter and (role_label or grounded) else '', day if valid_day(day) else None

def quoted_release_schedule(text):
    releases=[]
    for clause in re.split(r';|\band\b|\n',text,flags=re.I):
        amounts=set(money_values(clause))
        dates=set(re.findall(r'\b\d{4}-\d{2}-\d{2}\b',clause))
        for match in NAMED_DAY.finditer(clause):
            day,month,year=match.groups()
            formatted=f'{MONTHS[month.lower()]:02d}-{int(day):02d}'
            dates.add(f'{year}-{formatted}' if year else formatted)
        if len(amounts)!=1 or len(dates)!=1:
            if amounts:
                return None
            continue
        day=next(iter(dates))
        amount=next(iter(amounts))
        if amount<0 or not stated_day(day,clause):
            return None
        releases.append({'date':day,'amount':int(amount) if amount==amount.to_integral_value() else float(amount)})
    return releases or None


def record_supported_population(record):
    evidence=record.get('evidence','')
    pattern=rf'(?P<amount>{NUMBER})\s*(?:{PEOPLE})(?!\w)(?!\s+(?:per|in each|for each)\s+(?:{FAMILIES}))'
    return Decimal(str(record['value'])) in {quantity(match['amount']) for match in re.finditer(pattern,evidence,re.I)}


def fact_issue(item, raw):
    field, value, evidence = item['field'], item['value'], item['evidence']
    entity = item['entity'].split(':', 1)[0]
    if UNCONFIRMED.search(evidence) or re.search(r'^\s*(?:unknown sender|unknown visitor|anonymous)\s*[, :]', raw, re.I):
        return 'The cited statement does not establish a confirmed fact'
    if entity == 'fund':
        if UNCONFIRMED.search(raw):
            return 'Funding is unverified; do not add it to spending pools'
        if field in ('amount','available','releases') and source_role(raw) != 'budget' and not re.search(r'\b(?:we (?:commit|pledge|have released|donate)|our (?:fund|grant|pledge)|i (?:commit|pledge|donate))\b', raw, re.I):
            return 'The message does not identify a funding source or direct commitment'
        if field == 'amount' and Decimal(str(value)) not in set(money_values(evidence)):
            return 'The evidence does not support this amount and currency'
        if field == 'available':
            if type(value) is not bool:
                return 'Fund availability must be explicit and boolean'
            positive = re.search(rf'{RELEASED}|\b(?:fully|already|currently|immediately) available\b|\bavailable (?:now|immediately|for use)\b', evidence, re.I)
            negative = re.search(r'\b(?:not yet (?:released|received|available)|unreleased|funds? (?:are |is )?not available)\b', evidence, re.I)
            if (value and (not positive or negative)) or (not value and not negative):
                return 'Funding availability is not established by this evidence; credit terms are separate'
        if field == 'releases':
            if not isinstance(value, list) or not all(isinstance(row, dict) and isinstance(row.get('date'), str) and re.fullmatch(r'(?:\d{4}-)?\d{2}-\d{2}', row['date']) and type(row.get('amount')) in (int, float) and row['amount'] >= 0 for row in value):
                return 'Release schedule requires dated, non-negative amounts'
            if not re.search(RELEASED, evidence, re.I) or not {Decimal(str(row['amount'])) for row in value} <= set(money_values(evidence)):
                return 'The stated release amounts are not supported by the cited funding evidence'
            if any(not stated_day(row['date'],evidence) for row in value):
                return 'The stated release dates are not supported by the cited funding evidence'
    if field in ('families','population','capacity','women_children_capacity','capacity_kg'):
        unit = FAMILIES if field == 'families' else WEIGHT if field == 'capacity_kg' else PEOPLE
        matching = list(quantities(evidence, unit))
        if field=='capacity' and not matching and not list(quantities(evidence,WEIGHT)) and list(quantities(raw,PEOPLE)):
            # A coordinated list can inherit its unit from the first camp.
            match=re.search(rf'\b(?:holds?|seats?|has room for)\s+(?P<count>{NUMBER})\s*$',evidence,re.I)
            if match:
                matching=[(quantity(match['count']),'people')]
        if field == 'women_children_capacity':
            section = r'(?:women|children|khawateen|bach[ce])[^.;,\n]{0,55}\b(?:section|area|ward|space)\b'
            matching = [
                pair for match in re.finditer(section,evidence,re.I)
                for pair in quantities(re.split(r'[,;\n]|\.(?!\d)',evidence[match.end():],1)[0],PEOPLE)
            ]
        start=raw.find(evidence)
        left=max(raw.rfind(mark,0,start) for mark in (';',':','\n'))
        context=raw[left+1:start]+evidence
        if field == 'capacity_kg' and not (re.search(VEHICLES,context,re.I) or re.search(r'\b(?:payload|load (?:limit|capacity)|vehicle)\b',evidence,re.I)):
            return 'Vehicle payload evidence does not name a vehicle or a load limit'
        if field == 'capacity_kg':
            named_type={vehicle_type(m.group()) for m in re.finditer(VEHICLES,item['entity'].replace('_',' '),re.I)}
            source_type={vehicle_type(m.group()) for m in re.finditer(VEHICLES,context,re.I)}
            if named_type and source_type and named_type.isdisjoint(source_type):
                return 'The payload evidence refers to a different vehicle type'
            matching = [(n * 1000 if 'ton' in u else n, u) for n, u in matching]
        if Decimal(str(value)) not in {n for n, _ in matching}:
            return 'The cited evidence does not support this quantity and unit'
    if field == 'ration_price_per_kg':
        prices=ration_prices(evidence)
        if len(prices)>1 and item.get('effective_from'):
            clauses=re.split(r';|(?<=[.!?])\s+|\b(?:until then|the old rate)\b',evidence,flags=re.I)
            dated={price for clause in clauses if stated_day(item['effective_from'],clause) for price in ration_prices(clause)}
            if dated:
                prices=dated
        if prices!={Decimal(str(value))}:
            return 'The evidence does not support this ration price or its price per kilogram'
        if item.get('effective_from') and not stated_day(item['effective_from'],raw):
            return 'The new ration price has no verifiable effective date'
    if field=='food_delivery_blocked_days' and (
        not isinstance(value,list) or not value or not all(stated_day(day,evidence) for day in value)
        or not re.search(r'\b(?:no|not permitted|forbidden|prohibited|banned)\b',evidence,re.I)
    ):
        return 'The evidence does not establish the dates of a food delivery ban'
    return None


def explicit_revision(item, raw):
    field=item['field']; evidence=item['evidence']
    if not source_role(raw):
        return False
    if field == 'releases' and source_role(raw) == 'budget':
        return bool(re.search(r'\b(?:correction|revis|only|remaining|instead|replac)', raw, re.I))
    if field == 'available_days' and item['entity'].startswith('vehicle:') and source_role(raw) in ('transport','shelter'):
        return bool(re.search(UNAVAILABLE if not item['value'] else REOPENED, raw, re.I))
    if field == 'ration_price_per_kg' and item.get('effective_from') and source_role(raw) == 'food':
        return bool(re.search(r'\b(?:from|onward|onwards|start(?:ing)?|se|effective)\b', raw, re.I))
    if field in ('allowed_vehicle_types','blocked_vehicle_types','women_children_capacity') and source_role(raw) in ('shelter','transport'):
        return bool(re.search(r'\b(?:from|limit|maximum|cannot|now|only|forbidden|replac)', raw, re.I))
    return False


def normalize_claim(item, raw, operation_days=()):
    """Translate unambiguous source wording into fields that the planner understands."""
    entity, field, value, evidence = (item[k] for k in ('entity','field','value','evidence'))
    if item['kind'] not in ('fact','unknown','rule') or item.get('reason')==UNVERIFIED_CITATION or UNCONFIRMED.search(evidence):
        return item
    if item.get('effective_from'):
        item={**item,'effective_from':normalize_day(item['effective_from'],raw)}
        if not valid_day(item['effective_from']):
            return {**item,'kind':'unknown','effective_from':None,'reason':'The effective date is unclear. Provide a valid calendar date.'}
    if item['kind']=='fact' and entity.startswith('vehicle:') and field=='name' and isinstance(value,str):
        kind=vehicle_type(value)
        if re.fullmatch(VEHICLES,value.strip(),re.I) and kind==vehicle_type(entity.split(':',1)[1]):
            if any(vehicle_type(match.group())==kind for match in re.finditer(VEHICLES,evidence,re.I)):
                return {**item,'field':'type','value':kind}
    if field in ('start_date','end_date'):
        value=normalize_day(value,evidence)
        if item['kind']=='fact' and not valid_day(value):
            return {**item,'kind':'unknown','reason':'The operation date is unclear. Provide a valid calendar date.'}
        return {**item,'value':value}
    if field in ('available_days','food_delivery_blocked_days') and isinstance(value,list):
        value=[normalize_day(day,evidence) for day in value]
        if item['kind']=='fact' and not all(valid_day(day) for day in value):
            return {**item,'kind':'unknown','reason':'Provide valid calendar dates for the reported availability or restriction.'}
        item={**item,'value':value}
    if entity.startswith('fund:') and field in ('available','credit_available') and re.search(r'\bno (?:credit|borrowing)\b',evidence,re.I):
        return {**item,'kind':'fact','field':'credit_available','value':False}
    if entity.startswith('fund:') and field == 'releases' and source_role(raw)=='budget':
        if isinstance(value,list):
            return {**item,'kind':'fact','value':[{**row,'date':normalize_day(row.get('date'),evidence)} if isinstance(row,dict) else row for row in value]}
        if re.search(RELEASED,evidence,re.I) and (schedule:=quoted_release_schedule(evidence)):
            return {**item,'kind':'fact','value':schedule}
    if entity.startswith('vehicle:') and field in ('available','availability','available_days') and source_role(raw) in ('transport','shelter'):
        whole_operation=re.search(r'\b(?:all\s+(?:(?:\w+)\s+)?(?:operation\s+)?days|throughout (?:the )?operation|entire operation)\b',evidence,re.I)
        if re.search(UNAVAILABLE,evidence,re.I) and (whole_operation or value==[]):
            return {**item,'kind':'fact','field':'available_days','value':[]}
        if operation_days and whole_operation and re.search(REOPENED,raw,re.I):
            return {**item,'kind':'fact','field':'available_days','value':list(operation_days)}
    if entity.startswith('camp:') and field == 'route_closed' and value is True:
        blocked = blocked_vehicle_types(evidence)
        if blocked:
            return {**item,'field':'blocked_vehicle_types','value':blocked}
    if field == 'food_stock_kg' and re.search(r'\b(?:sufficient|enough|adequate)\b', evidence, re.I) and not list(quantities(evidence, WEIGHT)):
        return {**item,'kind':'fact','field':'food_supply_sufficient','value':True}
    if field=='women_children_capacity' and isinstance(value,str) and re.search(r'\bseparate\b',evidence,re.I) and not list(quantities(evidence,PEOPLE)):
        return {**item,'kind':'fact','field':'separate_women_children','value':True}
    if field in ('delivery_allowed','food_delivery_blocked_days','ration_delivery_allowed') and re.search(r'\b(?:no|not permitted|forbidden|prohibited|banned)\b', evidence, re.I) and re.search(r'\b(?:food|ration)\b', evidence, re.I):
        dates = re.findall(r'\b\d{4}-\d{2}-\d{2}\b', evidence)
        if len(set(dates)) == 1:
            return {**item,'kind':'fact','field':'food_delivery_blocked_days','value':dates[:1]}
    assigned_scope=bool(re.search(r'\b(?:assigned|occupancy|people housed)\b',evidence,re.I))
    occupancy_rule=item['kind']=='rule' and isinstance(value,dict) and assigned_scope
    occupancy_fields=('assigned_limit','occupancy_limit','max_assigned_people','capacity_limit')
    if entity.startswith('camp:') and (field in occupancy_fields or field=='capacity' and assigned_scope or occupancy_rule):
        bound=re.search(rf'\b(?:no more than|at most|maximum(?: of)?|limit(?: of)?)\s+(?P<count>{NUMBER})\s*(?:{PEOPLE})\b',evidence,re.I)
        if assigned_scope and bound:
            count=quantity(bound['count'])
            extracted=value.get('value') if occupancy_rule else value
            if count>=0 and count==count.to_integral_value() and (extracted is None or extracted==count):
                return {**item,'kind':'rule','value':{'table':'shelter','filters':[{'field':'camp','op':'eq','value':entity}],'field':'people','op':'lte','value':int(count)}}
    if entity.startswith(('camp:','vehicle:')) and field in ('allowed_vehicle_types','blocked_vehicle_types','type'):
        return {**item,'value':[vehicle_type(x) for x in value] if isinstance(value,list) else vehicle_type(value) if isinstance(value,str) else value}
    if item['kind']=='fact' and isinstance(value,str) and (field in CURRENCY_FIELDS or field in UNIT_FIELDS or field in ('women_children_fraction','food_reserve_fraction')):
        normalized=normalize_number(field,value,evidence)
        if isinstance(normalized,Decimal):
            return {**item,'value':int(normalized) if normalized==normalized.to_integral_value() else float(normalized)}
    return item


def expand_shared_fleet_claims(claims):
    vehicles={claim.entity for claim in claims if claim.kind=='fact' and claim.entity.startswith('vehicle:')}
    for claim in claims:
        yield claim
        if claim.kind!='fact' or claim.field not in ('max_trips_per_day','available_days') or claim.entity not in vehicles:
            continue
        if not re.search(r'\b(?:each|every|all) (?:vehicles?|of (?:the|these) vehicles)\b',claim.evidence,re.I):
            continue
        explicit={other.entity for other in claims if other.field==claim.field}
        for entity in sorted(vehicles-explicit):
            yield claim.model_copy(update={'entity':entity})


def uncovered_requirements(raw, decisions, message_id):
    """Retain explicit operational obligations even if extraction omitted them."""
    obligations=[]
    for text in re.split(r';|\n|(?<=[.!?])\s+',raw):
        text=text.strip()
        if not re.search(r'\b(?:must|may not|must not|prohibited|forbidden|not permitted)\b',text,re.I):
            continue
        if not re.search(r'\b(?:people|families|camp|capacity|volunteers?|shifts?|vehicle|trucks?|vans?|delivery|deliveries|funds?|ration|food|medicine|medicines|bedding|cold box)\b',text,re.I):
            continue
        cargo=[kind for kind,pattern in (('medicine',r'\bmedicines?\b'),('bedding',r'\bbedding\b')) if re.search(pattern,text,re.I)]
        first_day=bool(cargo and re.search(r'\b(?:arrive|be delivered)\b.*\bfirst (?:operation )?day\b',text,re.I))
        evidence_ok=any(
            evidence and (evidence.casefold() in text.casefold() or text.casefold() in evidence.casefold())
            and decision.get('status') not in ('rejected','irrelevant')
            for decision in decisions if (evidence:=decision.get('evidence'))
        )
        transport_related=bool(re.search(r'\b(?:vehicle|trucks?|vans?|delivery|deliveries|route|cold box)\b',text,re.I))
        if first_day or not evidence_ok:
            item={
                'id':f'{message_id}.obligation{len(obligations)+1}','message_id':message_id,
                'kind':'unknown','area':'transport' if first_day or transport_related else 'reading','evidence':text,
                'reason':'The source mandates first-day arrivals' if first_day else 'A mandatory statement was not represented by a verified planning claim',
            }
            if first_day:
                item.update(requirement='first_day_arrival',cargo=cargo)
            obligations.append(item)
    return obligations
