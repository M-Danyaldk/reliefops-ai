from .schema import Rule
from collections import defaultdict
import json
from .calendar_dates import date_order, includes_day
import operator
OPS={'eq':operator.eq,'ne':operator.ne,'lt':operator.lt,'lte':operator.le,'gt':operator.gt,'gte':operator.ge,'in':lambda a,b:a in b,'not_in':lambda a,b:a not in b,'contains':lambda a,b:b in a}
def compare(a,op,b):
    if a is None: raise ValueError('missing observed value')
    return OPS[op](a,b)
def matches(row,filters):
    for f in filters:
        observed=row.get(f.field)
        if f.field=='day' and observed and f.op in ('in','not_in'):
            matched=includes_day(f.value,observed)
            if matched!=(f.op=='in'): return False
        elif f.field=='day' and observed and isinstance(f.value,str) and f.op in ('eq','ne','lt','lte','gt','gte'):
            if not compare(date_order(observed,f.value),f.op,0): return False
        elif not compare(observed,f.op,f.value):
            return False
    return True

def rule_scope(rule):
    # Keep upper and lower limits independent when a message replaces one bound.
    direction={'lt':'upper','lte':'upper','gt':'lower','gte':'lower'}.get(rule.op,rule.op)
    filters=tuple(sorted(json.dumps(f.model_dump(),sort_keys=True) for f in rule.filters))
    return (rule.table,rule.aggregate,rule.field,tuple(sorted(rule.group_by)),filters,direction)

def applies_on(item,rule,day):
    if item.get('status')=='superseded':
        ends=item.get('superseded_on')
        if not ends or not day or date_order(day,ends)>=0:
            return False
    starts=item.get('effective_from')
    return not day or ((not starts or date_order(day,starts)>=0) and (not rule.effective_to or date_order(day,rule.effective_to)<=0))

def selected_rules(rules,table,row):
    for item in rules:
        r=Rule.model_validate(item['value'])
        if r.table != table or not applies_on(item,r,row.get('day')): continue
        try:
            if matches(row,r.filters): yield r
        except (ValueError,TypeError,KeyError): continue

def bound(rules,table,row,field,lo,hi):
    """Compile simple per-row integer bounds; aggregate rules checked independently."""
    for r in selected_rules(rules,table,row):
        if r.aggregate!='each' or r.field!=field or not isinstance(r.value,(int,float)): continue
        from math import ceil,floor
        if r.op in ('eq','gte'): lo=max(lo,ceil(r.value))
        if r.op=='gt': lo=max(lo,floor(r.value)+1)
        if r.op in ('eq','lte'): hi=min(hi,floor(r.value))
        if r.op=='lt': hi=min(hi,ceil(r.value)-1)
    return lo,hi

def validate_rules(tables,rules,days=()):
    results=[]
    for item in rules:
        try:
            r=Rule.model_validate(item['value'])
            if item.get('status')=='superseded' and not item.get('superseded_on'):
                continue
            if days and not any(applies_on(item,r,day) for day in days):
                continue
            if r.table not in tables: raise ValueError('unsupported table')
            candidates=[x for x in tables[r.table] if applies_on(item,r,x.get('day'))]
            if not candidates and item.get('status')=='superseded':
                continue
            rows=[x for x in candidates if matches(x,r.filters)]
            if not rows: raise ValueError('no matching rows; cannot certify rule')
            values=[]
            if r.aggregate=='each': values=[(str(i),x.get(r.field)) for i,x in enumerate(rows)]
            else:
                groups=defaultdict(list)
                for x in rows: groups[tuple(x[k] for k in r.group_by)].append(x)
                for group,rs in groups.items():
                    v=len(rs) if r.aggregate=='count' else {'sum':sum,'min':min,'max':max}[r.aggregate]([x[r.field] for x in rs])
                    values.append((str(group),v))
            failed=[{'group':g,'observed':v,'expected':r.value,'operator':r.op} for g,v in values if not compare(v,r.op,r.value)]
            results.append({'rule':item['id'],'source':item['message_id'],'status':'failed' if failed else 'passed','reason':f'{r.table}.{r.field} {r.op} {r.value}', 'violations':failed})
        except (ValueError,TypeError,KeyError) as e:
            results.append({'rule':item['id'],'source':item['message_id'],'status':'unknown','reason':str(e)})
    return results

def compile_linear(model,table,rows,variables,rules):
    """Compile numeric aggregate rules over a known set of decision rows.

    Rows supply immutable selectors. Variables map field names to the solver's
    integer decision variables in matching row order. Filters on variables,
    unsupported fields and nonintegral targets remain final-validation checks.
    """
    for item in rules:
        r=Rule.model_validate(item['value'])
        if r.table!=table or r.aggregate not in ('sum','min','max') or r.field not in variables or r.op not in ('eq','lt','lte','gt','gte') or not isinstance(r.value,(int,float)):continue
        groups=defaultdict(list)
        try:
            for i,row in enumerate(rows):
                if not applies_on(item,r,row.get('day')):continue
                # Do not use placeholder values of decision variables as fixed selectors.
                if any(f.field in variables for f in r.filters):raise ValueError('variable-dependent selector')
                if matches(row,r.filters):groups[tuple(row[k] for k in r.group_by)].append(variables[r.field][i])
        except (ValueError,TypeError,KeyError):continue
        from math import ceil,floor
        def apply(x):
            if r.op=='eq':
                if float(r.value).is_integer():model.Add(x==int(r.value))
                else:model.AddBoolOr([])
            elif r.op=='lt':model.Add(x<=ceil(r.value)-1)
            elif r.op=='lte':model.Add(x<=floor(r.value))
            elif r.op=='gt':model.Add(x>=floor(r.value)+1)
            elif r.op=='gte':model.Add(x>=ceil(r.value))
        for vs in groups.values():
            if r.aggregate=='sum':apply(sum(vs))
            elif (r.aggregate=='max' and r.op in ('lt','lte')) or (r.aggregate=='min' and r.op in ('gt','gte')):
                for v in vs:apply(v)
            else:
                z=model.NewIntVar(0,10**9,'aggregate_'+str(item['id']))
                if r.aggregate=='max':model.AddMaxEquality(z,vs)
                else:model.AddMinEquality(z,vs)
                apply(z)
