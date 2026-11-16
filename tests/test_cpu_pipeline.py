import json
import sqlite3
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend.analysis_cache import AnalysisCache,cache_path
from backend.chunking import structural_units,retrieval_chunks
from backend.offline_pipeline import analyze,fingerprint
from backend.extraction import validate_provenance
from backend.main import create_app
from backend.models import Extraction
from backend.local_nlp import identity


def passages(*texts):return [{'id':f'p{i}','page':i+1,'text':s} for i,s in enumerate(texts)]
def result(*texts):
 p=passages(*texts);a=analyze(p);r=Extraction.model_validate(a['extraction']);validate_provenance(r,p);return a,r,p

def targets(r,label):
 ns={n.key:n for n in r.nodes};goal=next(n for n in r.nodes if n.statement.startswith(label))
 proof=next((e.target_key for e in r.edges if e.source_key==goal.key and e.type=='proved_by'),None)
 return [ns[e.target_key].statement for e in r.edges if e.source_key==(proof or goal.key) and e.type=='requires']


def test_proof_chunks_span_pdf_blocks_and_keep_exact_anchor_offsets():
 p=passages('Lemma 1. Every term is bounded above by a finite constant.','Theorem 2. The sequence is bounded.','Proof. By Lemma 1, every term has a finite upper bound.','This establishes the claimed conclusion. ■')
 units,_=structural_units(p);proof=next(u for u in units if u.role=='proof')
 assert len(proof.parts)==2 and proof.goal=='2'
 for u in units:
  for part in u.parts:assert part['quote']==p[int(part['passage_id'][1:])]['text'][part['start']:part['end']]
 a=analyze(p);r=Extraction.model_validate(a['extraction']);validate_provenance(r,p)
 assert targets(r,'Theorem 2.')[0].startswith('Lemma 1.')


def test_retrieval_children_reassemble_without_losing_structural_parent():
 p=passages('Proof of Theorem 2. '+('A detailed source argument is given here. '*150)+' ■')
 units,_=structural_units(p);chunks=retrieval_chunks(units,max_chars=500)
 assert len(chunks)>3 and len({c['unit_id'] for c in chunks})==1
 assert all(len(c['text'])<=500 and c['anchors'] for c in chunks)
 assert ' '.join(c['text'].strip() for c in chunks)==units[0].text


def test_relative_reference_excludes_proof_goal_and_crosses_blocks():
 a,r,_=result('Lemma 1. The sequence is nonnegative at every step.','Lemma 2. The sequence is positive at every step.','Proof. From the previous lemma, each term is nonnegative.','Adding a positive constant establishes the assertion. ■')
 assert targets(r,'Lemma 2.')==['Lemma 1. The sequence is nonnegative at every step.']


@pytest.mark.parametrize('sentence',[ 'We do not use Lemma 1 to establish this conclusion.','Unlike Lemma 1, this conclusion applies to another domain.','The proof is similar to Lemma 1, so we only outline a different argument.','See also Lemma 1 for a related result.'])
def test_negated_and_comparison_mentions_never_create_dependency(sentence):
 _,r,_=result('Lemma 1. Every term is bounded above by a finite constant.','Theorem 2. The independent conclusion holds.','Proof. '+sentence+' ■')
 assert not targets(r,'Theorem 2.')


def test_cue_in_another_sentence_does_not_license_a_reference():
 _,r,_=result('Lemma 1. Every term is bounded above by a finite constant.','Theorem 2. The independent conclusion holds.','Proof. We use a direct construction. For background see Lemma 1. ■')
 assert not targets(r,'Theorem 2.')


def test_external_citation_cannot_resolve_a_matching_local_label():
 _,r,_=result('Lemma 1. A local statement is available.','Theorem 2. An external result establishes the conclusion.','Proof. By Lemma 1 of [8], the claimed conclusion follows. ■')
 assert not targets(r,'Theorem 2.')


def test_ambiguous_same_scope_labels_abstain():
 a,r,_=result('Lemma 1. The first section states a boundedness property.','Lemma 1. Another statement has reused the same label.','Theorem 2. A result requiring disambiguation is stated.','Proof. By Lemma 1, the assertion follows. ■')
 assert not targets(r,'Theorem 2.')
 assert any(d['kind']=='ambiguous_reference' for d in a['diagnostics'])


def test_appendix_scopes_resolve_repeated_local_labels():
 _,r,_=result('A Appendix about bounded sequences','Lemma 1. The appendix A sequence is bounded above.','B Appendix about positive sequences','Lemma 1. The appendix B sequence is positive.','Theorem 2. The appendix B assertion follows.','Proof. By Lemma 1, the appendix B assertion follows. ■')
 assert targets(r,'Theorem 2.')==['Lemma 1. The appendix B sequence is positive.']


def test_joint_premises_are_preserved_without_pairwise_sufficiency():
 _,r,_=result('Lemma 1. The sequence is increasing.','Lemma 2. The sequence is bounded above.','Theorem 3. The sequence converges.','Proof. Combining Lemmas 1 and 2, the claim follows. ■')
 assert len(targets(r,'Theorem 3.'))==2
 assert not any(e.type=='derived_from' for e in r.edges)


def test_conditional_hypothesis_stays_unproved_and_condition_excludes_conclusion():
 a,r,_=result('Conjecture 1 (Anderson transition). A delocalized phase exists above dimension two.','Corollary 2. Assuming the Anderson transition occurs at d >= 3, the graph family exhibits a speedup.')
 hypothesis=next(n for n in r.nodes if n.type=='hypothesis');cor=next(n for n in r.nodes if n.type=='corollary')
 assert hypothesis.interpretation=='hypothesis' and hypothesis.evaluations.scientific_validity=='unknown'
 assert 'speedup' not in cor.conditions and cor.conditions.endswith('d >= 3')
 assert any(d['kind']=='conditional_statement' for d in a['diagnostics'])
 assert not targets(r,'Corollary 2.') # Named implicit premise is an explicit remaining limitation.


def test_result_statement_does_not_absorb_following_discussion():
 p=passages('Corollary 1. A conditional result holds in the specified regime.','This result follows from a separate argument discussed below.','We now discuss a distinct possible extension.')
 units,_=structural_units(p)
 assert next(u for u in units if u.role=='corollary').text==p[0]['text']


def test_equation_child_does_not_interrupt_its_proof():
 _,r,_=result('Theorem 1. The explicit equation establishes the bound.','Proof. We first derive a suitable equation.','a = b + c (7)','Using Equation 7, the desired claim follows. ■')
 assert any(n.type=='mathematical_relation' for n in r.nodes)
 assert targets(r,'Theorem 1.')==['a = b + c (7)']


def test_math_gap_is_reported_instead_of_reconstructed():
 a,r,_=result('Lemma 1. The gap satisfies Delta >= exp for a sufficiently large parameter.')
 assert any(d['kind']=='math_text_gap' for d in a['diagnostics'])
 assert 'exp for' in r.nodes[0].statement


def test_bm25_is_scoped_and_does_not_mutate_graph(tmp_path):
 cache=AnalysisCache(tmp_path/'cache.sqlite');p=passages('Lemma 1. The spectral gap determines the evolution timescale.')
 a,info=cache.get_or_build('one',lambda:analyze(p));before=json.dumps(a['extraction'],sort_keys=True)
 cache.get_or_build('two',lambda:analyze(passages('Lemma 1. A different document also discusses the spectral gap.')))
 hits=cache.search('one','spectral gap');assert hits and all(h['entry_key']=='one' for h in hits)
 assert json.dumps(cache.get_or_build('one',lambda:None)[0]['extraction'],sort_keys=True)==before
 assert cache.search('one','" OR * ; DROP TABLE chunks; --')==[]


def test_cache_hit_deleted_cache_rebuild_and_model_version_fingerprint(tmp_path,monkeypatch):
 p=passages('Lemma 1. The sequence is bounded above.');cache=AnalysisCache(tmp_path/'cache.sqlite');calls=[]
 def build():calls.append(1);return analyze(p)
 key=fingerprint(p,'auto');a,cold=cache.get_or_build(key,build);b,warm=cache.get_or_build(key,build)
 assert not cold['hit'] and warm['hit'] and len(calls)==1 and a==b
 cache.path.unlink()
 rebuilt,_=cache.get_or_build(key,build);assert rebuilt['extraction']==a['extraction'] and len(calls)==2
 monkeypatch.setattr('backend.offline_pipeline.identity',lambda:{**identity(),'model_version':'other'})
 assert fingerprint(p,'auto')!=key


def test_cache_payload_damage_is_rebuilt_without_canonical_database_changes(tmp_path):
 cache=AnalysisCache(tmp_path/'cache.sqlite');p=passages('Lemma 1. The bounded sequence has finite terms.')
 a,_=cache.get_or_build('one',lambda:analyze(p))
 with sqlite3.connect(cache.path) as db:db.execute("UPDATE entries SET payload='broken' WHERE key='one'")
 b,info=cache.get_or_build('one',lambda:analyze(p));assert not info['hit'] and b['extraction']==a['extraction']
 assert len(cache.search('one','sequence'))==1


def test_analysis_preview_and_search_do_not_create_scientific_proposals(tmp_path):
 app=create_app(tmp_path/'workspace');client=TestClient(app);doc=client.post('/api/demo').json()
 before=client.get('/api/export').json()['tables']
 a=client.get(f'/api/documents/{doc["id"]}/analysis');assert a.status_code==200,a.text
 assert a.json()['nlp']['model']=='en_core_web_sm' and not a.json()['cache']['hit']
 b=client.get(f'/api/documents/{doc["id"]}/analysis');assert b.json()['cache']['hit']
 hits=client.get(f'/api/documents/{doc["id"]}/analysis/search?q=Bell%20inequality').json()['results'];assert hits
 assert client.get('/api/export').json()['tables']==before


def test_extraction_persists_manifest_and_diagnostics_in_audit_history(tmp_path):
 client=TestClient(create_app(tmp_path/'workspace'));doc=client.post('/api/demo').json()
 r=client.post(f'/api/documents/{doc["id"]}/extract',json={});assert r.status_code==200,r.text
 run=client.get(f'/api/documents/{doc["id"]}/runs').json()[0]
 assert run['config']['analysis']['manifest'] and run['config']['analysis']['nlp']['model']=='en_core_web_sm'
 assert run['config']['analysis']['manifest'][0]['parts'][0]['passage_id']


def test_circular_proof_paths_are_flagged_but_experimental_evidence_is_not():
 a,r,_=result('Lemma 1. The first statement holds.', 'Proof. By Lemma 2, the result follows. QED.',
          'Lemma 2. The second statement holds.', 'Proof. By Lemma 1, the result follows. QED.')
 assert any(d['kind']=='dependency_cycle' for d in a['diagnostics'])
 a,r,_=result('We perform a controlled optical experiment and observe a reproducible increase in detector counts.')
 assert any(e.type=='tested_by' for e in r.edges)
 assert not any(d['kind']=='dependency_cycle' for d in a['diagnostics'])


def test_relative_context_does_not_borrow_an_unrelated_cue():
 a,r,_=result('Lemma 1. The first statement holds.', 'Lemma 2. The second statement holds.',
          'Proof. We use a different construction and discuss the previous lemma for context. QED.')
 assert not targets(r,'Lemma 2.')


def test_source_content_and_profile_invalidate_analysis_cache():
 p=passages('Lemma 1. The sequence remains bounded above.')
 changed=[{**p[0],'text':p[0]['text']+' Assume positivity.'}]
 assert fingerprint(p,'auto')!=fingerprint(changed,'auto')
 assert fingerprint(p,'auto')!=fingerprint(p,'experimental')


def test_damaged_cache_file_fails_actionably_without_deleting_it(tmp_path):
 path=tmp_path/'cache.sqlite';path.write_bytes(b'not a sqlite database')
 with pytest.raises(ValueError,match='disposable cache'):
  AnalysisCache(path).get_or_build('one',lambda:None)
 assert path.read_bytes()==b'not a sqlite database'
