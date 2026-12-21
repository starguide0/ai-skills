"""Pre-consent semantic ownership inspection; Python checks coverage and declared owners."""
import json
import workflow_policy
from spec_runtime import require


def schema():
    def obj(fields):
        return {'type':'object','properties':fields,'required':list(fields),'additionalProperties':False}
    text={'type':'string'}
    classifications={'type':'array','items':obj({'path':text,'rule_id':text,
            'category':{'type':'string','enum':list(workflow_policy.load('content-policy')['categories'])},
            'reason':text})}
    return obj({'result':{'anyOf':[
        obj({'verdict':{'type':'string','enum':['pass']},'classifications':classifications,
             'findings':{'type':'array','items':text,'maxItems':0}}),
        obj({'verdict':{'type':'string','enum':['changes_required','inconclusive']},'classifications':classifications,
             'findings':{'type':'array','items':text,'minItems':1}})]}})


def validate(value, configuration, candidates):
    require(isinstance(value,dict) and set(value)=={'verdict','classifications','findings'},'Invalid candidate content review')
    require(value['verdict']=='pass' and not value['findings'],
        'Candidate semantic ownership review requires correction: '+json.dumps(value,ensure_ascii=True))
    policy=workflow_policy.load('content-policy');expected={}
    for doc in configuration['documents']:
        if doc['path'] not in candidates:continue
        spec=json.loads(candidates[doc['path']])
        for rule in spec['rules']:expected[doc['path'],rule['id']]=doc
    seen=set()
    require(isinstance(value['classifications'],list) and isinstance(value['findings'],list),'Invalid classification lists')
    for row in value['classifications']:
        require(isinstance(row,dict) and set(row)=={'path','rule_id','category','reason'},'Invalid rule classification')
        key=(row['path'],row['rule_id'])
        require(key in expected and key not in seen,'Unknown or duplicate rule classification')
        require(isinstance(row['reason'],str) and row['reason'].strip(),'Classification reason required')
        seen.add(key);doc=expected[key]
        allowed=doc.get('content_categories',policy['document_kinds'].get(doc['kind']))
        require(allowed is not None and row['category'] in allowed,
            'Candidate rule belongs to a different owner: '+str(key)+' category='+row['category']+' owner='+doc['kind'])
    require(seen==set(expected),'Candidate review omits normative rules')
    require(value['verdict']=='pass' and not value['findings'],
        'Candidate semantic ownership review requires correction: '+json.dumps(value,ensure_ascii=True))
