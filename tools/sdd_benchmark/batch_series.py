"""Controller convenience: parallelize three independent repetitions, never stages."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent


def main():
    base,domain,stage,action=Path(sys.argv[1]),sys.argv[2],sys.argv[3],sys.argv[4]
    response=sys.argv[5] if len(sys.argv)>5 else None
    def run(repeat):
        root=base/f'{domain}-r{repeat}'
        commands=[]
        if action=='finalize':
            commands.append([sys.executable,str(HERE/'candidate_checks.py'),str(root)])
        args=[sys.executable,str(HERE/'series.py'),action,str(root),stage]
        if action=='ingest':
            args.append(str(root/'outbox'/stage/f'response-{response}.json'))
        commands.append(args)
        collected=[]
        for argv in commands:
            result=subprocess.run(argv,text=True,encoding='utf-8',capture_output=True,timeout=300)
            if result.returncode:
                return {'run':root.name,'error':result.stderr,'stdout':result.stdout,'exit':result.returncode}
            for line in result.stdout.splitlines():
                payload=json.loads(line)
                if 'results' in payload:
                    payload['failed_results']={k:v for k,v in payload.pop('results').items() if v['status']!='pass'}
                if payload.get('test_status')=='pass':
                    payload.pop('stdout',None)
                    payload.pop('stderr',None)
                collected.append(payload)
        return {'run':root.name,'output':collected}
    with ThreadPoolExecutor(max_workers=3) as executor:
        for result in executor.map(run,(1,2,3)):
            print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()
