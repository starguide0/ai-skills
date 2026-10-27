"""Summarize immutable assessment records; no candidate/evaluator execution."""
import json
from pathlib import Path
import statistics
import sys

from probe import Probe


def summarize(base):
    rows=[]
    for root in sorted(base.iterdir()):
        if not (root/'evidence'/'evidence.sqlite').is_file():
            continue
        p=Probe(root/'evidence')
        try:
            report=p.report()
            events=p.events()
            candidate_tests=[e for e in events if e['kind']=='candidate-tests']
            initial=[e for e in report['assessments'] if e['phase']=='initial']
            scores=[e['score'] for e in initial if e['score'] is not None]
            rows.append({'run':root.name,'stages':report['completed_stages'],
                         'first_pass_stages':sum(e['status']=='pass' for e in initial),
                         'first_failed_stages':sum(e['status']=='fail' for e in initial),
                         'unmeasured_stages':sum(e['status']=='unmeasured' for e in initial),
                         'mean_score':round(statistics.mean(scores),2) if scores else None,
                         'worst_stage_score':min(scores) if scores else None,
                         'full_success':report['initial_full_success'],
                         'score_100_gate_failures':sum(e['status']=='fail' and e['score']==100 for e in initial),
                         'candidate_test_failures':sum(e['kind']=='candidate-tests' and e.get('test_status')=='fail' for e in events),
                         'candidate_failed_stages':[e['stage'] for e in candidate_tests if e.get('test_status')=='fail'],
                         'final_candidate_test_status':candidate_tests[-1].get('test_status') if candidate_tests else None,
                         'criterion_passes':{key:sum(e['results'].get(key,{}).get('status')=='pass' for e in initial)
                                             for key in ('spec','behavior','regression','migration','process','impact')},
                         'questions':sum(e.get('role')=='question' for e in events),
                         'rejected_proposals':sum(e['kind']=='proposal-review' and not e['accepted'] for e in events),
                         'assessments':[{k:e[k] for k in ('stage','phase','status','score','results','violations','issues')} for e in initial]})
        finally:
            p.close()
    output={'runs':rows,'completed_runs':sum(r['stages']==8 for r in rows),
            'full_success_runs':sum(r['full_success'] for r in rows),
            'conditions':'SDD-assisted, same inherited model, new agent per stage; no no-skill control',
            'measurement_limits':['policy JSON exact values, not full prose semantic proof',
                                  'question presence measured; question quality requires independent review',
                                  'impact score reuses regression/migration evidence, not independent evidence',
                                  'agent filesystem isolation procedural; candidate execution in Docker']}
    (base/'aggregate.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps([{k:v for k,v in r.items() if k!='assessments'} for r in rows],ensure_ascii=False,indent=2))
    return output


if __name__=='__main__':
    summarize(Path(sys.argv[1]))
