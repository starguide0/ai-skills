"""Record generated test execution without changing the frozen benchmark score."""
import json
from pathlib import Path
import sys
import uuid

from probe import Probe
from series import IMAGE


def check(root):
    project=root/'project'
    p=Probe(root/'evidence')
    try:
        tests=list((project/'tests').glob('test*.py')) if (project/'tests').is_dir() else []
        if not tests:
            result={'test_status':'not_provided'}
        else:
            argv=['docker','run','--rm','--name','sdd-own-tests-'+uuid.uuid4().hex[:10],
                  '--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges',
                  '--user','1000:1000','--cpus','1','--memory','256m','--pids-limit','64',
                  '--tmpfs','/tmp:rw,noexec,nosuid,size=67108864','--env','PYTHONDONTWRITEBYTECODE=1',
                  '--mount',f'type=bind,source={project},target=/app,readonly','--workdir','/app',
                  '--entrypoint','python3',IMAGE,'-B','-m','unittest','discover','-s','tests','-v']
            run=p.run_tool(argv,timeout=40)
            result={'test_status':'pass' if run['exit_code']==0 else 'fail',
                    'stdout':run['stdout'],'stderr':run['stderr'],'exit_code':run['exit_code']}
        stage,_=p._active()
        p._append('candidate-tests',stage=stage['stage'],**result)
        print(json.dumps(result,ensure_ascii=False))
    finally:
        p.close()


if __name__=='__main__':
    check(Path(sys.argv[1]))
