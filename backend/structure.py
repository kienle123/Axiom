"""Conservative source-structure heuristics; explicit cues only, never verified entailment."""
import re
from .models import Anchor, Extraction, ExtractedNode, ExtractedEdge, NodeType

LABEL=r'(?:[0-9]+(?:\.[0-9]+)*[a-z]?|[A-Z](?:\.[0-9]+)*)'
HEAD=re.compile(r'(?:^|(?<=[.!?])\s+)(?P<kind>Theorem|Lemma|Proposition|Corollary|Proof|Derivation|Experiment|Equation)\b(?:\s+\(?(?P<label>'+LABEL+r')\)?(?=\s|[.:—]))?')
REF=re.compile(r'\b(Theorem|Lemma|Proposition|Corollary|Equation)s?\s*\(?('+LABEL+r')\)?(?=\s|[.,:;)]|$)',re.I)
CUE=re.compile(r'\b(using|by|from|requires?|depends?|applying|combine|combining|based on|invoke|follows?|derive|derived|obtain)\b',re.I)
MATH_TYPES={NodeType.theorem,NodeType.lemma,NodeType.proposition,NodeType.corollary}


def suggest_structure(passages, baseline, requested='auto'):
    nodes=[];edges=[];definitions={};seen={};linked=set()
    def add(kind,text,passage,notes):
        text=text.strip()
        if len(text)<3 or len(text)>12000:return None
        identity=(kind,text)
        if identity in seen:return seen[identity]
        if len(nodes)>=40:return None
        node=ExtractedNode(key=f's{len(nodes)}',type=kind,statement=text,original_statement=text,
            interpretation='author_assertion',anchors=[Anchor(passage_id=passage['id'],quote=text)],
            notes='Offline source-structure suggestion; scientific validity and completeness are unassessed. '+notes)
        nodes.append(node);seen[identity]=node
        return node
    def edge(source,target,kind,rationale,anchors):
        if not source or not target or source.key==target.key:return
        identity=(source.key,target.key,kind)
        if identity in linked or len(edges)>=100:return
        edges.append(ExtractedEdge(source_key=source.key,target_key=target.key,type=kind,rationale=rationale,anchors=[a.model_copy(deep=True) for a in anchors]))
        linked.add(identity)
    for passage in passages:
        matches=list(HEAD.finditer(passage['text']))
        previous=None
        for i,match in enumerate(matches):
            kind=match['kind'].lower();label=match['label']
            if kind in ('theorem','lemma','proposition','corollary','equation'):
                if not label:continue
                if not re.match(r'\s*(?:[.:—]|\(|(?:Let|For|Suppose|If|Assume|Every|There|The)\b)',passage['text'][match.end():]):continue
            text=passage['text'][match.start():matches[i+1].start() if i+1<len(matches) else len(passage['text'])].strip()
            if len(text)<20:continue
            node=add(NodeType.relation if kind=='equation' else NodeType(kind),text,passage,'Role comes from an explicit source heading.')
            if not node:continue
            if label:definitions.setdefault((kind,label.lower()),[]).append(node)
            if kind=='proof':
                explicit=re.match(r'Proof\s+(?:of|for)\s+(Theorem|Lemma|Proposition|Corollary)\s*\(?('+LABEL+r')',text,re.I)
                if explicit:
                    node._proof_target=(explicit[1].lower(),explicit[2].lower())
                elif previous and previous.type in MATH_TYPES:
                    edge(previous,node,'proved_by','The source places this proof immediately after the labeled mathematical claim in the same passage.',node.anchors)
            previous=node
    # Explicit proof-of labels may refer backwards or forwards in the paper.
    for node in list(nodes):
        target=getattr(node,'_proof_target',None)
        if target and len(definitions.get(target,[]))==1:
            edge(definitions[target][0],node,'proved_by','The source explicitly labels this as the proof of the mathematical claim.',node.anchors)

    # Add source sentences after reserving space for labeled results and proof structure.
    for candidate in baseline:
        if len(nodes)>=32:break
        passage=next(p for p in passages if p['id']==candidate.anchors[0].passage_id)
        sentence=candidate.original_statement
        # A single explicitly described procedure and result can be separated without inventing text.
        future=bool(re.search(r'\bwe\s+(?:will|plan|propose|aim|intend)\b',sentence,re.I))
        split=re.search(r'(?P<procedure>\b(?:we|We)\s+(?:perform|conduct|carry out)\b.{12,600}?)\s+(?:and|,\s*and)\s+(?:we\s+)?(?P<result>(?:find|ﬁnd|observe|measure|record)\b.+)',sentence)
        if split and not future:
            experiment=add(NodeType.experiment,split['procedure'].rstrip(' ,'),passage,'Performed procedure explicitly paired with the following reported result.')
            claim=add(NodeType.experimental_claim,split['result'],passage,'Reported experimental result; inspect the linked procedure and source context.')
            edge(claim,experiment,'tested_by','The source explicitly reports this result from the procedure in the same sentence.',candidate.anchors)
            edge(experiment,claim,'supports','This performed experiment is the source of the reported result; evidential support is not entailment.',candidate.anchors)
            continue
        using=re.match(r'Using\s+(?P<premise>[^.!?]{8,500}?),\s*(?:we\s+)?(?P<result>(?:obtain|derive|deduce|find|show)\b.+)',sentence,re.I)
        if using and not REF.search(using['premise']):
            premise=add(NodeType.assumption if re.search(r'approximation|assum',using['premise'],re.I) else NodeType.model,using['premise'],passage,'Explicitly named derivation input; the source does not establish its validity.')
            derivation=add(NodeType.derivation,sentence,passage,'Source describes a derivation step using the linked input; this is not a checked derivation.')
            claim=add(NodeType.claim,using['result'],passage,'Conclusion stated in the explicit derivation sentence.')
            edge(derivation,premise,'requires','The source explicitly names this input after “Using”.',candidate.anchors)
            edge(claim,derivation,'derived_from','The source states this conclusion as the result of the described derivation step.',candidate.anchors)
            continue
        experiment=not future and bool(re.search(r'\bwe\s+(?:perform|conduct|carry out|implement)\b.{0,100}\b(?:experiment|measurement|trial|readout|sequence)\w*',sentence,re.I))
        experimental=not future and (requested=='experimental' or bool(re.search(r'\b(experiment|measured|measurement|detector|readout|trials)\b',sentence,re.I)))
        kind=NodeType.experiment if experiment else NodeType.experimental_claim if experimental and re.search(r'\b(?:we\s+)?(?:find|ﬁnd|observe|measure|report|estimate)\w*',sentence,re.I) else NodeType.claim
        add(kind,sentence,passage,'Sentence role is a heuristic classification; review it against the source.')

    for node in list(nodes):
        if not CUE.search(node.original_statement):continue
        targets=[];ambiguous=False
        for match in REF.finditer(node.original_statement):
            # External references and duplicate local numbering cannot safely resolve a dependency.
            if re.match(r'\s*(?:\[|(?:of|in|from)\s)',node.original_statement[match.end():],re.I):continue
            labels=[match[2]]
            tail=node.original_statement[match.end():]
            while more:=re.match(r'\s*(?:,|and|&)\s*\(?('+LABEL+r')\)?(?=\s|[.,:;)]|$)',tail,re.I):
                labels.append(more[1]);tail=tail[more.end():]
            for label in labels:
                found=definitions.get((match[1].lower(),label.lower()),[])
                if len(found)!=1:ambiguous=True;continue
                target=found[0]
                goals={e.source_key for e in edges if e.type=='proved_by' and e.target_key==node.key}
                if target.key in goals:continue
                if target.key!=node.key and target not in targets:targets.append(target)
        if not targets or ambiguous:continue
        if node.type in (NodeType.proof,NodeType.derivation):
            for target in targets:edge(node,target,'requires','The reasoning explicitly invokes this labeled local result. Required inputs form a joint premise set.',node.anchors)
        elif len(targets)==1:
            edge(node,targets[0],'requires' if node.type in MATH_TYPES else 'derived_from','The source explicitly invokes this uniquely labeled local result as an input.',node.anchors)
        else:
            passage=next(p for p in passages if p['id']==node.anchors[0].passage_id)
            step=add(NodeType.derivation,node.original_statement,passage,'Joint dependence on multiple explicitly referenced results; no premise alone is asserted to imply the conclusion.')
            for target in targets:edge(step,target,'requires','Explicit co-premise of the joint reasoning step.',node.anchors)
            edge(node,step,'derived_from','The conclusion uses the linked results jointly through this reasoning step.',node.anchors)
    types={n.type for n in nodes}
    proof=bool(types & MATH_TYPES or NodeType.proof in types)
    experimental=bool(types & {NodeType.experiment,NodeType.experimental_claim})
    kind=requested if requested!='auto' else 'mixed' if proof and experimental else 'proof' if proof else 'experimental' if experimental else 'derivation' if NodeType.derivation in types else 'unknown'
    return Extraction(paper_kind=kind,understanding='Offline extraction identifies explicit headings, source sentences and dependency cues. It does not understand or validate the science.',nodes=nodes,edges=edges,limitations=[
        'Heuristic source-structure suggestions, not LLM scientific analysis.',
        'Dependencies require explicit local references or procedure/result cues; ambiguous numbering and unsupported connections are omitted.',
        'Proof and derivation completeness, assumptions and scientific validity require human review.',
        'At most 40 nodes and 100 relationships are proposed; source layouts and unsupported citation styles can be missed.'])
