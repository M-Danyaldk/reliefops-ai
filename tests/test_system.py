"""Synthetic fixtures only; none are loaded by application code."""
import json
from pathlib import Path
import pytest
from reliefops.schema import Extraction
from reliefops.service import Service
from reliefops.reports import text_report,pdf_report,report
from reliefops.planner import build_plan

class FixtureExtractor:
    def __init__(self, claims, date=None):
        self.claims=claims
        self.date=date
    def extract(self,raw,context,timeout,trace,feedback=''):
        # Explicitly synthetic provider; never used by the production CLI/API.
        data={'messages':[{'raw':raw,'sender':'Fixture source','date':self.date,'claims':[{**c,'evidence':raw,'reason':'Synthetic test fixture'} for c in self.claims]}]}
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
    s=Service(tmp_path/'state.sqlite3',FixtureExtractor(base_claims()));snapshot=s.ingest('Synthetic test pack, not a judging input.');assert snapshot['plan'] is not None, snapshot['latest_run'];assert snapshot['plan']['status']=='valid',snapshot['plan']['issues'];return s,snapshot

def test_initial(ready):
    _,s=ready;p=s['plan'];assert p['summary']['families']==8;assert p['summary']['people']==32;assert p['summary']['ration_demand_kg']==80;assert p['summary']['food_cost']==8000;assert len(p['days'])==5;assert len(p['areas']['shifts'])==10;assert s['runs'][0]['usage']['unreported_calls']==1
    assert all(x['balance']>=0 for x in p['areas']['budget']);assert all(x['load_kg']<=x['capacity_kg'] for x in p['areas']['transport'])

def test_price_update(ready):
    service,s=ready;service.extractor=FixtureExtractor([fact('food','operation:main','ration_price_per_kg',125,True)]);new=service.ingest('Synthetic price replacement');assert new['plan']['summary']['food_cost']==10000;assert new['plan']['version']==2;assert len(new['runs'][-1]['calls'])==1;assert new['runs'][-1]['calls'][0]['number']==2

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
    _,s=ready;assert 'CALL 1' in text_report(s);assert 'RUN TOKEN TOTAL' in text_report(s);assert report(s)['total_usage']['unreported_calls']==1;pdf=pdf_report(s);assert pdf.startswith(b'%PDF');(tmp_path/'report.pdf').write_bytes(pdf)

def test_duplicate(ready):
    service,s=ready;new=service.ingest('Synthetic test pack, not a judging input.');assert new['latest_run']['status']=='duplicate';assert new['latest_run']['calls']==[]

def test_irrelevant_message_does_not_start_or_change_plan(tmp_path):
    irrelevant=fact('reading','operation:main','irrelevant',None,kind='irrelevant')
    service=Service(tmp_path/'state.sqlite3',FixtureExtractor([irrelevant]))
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
    service=Service(tmp_path/'state.sqlite3',FixtureExtractor([irrelevant]))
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
    service=Service(tmp_path/'state.sqlite3',FixtureExtractor([
        fact('medical','operation:main','unconfirmed_coverage',None,kind='unknown'),
    ]))
    result=service.ingest('The doctor rota is uncertain and needs review.')
    assert result['plan']['status']=='needs_review'
    assert result['latest_run']['affected']
    assert result['history']==[result['plan']]

def test_api_endpoints(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from reliefops import api
    service=Service(tmp_path/'api.sqlite3',FixtureExtractor(base_claims()));monkeypatch.setattr(api,'Service',lambda:service);monkeypatch.setenv('RELIEFOPS_OUTPUT',str(tmp_path/'exports'))
    with TestClient(api.app) as client:
        assert client.get('/api/health').status_code==200
        assert client.get('/api/plan').json() is None
        response=client.post('/api/messages',files={'file':('synthetic.txt',b'Synthetic API input','text/plain')});assert response.status_code==200,response.text
        assert response.json()['plan']['status']=='valid'
        for path in ('plan/shelter','plan/food','plan/transport','plan/medical','plan/budget','plan/shifts','plans/history','messages','trace','changes','runs/1'):
            assert client.get('/api/'+path).status_code==200,path
        for f in ('json','txt','pdf'):
            r=client.get('/api/export?format='+f);assert r.status_code==200;assert 'attachment' in r.headers['content-disposition']
        assert client.get('/api/export?format=pdf').content.startswith(b'%PDF')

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
    service=Service(tmp_path/'state.sqlite3',FixtureExtractor(base_claims(),'2030-08-04'))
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
    service=Service(tmp_path/'state.sqlite3',FixtureExtractor(claims))
    plan=service.ingest('Saat families hain, aur har family ko roz 3 kilo chahiye.')['plan']
    assert plan['status']=='needs_review'
    assert plan['summary']['ration_demand_kg']==105
    assert plan['summary']['ration_allocated_kg']==0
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
    service=Service(tmp_path/'state.sqlite3',HeadcountExtractor([]))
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
