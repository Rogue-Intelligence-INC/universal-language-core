"""Language-free identity/use relations and source-bound scope algebra.

These are type contracts, not words to match in text. A caller supplies
semantic proposals. The kernel preserves alternatives, checks coordinates and
couples constraints; it neither infers sentence meaning nor grants emit rights.
"""
import hashlib
import json
from .algebra import ConceptSet
from .identity import surface_units

IDENTITIES = ('entity', 'literal', 'attribute', 'unit', 'relation', 'operator', 'text')
USES = ('participant', 'filter', 'property', 'quantity', 'operation',
        'assertion', 'control', 'background', 'operand')
STATES = ('requested', 'asserted', 'hypothetical', 'quoted')
POLARITIES = ('positive', 'negative')
RELATIONS = {
    'participant': ('entity',), 'filter': ('entity', 'literal', 'attribute', 'unit', 'relation'),
    'property': ('attribute', 'relation'), 'quantity': ('literal', 'operator'),
    'operation': ('operator',), 'assertion': ('text', 'relation'),
    'control': ('text',), 'background': ('text',), 'operand': IDENTITIES,
}
PROTOCOL = 'distinctions-v1'


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(',', ':')).encode()).hexdigest()


def _choices(values, domain):
    if (not isinstance(values, list) or any(not isinstance(v, str) or v not in domain for v in values)
            or len(set(values)) != len(values)):
        raise ValueError('invalid_distinction_candidates')
    return sorted(values)


def distinction_frame(text, origin, revision, nodes=(), scopes=(), *, complete=False):
    if (not isinstance(text, str) or not isinstance(origin,str) or not origin
            or not isinstance(revision,str) or not revision or type(complete) is not bool):
        raise ValueError('invalid_distinction_provenance')
    boundaries = {0};offset = 0
    for atom in surface_units(text):
        offset += len(atom);boundaries.add(offset)
    def span(row):
        a,b = row['start'],row['end']
        if (type(a) is not int or type(b) is not int or not 0 <= a < b <= len(text)
                or a not in boundaries or b not in boundaries):
            raise ValueError('unbound_distinction_span')
        return {'id':row['id'],'start':a,'end':b,'text':text[a:b]}
    def rows(items, fields):
        result=[]
        for row in items:
            if (not isinstance(row,dict) or set(row) != {'id','start','end',*fields}
                    or not isinstance(row['id'],str) or not row['id']):
                raise ValueError('invalid_distinction_record')
            result.append(span(row) | {k:_choices(row[k],d) for k,d in fields.items()})
        if len({r['id'] for r in result}) != len(result):raise ValueError('duplicate_distinction_id')
        return sorted(result,key=lambda r:r['id'])
    node_rows=rows(nodes,{'identity':IDENTITIES,'usage':USES})
    scope_rows=rows(scopes,{'state':STATES,'polarity':POLARITIES})
    seen=set()
    for scope in scope_rows:
        key=(scope['start'],scope['end'],tuple(scope['state']),tuple(scope['polarity']))
        if key in seen:raise ValueError('duplicate_scope_operator')
        seen.add(key)
    for a in scope_rows:
        for b in scope_rows:
            if a['start'] < b['start'] < a['end'] < b['end']:
                raise ValueError('crossing_scope_intervals')
    body={'protocol':PROTOCOL,'origin':str(origin),'revision':str(revision),
          'text_sha256':_digest(text),'text_length':len(text),'nodes':node_rows,'scopes':scope_rows,'complete':complete,
          'authority':'semantic_proposal_not_fact_permission'}
    return body | {'id':'distinction:'+_digest(body)}


def replay_distinctions(frame, text, origin, revision):
    try:
        nodes=[{k:v for k,v in n.items() if k!='text'} for n in frame['nodes']]
        scopes=[{k:v for k,v in n.items() if k!='text'} for n in frame['scopes']]
        return frame==distinction_frame(text,origin,revision,nodes,scopes,complete=frame['complete'])
    except (ValueError,TypeError,KeyError):return False


def couple_distinctions(frame, constraints=()):
    allowed=ConceptSet(json.dumps([i,u]) for u,identities in RELATIONS.items() for i in identities)
    known={n['id'] for n in frame['nodes']}
    grouped={}
    for row in constraints:
        if not isinstance(row,dict) or set(row)!={'id','identity','usage'} or row['id'] not in known:
            raise ValueError('foreign_distinction_constraint')
        grouped.setdefault(row['id'],[]).append(row)
    result=[]
    for node in frame['nodes']:
        identities=_choices(node['identity'],IDENTITIES) or list(IDENTITIES)
        uses=_choices(node['usage'],USES) or list(USES)
        mass=ConceptSet(json.dumps([i,u]) for i in identities for u in uses) & allowed
        for constraint in grouped.get(node['id'],[]):
            ids=_choices(constraint['identity'],IDENTITIES) or list(IDENTITIES)
            purposes=_choices(constraint['usage'],USES) or list(USES)
            mass=mass & ConceptSet(json.dumps([i,u]) for i in ids for u in purposes)
        pairs=[json.loads(p) for p in mass.sorted()]
        status=('conflict' if not pairs else 'resolved' if len(pairs)==1 else
                'unknown' if not node['identity'] or not node['usage'] else 'ambiguous')
        result.append({'id':node['id'],'candidates':pairs,'status':status})
    return {'frame_id':frame['id'],'complete':frame['complete'],'nodes':result,
            'formula':'compatible = identity × usage ∩ registered_relations ∩ typed_constraints'}


def entails_usage(coupling, node_id, uses):
    if not coupling['complete']:return False
    row=next((n for n in coupling['nodes'] if n['id']==node_id),None)
    return bool(row and row['candidates'] and all(u in uses for _,u in row['candidates']))


def scope_effect(frame, start, end):
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= frame['text_length']:
        raise ValueError('unbound_scope_target')
    # Every overlapping operator remains relevant to the requested witness.
    # A broad witness cannot silently discard a conditional subinterval.
    operators=[s for s in frame['scopes'] if s['start'] < end and start < s['end']]
    cuts=sorted({start,end,*[max(start,s['start']) for s in operators],
                 *[min(end,s['end']) for s in operators]})
    cells=[]
    for a,b in zip(cuts,cuts[1:]):
        active=[s for s in operators if s['start']<=a and b<=s['end']]
        known=bool(frame['complete'] and active and
                   all(len(s['state'])==1 and len(s['polarity'])==1 for s in active))
        sign=1
        for scope in active:
            if scope['polarity']==['negative']:sign *= -1
        asserted=bool(known and all(s['state']==['asserted'] for s in active))
        cells.append({'start':a,'end':b,'known':known,'asserted':asserted,
                      'polarity':sign if known else None,'actual_positive':bool(asserted and sign==1)})
    signs={c['polarity'] for c in cells}
    return {'scope_ids':[s['id'] for s in operators],'known':all(c['known'] for c in cells),
            'asserted':all(c['asserted'] for c in cells),
            'polarity':next(iter(signs)) if len(signs)==1 else None,
            'actual_positive':all(c['actual_positive'] for c in cells),'cells':cells,
            'formula':'actual = all_cells(complete ∧ all_asserted_scopes ∧ product(active_scope_polarity)=+1)'}
