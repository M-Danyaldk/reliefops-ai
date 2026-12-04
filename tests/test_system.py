"""Synthetic fixtures only; none are loaded by application code."""
import json
from pathlib import Path
import pytest
from reliefops.schema import Extraction
from reliefops.service import Service
from reliefops.reports import text_report,pdf_report,report
from reliefops.planner import build_plan,normalize_saved_plan

def fixture_evidence(claim):
    value=json.loads(claim['value_json'])
    field=claim['field']
    entity=claim['entity'].split(':',1)[0]
    if claim['kind']!='fact':
        return None
    phrases={
        'families':f'{value} families confirmed',
        'population':f'{value} people counted directly',
        'capacity':f'Camp capacity is {value} people',
        'women_children_capacity':f'The women and children section holds {value} people',
        'capacity_kg':f'The vehicle payload limit is {value} kg',
        'ration_price_per_kg':f'Ration costs PKR {value} per kg',
    }
    if field=='ration_price_per_kg' and claim['effective_from']:
        return phrases[field]+' from '+claim['effective_from']
    if entity=='fund':
        if field=='amount':
            return f'Donor fund commitment is PKR {value}'
        if field=='available':
            return 'Fund already released and available now' if value else 'Fund not yet released'
        if field=='releases':
            return ' and '.join(f'PKR {row["amount"]} released on {row["date"]}' for row in value)
    return phrases.get(field)


class DocumentedService(Service):
    def ingest(self,raw):
        claims=getattr(self.extractor,'claims',[])
        evidence=[text for claim in claims if (text:=fixture_evidence(claim))]
        if any(claim['entity'].startswith('fund:') for claim in claims):
            raw='Finance lead, fixture: '+raw
        return super().ingest('\n'.join([raw]+evidence))


class FixtureExtractor:
    def __init__(self, claims, date=None):
        self.claims=claims
        self.date=date
    def extract(self,raw,context,timeout,trace,feedback=''):
        # Explicitly synthetic provider; never used by the production CLI/API.
        data={'messages':[{'raw':raw,'sender':'Fixture source','date':self.date,'claims':[{**c,'evidence':c.get('evidence') or fixture_evidence(c) or raw,'reason':'Synthetic test fixture'} for c in self.claims]}]}
        trace.append({'model':'TEST_FIXTURE_NOT_GROQ','area':'reading','input':{'raw':raw},'output':data,'usage':None,'duration_seconds':0,'error':None})
        return Extraction.model_validate(data)

def fact(area,entity,field,value,supersedes=False,kind='fact',effective_from=None):
    return {'kind':kind,'area':area,'entity':entity,'field':field,'value_json':json.dumps(value),'effective_from':effective_from,'supersedes':supersedes}

def base_claims():
    op={'start_date':'2030-08-10','duration_days':5,'families':8,'people_per_family':4,'women_children_fraction':0.5,'family_count_policy':'higher','ration_kg_per_family_day':2,'ration_price_per_kg':100,'bedding_cost_per_family':50,'medicine_cost_per_person':20,'volunteer_count':8,'max_work_hours':8,'shift_hours':4,'open_time':'08:00','close_time':'16:00','min_volunteers_per_shift':2,'separate_women_children':True,'medicine_requires_power':True,'doctor_end_time':'14:00','doctor_start_time':'08:00','doctor_name':'Fixture doctor','bedding_weight_kg':1,'medicine_weight_kg':0.25}
    area={'families':'shelter','people_per_family':'shelter','women_children_fraction':'shelter','family_count_policy':'shelter','ration_kg_per_family_day':'food','ration_price_per_kg':'food','bedding_cost_per_family':'shelter','medicine_cost_per_person':'medical','volunteer_count':'shifts','max_work_hours':'shifts','shift_hours':'shifts','open_time':'shifts','close_time':'shifts','min_volunteers_per_shift':'shifts','separate_women_children':'shelter','medicine_requires_power':'medical','doctor_end_time':'medical','doctor_start_time':'medical','doctor_name':'medical','bedding_weight_kg':'transport','medicine_weight_kg':'transport'}
    claims=[fact(area.get(k,'reading'),'operation:main',k,v) for k,v in op.items()]
    for entity,attrs,a in [('camp:alpha',{'name':'Alpha','capacity':40},'shelter'),('vehicle:carrier',{'name':'Carrier','type':'truck','capacity_kg':50,'cost_per_trip':10,'count':3,'generator':True,'cold_box':True,'max_trips_per_day':5},'transport'),('fund:food',{'amount':20000,'allowed_areas':['food'],'available':True},'budget'),('fund:medical',{'amount':2000,'allowed_areas':['medical'],'available':True},'budget'),('fund:logistics',{'amount':5000,'allowed_areas':['shelter','transport'],'available':True},'budget')]:
        claims += [fact(a,entity,k,v) for k,v in attrs.items()]
    return claims

@pytest.fixture
def ready(tmp_path):
    s=DocumentedService(tmp_path/'state.sqlite3',FixtureExtractor(base_claims()));snapshot=s.ingest('Synthetic test pack, not a judging input.');assert snapshot['plan'] is not None, snapshot['latest_run'];assert snapshot['plan']['status']=='valid',snapshot['plan']['issues'];return s,snapshot

def test_initial(ready):
    _,s=ready;p=s['plan'];assert p['summary']['families']==8;assert p['summary']['people']==32;assert p['summary']['ration_demand_kg']==80;assert p['summary']['food_cost']==8000;assert len(p['days'])==5;assert len(p['areas']['shifts'])==10;assert s['runs'][0]['usage']['unreported_calls']==1
    assert all(x['balance']>=0 for x in p['areas']['budget']);assert all(x['load_kg']<=x['capacity_kg'] for x in p['areas']['transport'])

def test_price_update(ready):
    service,s=ready;service.extractor=FixtureExtractor([fact('food','operation:main','ration_price_per_kg',125,True)]);new=service.ingest('Synthetic price replacement');assert new['plan']['summary']['food_cost']==10000;assert new['plan']['version']==2;assert len(new['runs'][-1]['calls'])==1;assert new['runs'][-1]['calls'][0]['number']==2

@pytest.mark.parametrize(('start','effective'),[('08-10','2030-08-12'),('2030-08-10','08-12')])
def test_mixed_date_price_update_identifies_sender_and_changed_sections(tmp_path,start,effective):
    claims=[claim for claim in base_claims() if claim['field']!='start_date']
    claims.append(fact('reading','operation:main','start_date',start))
    service=DocumentedService(tmp_path/'state.sqlite3',FixtureExtractor(claims))
    service.ingest('Original operation data')
    service.extractor=FixtureExtractor([fact('food','operation:main','ration_price_per_kg',125,True,effective_from=effective)])
    updated=service.ingest('Ration Supplier — 11 Aug\n\nNew rate replaces the previous quote.')
    assert [row['price'] for row in updated['plan']['areas']['food']]==[100,100,125,125,125]
    assert updated['latest_run']['affected']==['budget','food']
    message=updated['messages'][-1]
    assert (message['sender'],message['date'],message['status'])==('Ration Supplier','08-11','accepted')
    decision=message['decisions'][0]
    assert (decision['field'],decision['before'],decision['after'],decision['effective_from'])==(
        'ration_price_per_kg',100,125,effective
    )

def test_missing_capacity_and_price_stay_unknown(tmp_path):
    claims=[claim for claim in base_claims() if claim['field'] not in ('capacity','ration_price_per_kg')]
    claims.append(fact('shelter','camp:beta','capacity',0))
    service=DocumentedService(tmp_path/'state.sqlite3',FixtureExtractor(claims))
    updated=service.ingest('One camp has a confirmed zero capacity and one has no capacity figure.')
    camps={row['camp']:row for row in updated['plan']['areas']['shelter']}
    assert camps['camp:alpha']['capacity'] is None and camps['camp:alpha']['remaining_capacity'] is None
    assert camps['camp:alpha']['people']==0 and camps['camp:beta']['capacity']==0
    assert updated['plan']['summary']['food_cost'] is None
    assert all(row['price'] is None and row['cost'] is None for row in updated['plan']['areas']['food'])

def test_quoted_generic_vehicle_name_is_recognized_as_type(tmp_path):
    claims=[claim for claim in base_claims() if not (claim['entity']=='vehicle:carrier' and claim['field']=='type')]
    for claim in claims:
        if claim['entity']!='vehicle:carrier':
            continue
        claim['entity']='vehicle:truck'
        if claim['field']=='name':
            claim.update(value_json='"trucks"',evidence='Three trucks')
    service=DocumentedService(tmp_path/'state.sqlite3',FixtureExtractor(claims))
    result=service.ingest('Three trucks are available.')
    assert result['plan']['status']=='valid'
    assert all(row['type']=='truck' for row in result['plan']['areas']['transport'])

def test_wrong_proposal(ready):
    service,s=ready;service.extractor=FixtureExtractor([fact('transport','vehicle:carrier','action',{'load_kg':90,'vehicle_type':'truck'},kind='proposal')]);new=service.ingest('Synthetic overload proposal');assert new['messages'][-1]['status']=='rejected';assert '90 kg exceeds maximum 50 kg' in new['messages'][-1]['decisions'][0]['reason'];assert new['plan']['version']==s['plan']['version'];assert new['plan']['status']=='valid'

def test_higher_count(ready):
    service,s=ready;service.extractor=FixtureExtractor([fact('shelter','operation:main','families',6)]);new=service.ingest('Synthetic smaller count');assert new['messages'][-1]['status']=='stale';assert new['plan']['summary']['families']==8

def test_dynamic_rule_infeasible(ready):
    service,s=ready;service.extractor=FixtureExtractor([fact('shelter','camp:alpha','rule',{'table':'shelter','filters':[{'field':'camp','op':'eq','value':'camp:alpha'}],'aggregate':'each','field':'people','op':'lte','value':20},kind='rule')]);new=service.ingest('Synthetic new maximum occupancy');assert new['plan']['status']!='valid';assert new['last_valid']['version']==1;assert new['plan']['areas']['shelter'][0]['people']<=20

def test_api_error_preserves_state(ready):
    service,s=ready
    class Broken:
        def extract(self,raw,context,timeout,trace,feedback=''):
            trace.append({'model':'TEST_FIXTURE_NOT_GROQ','area':'reading','input':raw,'output':None,'usage':None,'error':'Synthetic timeout'})
            raise RuntimeError('Synthetic timeout')
    service.extractor=Broken();new=service.ingest('Synthetic failed update');assert new['latest_run']['status']=='failed';assert new['plan']['version']==1;assert len(new['latest_run']['calls'])==2;assert new['latest_run']['usage']['unreported_calls']==2

def test_unknown_not_certified(ready):
    service,s=ready;service.extractor=FixtureExtractor([fact('food','operation:main','unknown',None,kind='unknown')]);new=service.ingest('Synthetic unsupported rule');assert new['plan']['status']=='needs_review';assert new['last_valid']['version']==1

def test_exports(ready,tmp_path):
    service, snapshot = ready
    service.extractor = FixtureExtractor([fact(
        'food', 'operation:main', 'ration_price_per_kg', 125, True, effective_from='2030-08-12',
    )])
    snapshot = service.ingest('Synthetic export price update')
    structured = report(snapshot)
    exported_text = text_report(snapshot)

    assert structured['plan'] == snapshot['plan']
    assert structured['runs'] == snapshot['runs']
    assert structured['total_usage']['unreported_calls'] == 2
    for title in ('SHELTER', 'FOOD', 'TRANSPORT', 'MEDICAL', 'BUDGET', 'SHIFTS'):
        assert f'\n{title}\n' in exported_text
    assert 'Planned ration cost (PKR): 9,200.00' in exported_text
    assert 'Price (PKR/kg): 125.00' in exported_text
    assert 'CALL 1' in exported_text and 'CALL 2' in exported_text
    assert 'RUN TOKEN TOTAL' in exported_text
    assert 'Synthetic export price update' in exported_text
    assert 'Synthetic test fixture' in exported_text
    assert '"areas":' not in exported_text and '"claims":' not in exported_text

    pdf = pdf_report(snapshot)
    assert pdf.startswith(b'%PDF')
    (tmp_path/'report.pdf').write_bytes(pdf)

def test_duplicate(ready):
    service,s=ready;new=service.ingest('Synthetic test pack, not a judging input.');assert new['latest_run']['status']=='duplicate';assert new['latest_run']['calls']==[]

def test_irrelevant_message_does_not_start_or_change_plan(tmp_path):
    irrelevant=fact('reading','operation:main','irrelevant',None,kind='irrelevant')
    service=DocumentedService(tmp_path/'state.sqlite3',FixtureExtractor([irrelevant]))
    greeting=service.ingest('Salam')
    assert greeting['plan'] is None
    assert greeting['history']==[]
    assert greeting['changes']==[]
    assert greeting['latest_run']['status']=='no_plan_change'
    assert greeting['messages'][-1]['status']=='irrelevant'
    assert len(greeting['runs'][0]['calls'])==1

    service.extractor=FixtureExtractor(base_claims())
    first_pack=service.ingest('Initial operational pack')
    assert first_pack['latest_run']['type']=='initial'
    assert first_pack['plan']['version']==1
    assert first_pack['plan']['status']=='valid'

    service.extractor=FixtureExtractor([irrelevant])
    after_plan=service.ingest('Good afternoon')
    assert after_plan['latest_run']['status']=='no_plan_change'
    assert after_plan['plan']==first_pack['plan']
    assert after_plan['history']==first_pack['history']

def test_legacy_empty_plan_is_ignored_without_removing_its_audit(tmp_path):
    irrelevant=fact('reading','operation:main','irrelevant',None,kind='irrelevant')
    service=DocumentedService(tmp_path/'state.sqlite3',FixtureExtractor([irrelevant]))
    greeting=service.ingest('A greeting recorded by the older version')
    plan=build_plan([],[])
    plan.update(version=1,parent_version=None)
    legacy_run={**greeting['latest_run'],'status':'needs_review','plan_version':1}
    with service.connect() as connection:
        state=json.loads(connection.execute('SELECT body FROM state WHERE id=1').fetchone()[0])
        state.update(plan=plan,latest_run=legacy_run,changes=[{'field':'camps','before':None,'after':0}])
        connection.execute('UPDATE state SET body=? WHERE id=1',(json.dumps(state),))
        connection.execute('UPDATE runs SET body=? WHERE id=1',(json.dumps(legacy_run),))
        connection.execute('INSERT INTO plans VALUES(1,?)',(json.dumps(plan),))

    snapshot=service.snapshot()
    assert snapshot['plan'] is None
    assert snapshot['history']==[]
    assert snapshot['changes']==[]
    assert snapshot['runs']==[legacy_run]
    assert snapshot['messages']==greeting['messages']

    service.extractor=FixtureExtractor(base_claims())
    first_pack=service.ingest('First planning input after opening an older database')
    assert first_pack['latest_run']['type']=='initial'
    assert first_pack['plan']['parent_version'] is None
    assert first_pack['history']==[first_pack['plan']]
    assert first_pack['runs'][0]==legacy_run
    with service.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM plans').fetchone()[0]==2

def test_incomplete_but_relevant_input_creates_a_reviewable_plan(tmp_path):
    service=DocumentedService(tmp_path/'state.sqlite3',FixtureExtractor([
        fact('medical','operation:main','unconfirmed_coverage',None,kind='unknown'),
    ]))
    result=service.ingest('The doctor rota is uncertain and needs review.')
    assert result['plan']['status']=='needs_review'
    assert result['latest_run']['affected']
    assert result['history']==[result['plan']]

def test_api_endpoints(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from reliefops import api
    service=DocumentedService(tmp_path/'api.sqlite3',FixtureExtractor(base_claims()));monkeypatch.setattr(api,'Service',lambda:service);monkeypatch.setenv('RELIEFOPS_OUTPUT',str(tmp_path/'exports'))
    with TestClient(api.app) as client:
        health=client.get('/api/health')
        assert health.status_code==200 and health.json()['chat_sessions'] is True
        assert client.get('/api/plan').json() is None
        response=client.post('/api/messages',files={'file':('synthetic.txt',b'Synthetic API input','text/plain')});assert response.status_code==200,response.text
        assert response.json()['plan']['status']=='valid'
        for path in ('plan/shelter','plan/food','plan/transport','plan/medical','plan/budget','plan/shifts','plans/history','messages','trace','changes','runs/1'):
            assert client.get('/api/'+path).status_code==200,path
        def unexpected_extraction(*args, **kwargs):
            pytest.fail('Report export must not call the extractor')

        monkeypatch.setattr(service.extractor, 'extract', unexpected_extraction)
        downloads = {}
        for extension in ('json', 'txt', 'pdf'):
            download = client.get('/api/export', params={'format': extension})
            assert download.status_code == 200
            assert download.headers['content-disposition'] == f'attachment; filename="reliefops-v1.{extension}"'
            downloads[extension] = download
        assert downloads['json'].json()['plan'] == response.json()['plan']
        assert 'Planned ration cost (PKR): 8,000.00' in downloads['txt'].text
        assert downloads['pdf'].content.startswith(b'%PDF')

def test_chat_ids_keep_submissions_separate_with_shared_plan(ready,tmp_path,monkeypatch):
    from uuid import uuid4
    from fastapi.testclient import TestClient
    from reliefops import api

    original_service, original=ready
    service=Service(original_service.path,FixtureExtractor([
        fact('food','operation:main','ration_price_per_kg',125,True),
    ]))
    monkeypatch.setattr(api,'Service',lambda:service)
    monkeypatch.setenv('RELIEFOPS_OUTPUT',str(tmp_path/'exports'))
    first_chat,second_chat=uuid4().hex,uuid4().hex
    with TestClient(api.app) as client:
        first=client.post('/api/messages',params={'chat_id':first_chat},json={'text':'Ration supplier: Ration costs PKR 125 per kg.'})
        assert first.status_code==200,first.text
        assert first.json()['latest_run']['chat_id']==first_chat
        service.extractor=FixtureExtractor([fact('reading','operation:main','greeting',None,kind='irrelevant')])
        second=client.post('/api/messages',params={'chat_id':second_chat},files={'file':('greeting.txt',b'Hello there','text/plain')})
        assert second.status_code==200,second.text
        assert second.json()['latest_run']['chat_id']==second_chat
        assert second.json()['messages'][-1]['status']=='irrelevant'
        saved=client.get('/api/state').json()
        assert [run.get('chat_id') for run in saved['runs']]==[None,first_chat,second_chat]
        assert [message['run_id'] for message in saved['messages']]==[1,2,3]
        assert saved['plan']['version']==original['plan']['version']+1
        assert saved['plan']['summary']['food_cost']==10000

def test_release_date_and_no_cross_pool(ready):
    service,s=ready;service.extractor=FixtureExtractor([fact('budget','fund:food','releases',[{'date':'2030-08-14','amount':20000}])]);new=service.ingest('Synthetic future release');assert new['plan']['status']!='valid';assert all(x['cost']==0 for x in new['plan']['areas']['food'] if x['day']<'2030-08-14');assert not any(x['area']=='food' and x['fund']!='fund:food' and x['spent'] for x in new['plan']['areas']['budget'])

def test_unknown_fact_needs_review(ready):
    service,s=ready;service.extractor=FixtureExtractor([fact('shelter','camp:alpha','unsupported_attribute',True)]);new=service.ingest('Synthetic unsupported field');assert new['plan']['status']=='needs_review';assert 'No implemented planning semantics' in new['messages'][-1]['decisions'][0]['reason']

def test_dated_price(ready):
    service,s=ready;service.extractor=FixtureExtractor([fact('food','operation:main','ration_price_per_kg',125,True,effective_from='2030-08-13')]);new=service.ingest('Synthetic dated replacement');assert new['plan']['summary']['food_cost']==8800

def test_month_ration_proposal(ready):
    service,s=ready;service.extractor=FixtureExtractor([fact('transport','vehicle:carrier','action',{'cargo':'food','quantity_period':'month','vehicle_type':'truck','number_of_trips':1},kind='proposal')]);new=service.ingest('Synthetic month-load proposal');assert new['messages'][-1]['status']=='rejected';assert '448 kg exceeds maximum 50 kg' in new['messages'][-1]['decisions'][0]['reason'];assert new['plan']['version']==1

def test_route_closure_uses_its_effective_date(ready):
    service,original=ready
    days=original['plan']['days']
    service.extractor=FixtureExtractor([
        fact('transport','camp:alpha','route_closed',True,effective_from=days[2]),
    ])
    closed=service.ingest('The camp access road closes on the third day.')
    assert {row['day'] for row in closed['plan']['areas']['transport']}==set(days[:2])
    assert closed['plan']['status']=='infeasible_or_violations'

    service.extractor=FixtureExtractor([
        fact('transport','camp:alpha','route_closed',False,True,effective_from=days[-1]),
    ])
    reopened=service.ingest('The access road reopens on the last day.')
    assert {row['day'] for row in reopened['plan']['areas']['transport']}==set(days[:2]+days[-1:])

def test_unavailable_doctor_is_reported(ready):
    service,original=ready
    days=original['plan']['days']
    service.extractor=FixtureExtractor([
        fact('medical','doctor:yasmin','name','Dr Yasmin'),
        fact('medical','doctor:yasmin','start_time','09:15'),
        fact('medical','doctor:yasmin','end_time','13:45'),
        fact('medical','doctor:yasmin','available_days',days[:2]),
    ])
    updated=service.ingest('Doctor availability has been confirmed for the first two days only.')
    plan=updated['plan']
    assert plan['status']=='needs_review'
    assert [row['day'] for row in plan['areas']['medical'] if row['doctor_availability']]==days[:2]
    assert [issue['reason'] for issue in plan['issues'] if issue['area']=='medical']==[
        f'{day}: no doctor available' for day in days[2:]
    ]

def test_replaced_rule_releases_previously_blocked_shelter(ready):
    service,_=ready
    scope={'table':'shelter','filters':[{'field':'camp','op':'eq','value':'camp:alpha'}],'field':'people','op':'lte'}
    service.extractor=FixtureExtractor([
        fact('shelter','camp:alpha','occupancy_limit',{**scope,'value':24},kind='rule'),
    ])
    restricted=service.ingest('The current shelter occupancy limit is 24.')
    assert restricted['plan']['status']=='infeasible_or_violations'

    service.extractor=FixtureExtractor([
        fact('shelter','camp:alpha','occupancy_limit',{**scope,'value':36},True,kind='rule'),
    ])
    updated=service.ingest('The shelter lead replaces the limit of 24 with 36.')
    previous,current=updated['rules']
    assert previous['status']=='superseded'
    assert previous['superseded_by']==current['id']
    assert updated['plan']['status']=='valid'
    assert updated['plan']['areas']['shelter'][0]['people']==32
    assert [result['rule'] for result in updated['plan']['constraint_results']]==[current['id']]

def test_old_supplier_quote_is_stale(tmp_path):
    service=DocumentedService(tmp_path/'state.sqlite3',FixtureExtractor(base_claims(),'2030-08-04'))
    before=service.ingest('Original messages including the current ration quote.')
    service.extractor=FixtureExtractor([
        fact('food','operation:main','ration_price_per_kg',72),
    ],'2030-07-26')
    updated=service.ingest('An earlier quotation arrived from the supplier archive.')
    assert updated['messages'][-1]['status']=='stale'
    assert updated['plan']==before['plan']

def test_ration_demand_survives_missing_price(tmp_path):
    replacements={'families':7,'ration_kg_per_family_day':3}
    claims=[
        fact(row['area'],row['entity'],row['field'],replacements[row['field']])
        if row['field'] in replacements else row
        for row in base_claims() if row['field']!='ration_price_per_kg'
    ]
    service=DocumentedService(tmp_path/'state.sqlite3',FixtureExtractor(claims))
    plan=service.ingest('Saat families hain, aur har family ko roz 3 kilo chahiye.')['plan']
    assert plan['status']=='needs_review'
    assert plan['summary']['ration_demand_kg']==105
    assert plan['summary']['ration_allocated_kg']==0
    assert plan['summary']['food_cost'] is None
    assert all(row['price'] is None and row['shortfall_kg']==21 for row in plan['areas']['food'])

def test_extractor_retries_misplaced_operation_headcount(tmp_path):
    class HeadcountExtractor(FixtureExtractor):
        def extract(self,raw,context,timeout,trace,feedback=''):
            if not feedback:
                self.claims=[
                    {**claim,'entity':'volunteer:unnamed'} if claim['field']=='volunteer_count' else claim
                    for claim in base_claims()
                ]
            else:
                assert 'volunteer_count belongs to operation:main' in feedback
                self.claims=base_claims()
            return super().extract(raw,context,timeout,trace,feedback)
    service=DocumentedService(tmp_path/'state.sqlite3',HeadcountExtractor(base_claims()))
    result=service.ingest('The relief team confirms a volunteer headcount without names.')
    assert result['latest_run']['model_calls']==2
    assert result['plan']['status']=='valid'
    assert result['plan']['summary']['volunteers']==8

def test_dated_rule_replacement_preserves_earlier_days(ready):
    service,original=ready
    days=original['plan']['days']
    rule={'table':'food','field':'allocated_kg','op':'lte','value':13}
    service.extractor=FixtureExtractor([
        fact('food','operation:main','ration_limit',rule,kind='rule'),
    ])
    service.ingest('A daily camp ration cap of 13 kg is in effect.')
    service.extractor=FixtureExtractor([
        fact('food','operation:main','ration_limit',{**rule,'value':19},True,kind='rule',effective_from=days[2]),
    ])
    result=service.ingest('The cap changes to 19 kg from the third day.')
    assert [row['allocated_kg'] for row in result['plan']['areas']['food']]==[13,13,16,16,16]
    assert all(rule['status']=='passed' for rule in result['plan']['constraint_results'])

@pytest.mark.parametrize(('amount','release','expected'),[
    (None,None,(None,None)),
    (17000,None,(17000,None)),
    (0,None,(0,0)),
    (17000,{'date':'2030-08-16','amount':17000},(17000,0)),
    (17000,{'date':'2030-08-12','amount':8500},(17000,8500)),
])
def test_fund_summary_distinguishes_unknown_from_zero(tmp_path,amount,release,expected):
    claims=[claim for claim in base_claims() if not claim['entity'].startswith('fund:')]
    if amount is not None:
        claims.extend([
            fact('budget','fund:regional','amount',amount),
            fact('budget','fund:regional','allowed_areas',['food']),
        ])
    if release:
        claims.append(fact('budget','fund:regional','releases',[release]))
    service=DocumentedService(tmp_path/'state.sqlite3',FixtureExtractor(claims))
    plan=service.ingest('Funding reported for the current relief operation.')['plan']
    assert (plan['summary']['total_funds'],plan['summary']['funds_released'])==expected
    if amount is not None:
        assert plan['areas']['budget'][-1]['released']==expected[1]
        if expected[1] is None:
            assert plan['areas']['budget'][-1]['balance'] is None

def test_saved_summary_does_not_display_legacy_placeholders():
    plan=build_plan([],[])
    legacy={**plan,'summary':{field:(0 if value is None else value) for field,value in plan['summary'].items()}}
    legacy['summary'].pop('funds_released')
    updated=normalize_saved_plan(legacy)
    for field in ('total_funds','funds_released','ration_demand_kg','spent','volunteers','transport_trips'):
        assert updated['summary'][field] is None


def submit_source(path,raw,*claims):
    extractor=FixtureExtractor([{**claim,'evidence':claim.get('evidence',raw)} for claim in claims])
    return Service(path,extractor).ingest(raw)


def test_semantic_evidence_checks_prevent_mismatched_quantities(ready):
    service, original=ready
    result=submit_source(service.path,'District office, notice: Counted 17 families. The shelter capacity is 84 people.',
        {**fact('shelter','operation:main','families',71,True),'evidence':'17 families'},
        {**fact('transport','vehicle:carrier','capacity_kg',84,True),'evidence':'shelter capacity is 84 people'})
    assert result['plan']['summary']['families']==original['plan']['summary']['families']
    assert not any(f['value'] in (71,84) for f in result['facts'])
    assert {d['status'] for d in result['messages'][-1]['decisions']}=={'needs_review'}


def test_unsupported_donor_does_not_become_spendable_money(ready):
    service,original=ready
    result=submit_source(service.path,'Neighbour contact: As stated in a notice, PKR 735,000 from donor Alpine. I cannot provide the original notice.',
        fact('budget','fund:alpine','amount',735000),
        fact('budget','fund:alpine','available',True))
    assert result['plan']['summary']['total_funds']==original['plan']['summary']['total_funds']
    assert not any(f['entity']=='fund:alpine' for f in result['facts'])


def test_revised_count_recalculates_estimates_but_accepts_direct_headcount(tmp_path):
    path=tmp_path/'state.sqlite3'
    first=submit_source(path,'District office: Counted 128 families, about 5 people per family.',
        fact('shelter','operation:main','families',128),
        fact('shelter','operation:main','people_per_family',5),
        fact('shelter','operation:main','population',640))
    assert first['plan']['summary']['people']==640
    assert not any(f['field']=='population' for f in first['facts'])
    revised=submit_source(path,'District office: Correction, 137 families confirmed.',
        fact('shelter','operation:main','families',137,True))
    assert revised['plan']['summary']['people']==685
    reported=submit_source(path,'District office: 701 people counted directly.',
        fact('shelter','operation:main','population',701))
    assert reported['plan']['summary']['people']==701


def test_scoped_truck_ban_keeps_other_vehicles_and_breakdown_stops_trips(ready):
    service,_=ready
    service.extractor=FixtureExtractor([
        fact('transport','vehicle:lorry','type','pickup'),
        fact('transport','vehicle:lorry','count',2),
        fact('transport','vehicle:lorry','capacity_kg',35),
        fact('transport','vehicle:lorry','cost_per_trip',40),
        fact('transport','vehicle:carrier','available_days',[f'2030-08-{n}' for n in range(10,15)]),
    ])
    service.ingest('Extra pickups are confirmed.')
    blocked=submit_source(service.path,'Transport office: Trucks cannot enter Alpha. Pickups can still enter.',
        {**fact('transport','camp:alpha','route_closed',True),'evidence':'Trucks cannot enter Alpha'})
    assert blocked['plan']['areas']['transport']
    assert {r['type'] for r in blocked['plan']['areas']['transport']}=={'pickup'}

    broken=submit_source(service.path,'Transport office: The Carrier truck has broken down and is unavailable for all operation days.',
        fact('transport','vehicle:carrier','available',None,kind='unknown'))
    assert any(f['status']=='active' and f['field']=='available_days' and f['value']==[] for f in broken['facts'])
    assert not any(r['vehicle']=='vehicle:carrier' for r in broken['plan']['areas']['transport'])
    assert any('no confirmed route for powered cold-chain medicine' in i['reason'] for i in broken['plan']['issues'])


def test_unplaced_demand_and_explicit_blackout_do_not_create_trips(ready):
    service,_=ready
    result=submit_source(service.path,'District office: 14 families have arrived and are confirmed.',
        fact('shelter','operation:main','families',14,True))
    plan=result['plan']
    assert plan['summary']['food_required_cost']==14000
    assert plan['summary']['ration_demand_kg']==140
    assert any(r['camp']=='unassigned' and r['shortfall_kg']>0 for r in plan['areas']['food'])
    assert all(r['camp']=='camp:alpha' for r in plan['areas']['transport'])
    updated=submit_source(service.path,'District office: No ration delivery is permitted on 2030-08-12.',
        fact('transport','operation:main','delivery_allowed',False,kind='unknown'))
    assert not any(r['day']=='2030-08-12' and r['cargo']=='food' for r in updated['plan']['areas']['transport'])
    assert any('delivery is prohibited' in i['reason'] for i in updated['plan']['issues'])


def test_legitimate_revision_and_credit_terms_stay_separate(ready):
    service,_=ready
    revised=submit_source(service.path,'Ration supplier: From 2030-08-12 onward ration is PKR 140/kg.',
        fact('food','operation:main','ration_price_per_kg','PKR 140/kg',effective_from='2030-08-12'))
    assert [row['price'] for row in revised['plan']['areas']['food']]==[100,100,140,140,140]
    updated=submit_source(service.path,'Finance lead: Only PKR 1,600 released on 2030-08-10; PKR 18,400 released on 2030-08-13. No credit is available.',
        {**fact('budget','fund:food','releases',[{'date':'2030-08-10','amount':1600},{'date':'2030-08-13','amount':18400}],kind='unknown'),'evidence':'Only PKR 1,600 released on 2030-08-10; PKR 18,400 released on 2030-08-13'},
        {**fact('budget','fund:food','available',False),'evidence':'No credit is available.'})
    food=[r for r in updated['plan']['areas']['food'] if r['day']<'2030-08-13']
    assert sum(r['cost'] for r in food)==1600
    assert sum(r['allocated_kg'] for r in food)==16
    assert updated['plan']['summary']['funds_released']==27000


def test_raw_release_schedule_survives_null_extraction(ready):
    service,_=ready
    changed=submit_source(service.path,
        'Finance lead: Only PKR 1,300 released by 2030-08-10; remaining PKR 18,700 released on 2030-08-13. No credit is available.',
        {**fact('budget','fund:food','releases',None,kind='unknown'),'evidence':'Only PKR 1,300 released by 2030-08-10; remaining PKR 18,700 released on 2030-08-13'},
        {**fact('budget','fund:food','credit_available',None,kind='unknown'),'evidence':'No credit is available.'})
    first_three=[row for row in changed['plan']['areas']['food'] if row['day']<'2030-08-13']
    assert sum(row['cost'] for row in first_three)==1300
    assert sum(row['allocated_kg'] for row in first_three)==13
    assert changed['plan']['summary']['funds_released']==27000


def test_scoped_assignment_cap_keeps_physical_capacity(ready):
    service,_=ready
    revised=submit_source(service.path,'Relief office: No more than 28 people may be assigned to Alpha, although its physical capacity is 40.',
        {**fact('shelter','camp:alpha','capacity',28),'evidence':'No more than 28 people may be assigned to Alpha'})
    assert revised['plan']['areas']['shelter'][0]['capacity']==40
    assert revised['plan']['areas']['shelter'][0]['people']==28
    assert revised['plan']['constraint_results'][0]['status']=='passed'
    assert revised['plan']['status']=='infeasible_or_violations'


def test_untyped_assignment_cap_is_recovered_from_explicit_source(ready):
    service,_=ready
    result=submit_source(service.path,'Relief office: At most 24 people may be assigned to Alpha, whose physical capacity is 40.',
        fact('shelter','camp:ALPHA','capacity_limit',None,kind='unknown'))
    row=result['plan']['areas']['shelter'][0]
    assert (row['camp'],row['capacity'],row['people'])==('camp:alpha',40,24)
    assert result['plan']['constraint_results'][0]['status']=='passed'


def test_assignment_limit_is_read_from_source_when_rule_shape_is_unsupported(ready):
    service,_=ready
    result=submit_source(service.path,'Relief office: No more than 20 people may be assigned to Alpha at any time.',
        fact('shelter','camp:alpha','occupancy',{'max_assigned':20},kind='rule'))
    assert result['plan']['areas']['shelter'][0]['people']==20
    assert result['plan']['areas']['shelter'][0]['capacity']==40
    assert result['plan']['constraint_results'][0]['status']=='passed'


def test_elliptical_citation_recovers_exact_excerpt_and_invalid_claim_is_held(ready):
    service,_=ready
    result=submit_source(service.path,
        'Transport lead: The carrier truck has no generator and no cold box. Shelter office confirms 9 families.',
        {**fact('transport','vehicle:carrier','cold_box',False,True),'evidence':'no generator ... no cold box'},
        {**fact('shelter','operation:main','families',90,True),'evidence':'90 families'})
    assert result['plan']['summary']['families']==8
    assert any(f['field']=='cold_box' and f['status']=='active' and f['value'] is False and f['evidence']=='no generator and no cold box' for f in result['facts'])
    assert any('citation could not be found' in x['reason'] for x in result['unknowns'])


def test_shared_trip_limit_is_kept_for_every_listed_vehicle(ready):
    service,_=ready
    raw='Transport lead: The carrier truck and auxiliary pickup are listed. Each vehicle may make up to 3 trips per day.'
    result=submit_source(service.path,raw,
        {**fact('transport','vehicle:carrier','max_trips_per_day',3,True),'evidence':'Each vehicle may make up to 3 trips per day'},
        {**fact('transport','vehicle:auxiliary','type','pickup'),'evidence':'auxiliary pickup'})
    accepted={f['entity']:f['value'] for f in result['facts'] if f['field']=='max_trips_per_day' and f['status']=='active'}
    assert accepted=={'vehicle:carrier':3,'vehicle:auxiliary':3}


def test_missing_mandatory_claim_is_reported_and_first_day_delivery_verified(ready):
    service,_=ready
    verified=submit_source(service.path,'Medical lead: Medicines and bedding must arrive on the first operation day.',
        fact('reading','operation:main','message',None,kind='irrelevant'))
    assert verified['plan']['constraint_results'][-1]['status']=='passed'
    flagged=submit_source(service.path,'Transport office: Every truck must follow the new curfew.',
        fact('reading','operation:main','message',None,kind='irrelevant'))
    assert flagged['plan']['constraint_results'][-1]['status']=='unknown'
    assert not flagged['plan']['areas']['transport']
    assert flagged['plan']['status']!='valid'
