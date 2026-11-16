import copy
import json
from pathlib import Path
import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from backend.extraction import OfflineProvider, extraction_input, validate_provenance
from backend.main import create_app
from backend.models import Extraction, Knowledge, NodeType

PROOF=[
    'Lemma 1. For every real x, its square is nonnegative.',
    'Theorem 2. For every real x, adding one to its square produces a positive number.',
    'Proof of Theorem 2. By Lemma 1, the square is nonnegative, and adding one makes it positive.'
]
JOINT=[
    'Lemma 1. The sequence is bounded above by a finite constant.',
    'Lemma 2. The sequence increases monotonically at each step.',
    'Theorem 3. The sequence converges to a finite limit. Proof. Combining Lemmas 1 and 2, we conclude that this sequence converges.'
]
EXPERIMENT='We perform 245 trials testing the CHSH inequality and we find S = 2.42 with an uncertainty of 0.20 in this experiment.'
DERIVATION='Using the weak coupling approximation, we derive a reduced equation for the system state valid over the stated perturbative regime.'

def extract(texts,kind='auto'):
    passages=[{'id':str(i),'page':i+1,'text':s} for i,s in enumerate(texts)]
    result,raw=OfflineProvider(kind).extract(passages)
    validate_provenance(result,passages)
    assert Extraction.model_validate_json(raw)==result
    assert all(set(n.evaluations.model_dump().values())=={'unknown'} for n in result.nodes)
    return result,passages

def pdf_bytes(texts):
    with pymupdf.open() as document:
        for text in texts:
            page=document.new_page()
            page.insert_textbox(pymupdf.Rect(50,50,560,700),text,fontsize=12)
        return document.tobytes()

@pytest.fixture
def api(tmp_path):return TestClient(create_app(tmp_path/'workspace'))

def proposed(client,texts=PROOF):
    doc=client.post('/api/documents',files={'file':('structure.pdf',pdf_bytes(texts),'application/pdf')}).json()
    response=client.post(f'/api/documents/{doc["id"]}/extract',json={'paper_kind':'auto'})
    assert response.status_code==200,response.text
    return doc,client.get('/api/graph').json(),response.json()

def knowledge(node):return {k:node[k] for k in Knowledge.model_fields}


def test_theorem_proof_lemma_dependency_has_no_circular_goal():
    result,_=extract(PROOF)
    nodes={n.type:n for n in result.nodes}
    assert result.paper_kind=='proof'
    edges={(e.source_key,e.type.value,e.target_key) for e in result.edges}
    assert (nodes[NodeType.theorem].key,'proved_by',nodes[NodeType.proof].key) in edges
    assert (nodes[NodeType.proof].key,'requires',nodes[NodeType.lemma].key) in edges
    assert (nodes[NodeType.proof].key,'requires',nodes[NodeType.theorem].key) not in edges


def test_joint_premises_are_not_separate_implications():
    result,_=extract(JOINT)
    proof=next(n for n in result.nodes if n.type==NodeType.proof)
    lemmas={n.key for n in result.nodes if n.type==NodeType.lemma}
    assert {e.target_key for e in result.edges if e.source_key==proof.key and e.type=='requires'}==lemmas
    assert not any(e.type=='derived_from' and e.target_key in lemmas for e in result.edges)


def test_nonproof_derivation_preserves_the_explicit_approximation():
    result,_=extract([DERIVATION],'derivation')
    nodes={n.type:n for n in result.nodes}
    assert nodes[NodeType.assumption].statement=='the weak coupling approximation'
    assert {(e.source_key,e.type.value,e.target_key) for e in result.edges}=={
        (nodes[NodeType.derivation].key,'requires',nodes[NodeType.assumption].key),
        (nodes[NodeType.claim].key,'derived_from',nodes[NodeType.derivation].key)}


def test_experiment_and_outcome_are_distinct_and_anchored():
    result,_=extract([EXPERIMENT],'experimental')
    nodes={n.type:n for n in result.nodes}
    assert nodes[NodeType.experiment].original_statement=='We perform 245 trials testing the CHSH inequality'
    assert nodes[NodeType.experimental_claim].original_statement.startswith('find S = 2.42')
    assert {e.type.value for e in result.edges}=={'tested_by','supports'}
    assert all(e.anchors[0].quote==EXPERIMENT for e in result.edges)


def test_independent_sentences_do_not_get_invented_dependencies():
    result,_=extract(['We report a measured frequency of 10 GHz under the explicitly stated laboratory conditions.',
                      'We observe an independent signal while using a different device in another experiment.'])
    assert result.nodes and result.edges==[]


def test_duplicate_or_external_labels_are_not_resolved_as_local_proof_inputs():
    result,_=extract([*PROOF,'Lemma 1. A different section uses the same number for a different proposition.'])
    assert not any(e.type=='requires' for e in result.edges)
    result,_=extract([PROOF[0], 'We show a new consequence by using Lemma 1 of [8], which was proved in a different paper with different assumptions.'])
    assert result.edges==[]


def test_model_selection_includes_late_proof_within_original_budget():
    passages=[{'id':str(i),'page':i+1,'text':'General background discussion with no explicit dependencies. '*120} for i in range(15)]
    passages += [{'id':'late-lemma','page':16,'text':PROOF[0]},{'id':'late-proof','page':17,'text':PROOF[2]}]
    supplied=extraction_input(passages)
    assert {'late-lemma','late-proof'}<={p['id'] for p in supplied}
    assert sum(len(p['text']) for p in supplied)<=28000
    assert [p['page'] for p in supplied]==sorted(p['page'] for p in supplied)


def test_fabricated_relationship_evidence_rejects_batch():
    result,passages=extract(PROOF)
    result.edges[0].anchors[0].quote='A fabricated relationship statement'
    with pytest.raises(ValueError,match='Relationship evidence'):validate_provenance(result,passages)


def test_relationship_types_validate_scientific_roles():
    result,_=extract(PROOF)
    data=result.model_dump(mode='json')
    edge=data['edges'][0]
    edge['type']='tested_by'
    with pytest.raises(ValidationError,match='performed experiment'):Extraction.model_validate(data)
    data=result.model_dump(mode='json');data['edges'][0]['anchors']=[]
    with pytest.raises(ValidationError):Extraction.model_validate(data)


def test_pending_claim_save_does_not_accept_and_survives_reopen(api):
    doc,graph,_=proposed(api)
    node=next(n for n in graph['nodes'] if n['type']=='theorem')
    edited=knowledge(node);edited['statement']='Theorem 2. A corrected canonical interpretation with scoped conditions.'
    response=api.patch(f'/api/nodes/{node["id"]}',json={'expected_version':1,'knowledge':edited})
    assert response.status_code==200,response.text
    assert response.json()['candidate'] and response.json()['version']==2
    reopened=TestClient(create_app(api.app.state.store.root))
    after=next(n for n in reopened.get('/api/graph').json()['nodes'] if n['id']==node['id'])
    assert after['candidate'] and after['statement']==edited['statement']
    assert after['original_statement']==node['original_statement'] and after['anchors']==node['anchors']
    with api.app.state.store.connect() as db:
        assert not db.execute('SELECT id FROM nodes WHERE id=?',(node['id'],)).fetchone()
        assert db.execute('SELECT status FROM proposals WHERE id=?',(node['id'],)).fetchone()[0]=='pending'
    assert api.patch(f'/api/nodes/{node["id"]}',json={'expected_version':1,'knowledge':edited}).status_code==409
    history=reopened.get(f'/api/history/{node["id"]}').json()
    assert [r['action'] for r in history]==['propose','edit_proposal']
    assert history[0]['after']['statement']==node['statement'] and history[1]['note']


def test_accept_after_several_draft_edits_uses_actual_version_and_content(api):
    _,graph,_=proposed(api)
    node=next(n for n in graph['nodes'] if n['type']=='lemma')
    edited=knowledge(node)
    for version in (1,2):
        edited['notes']=f'Draft edit {version}'
        assert api.patch(f'/api/nodes/{node["id"]}',json={'expected_version':version,'knowledge':edited}).status_code==200
    assert api.post(f'/api/proposals/{node["id"]}/review',json={'action':'accept','expected_version':3}).status_code==200
    after=next(n for n in api.get('/api/graph').json()['nodes'] if n['id']==node['id'])
    assert not after['candidate'] and after['version']==4 and after['notes']=='Draft edit 2'
    assert [r['version'] for r in api.get(f'/api/history/{node["id"]}').json()]==[1,2,3,4]
    edited['notes']='Edited after review'
    assert api.patch(f'/api/nodes/{node["id"]}',json={'expected_version':4,'knowledge':edited}).status_code==200


def test_draft_save_preserves_immutable_sources_and_rejected_proposals(api):
    _,graph,_=proposed(api)
    node=next(n for n in graph['nodes'] if n['candidate'])
    forged=knowledge(node);forged['original_statement']='Changed source'
    assert api.patch(f'/api/nodes/{node["id"]}',json={'expected_version':1,'knowledge':forged}).status_code==422
    assert api.post(f'/api/proposals/{node["id"]}/review',json={'action':'reject','expected_version':1}).status_code==200
    assert api.patch(f'/api/nodes/{node["id"]}',json={'expected_version':2,'knowledge':knowledge(node)}).status_code==404


def test_relationship_quotes_survive_acceptance_and_export(api):
    doc,graph,result=proposed(api)
    assert result['edges']==2 and result['paper_kind']=='proof'
    run=api.get(f'/api/documents/{doc["id"]}/runs').json()[0]
    assert run['config']['paper_kind']=='proof' and run['config']['relationship_count']==2
    edges=[e for e in graph['edges'] if not e.get('structural')]
    assert all(e['anchors'] for e in edges)
    for node in graph['nodes']:
        if node['candidate']:assert api.post(f'/api/proposals/{node["id"]}/review',json={'action':'accept','expected_version':node['version']}).status_code==200
    for edge in edges:
        response=api.post(f'/api/proposals/{edge["id"]}/review',json={'action':'accept','expected_version':1})
        assert response.status_code==200,response.text
    accepted=[e for e in api.get('/api/graph').json()['edges'] if e['type']!='reported_in']
    assert all(e['anchors'] and not e.get('candidate') for e in accepted)
    assert all('anchors' in json.loads(r['payload']) for r in api.get('/api/export').json()['tables']['proposals'] if r['kind']=='edge')


def test_model_receives_profile_and_new_roles_with_edge_evidence(api,monkeypatch):
    monkeypatch.setenv('AXIOM_MODEL_BASE_URL','http://127.0.0.1:1234/v1');monkeypatch.setenv('AXIOM_MODEL','fixture')
    requests=[]
    def server(request):
        payload=json.loads(request.content);requests.append(payload)
        data=json.loads(payload['messages'][1]['content'])
        result,_=OfflineProvider('proof').extract(data['passages'])
        return httpx.Response(200,json={'choices':[{'message':{'content':result.model_dump_json()}}]})
    real=httpx.Client
    monkeypatch.setattr('backend.extraction.httpx.Client',lambda **kw:real(transport=httpx.MockTransport(server),**kw))
    doc=api.post('/api/documents',files={'file':('theory.pdf',pdf_bytes(PROOF),'application/pdf')}).json()
    response=api.post(f'/api/documents/{doc["id"]}/extract',json={'mode':'model','paper_kind':'proof','allow_transmission':True})
    assert response.status_code==200,response.text
    assert response.json()['edges']==2
    assert json.loads(requests[0]['messages'][1]['content'])['paper_kind_requested']=='proof'
    schema=requests[0]['response_format']['json_schema']['schema']
    assert 'experiment' in schema['$defs']['NodeType']['enum']
    assert 'anchors' in schema['$defs']['ExtractedEdge']['required']


def test_proposed_future_experiment_is_not_a_performed_experiment():
    result,_=extract(['We propose to measure the emitted photons in a future experiment and report the outcome once the device is available.'],'experimental')
    assert result.nodes and not any(n.type in (NodeType.experiment,NodeType.experimental_claim) for n in result.nodes)
    assert result.edges==[]


def test_type_edits_cannot_break_reviewed_relationship_roles(api):
    _,graph,_=proposed(api)
    for node in graph['nodes']:
        if node['candidate']:api.post(f'/api/proposals/{node["id"]}/review',json={'action':'accept','expected_version':1})
    edge=next(e for e in graph['edges'] if e['type']=='proved_by')
    assert api.post(f'/api/proposals/{edge["id"]}/review',json={'action':'accept','expected_version':1}).status_code==200
    proof=next(n for n in api.get('/api/graph').json()['nodes'] if n['type']=='proof')
    edited=knowledge(proof);edited['type']='experiment'
    response=api.patch(f'/api/nodes/{proof["id"]}',json={'expected_version':proof['version'],'knowledge':edited})
    assert response.status_code==422 and 'existing proved_by connection' in response.json()['detail']
