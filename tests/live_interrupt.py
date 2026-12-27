import os,tempfile,subprocess,signal,time
from pathlib import Path
with tempfile.TemporaryDirectory() as td:
    home=Path(td); p=home/'project';state=home/'state'; b=home/'bin'
    for d in (p,state,b):d.mkdir()
    (p/'a.txt').write_text('unchanged')
    env=dict(PATH=str(b)+':/usr/bin:/bin',HOME=td,MITOSIS_DIR=str(state))
    tar=b/'tar'
    tar.write_text('#!/bin/sh\necho ready > "$HOME/ready"\nsleep 30\n')
    tar.chmod(0o700)
    args=['out/mitosis','handoff',str(p),'test','--agent','stand-in']
    subprocess.run(args+['--look'],env=env,capture_output=True,check=True)
    before=set(state.rglob('*'))
    child=subprocess.Popen(args,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True)
    try:
        for i in range(100):
            if (home/'ready').exists():break
            time.sleep(.025)
        assert (home/'ready').exists()
        os.killpg(child.pid,signal.SIGINT)
        out,err=child.communicate(timeout=5)
        print('Ctrl-C in pack:',child.returncode, 'added', [str(f.relative_to(state)) for f in set(state.rglob('*'))-before])
        assert child.returncode != 0 and set(state.rglob("*")) == before
        assert (p/'a.txt').read_text()=='unchanged'
    finally:
        try:os.killpg(child.pid,signal.SIGKILL)
        except ProcessLookupError:pass
        child.wait()
