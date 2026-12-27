"""Run cases in isolated processes. Existing successful outputs are reused."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

def choose(manifest,suite):
    seen = Counter()
    for m in sorted(manifest,key=lambda m:(m['shard'],m['row'])):
        if m['shard']%3==0 or m['3DINK_PRIZE_ALLOWED'] is not True:
            raise ValueError("unexpected development or excluded record")
        rank = seen[m['shard']]
        seen[m['shard']] += 1
        if suite=='primary' and rank==0 or suite=='centers' and rank<3 or suite=='other' and rank:
            yield m

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('data',type=Path)
    p.add_argument('results',type=Path)
    p.add_argument('suite',choices=['centers','primary','other'])
    p.add_argument('--method',choices=['both','slim','pyramid'],default='both')
    p.add_argument('--save-uv',type=Path)
    p.add_argument('--shards',nargs='*',type=int)
    p.add_argument('--min-available-mib',type=int,default=0,
                   help='exit before the next case if Linux MemAvailable is lower')
    args = p.parse_args()
    args.results.mkdir(exist_ok=True,parents=True)
    if args.suite=='other' and args.method=='slim':
        p.error("the additional full-size records use the proposed method only")
    sources = [ROOT/f for f in ['papyrus.py','flatten.cpp','measures.py','topology.py',
                                'bench/measure_case.py','bench/test-manifest.json']]
    tag = hashlib.sha256(b'\0'.join(f.read_bytes() for f in sources)).hexdigest()
    (args.results/'protocol.txt').touch(exist_ok=True)
    old = (args.results/'protocol.txt').read_text().strip()
    if old and old!=tag:
        raise ValueError("sources changed, please choose a new result directory")
    (args.results/'protocol.txt').write_text(tag+'\n')
    subset = 'center80' if args.suite=='centers' else 'full'
    cases = list(choose(json.loads((HERE/'test-manifest.json').read_text()),args.suite))
    jobs = []
    for i,m in enumerate(cases):
        if args.shards is not None and m['shard'] not in args.shards:
            continue
        order = ['pyramid'] if args.suite=='other' else (['slim','pyramid'] if i%2 else ['pyramid','slim'])
        for method in order:
            if args.method in ('both',method):
                jobs.append((m['id'],method))
    print(f'{len(jobs)} cases, source set {tag}',flush=True)
    nfail = 0
    for j,(name,method) in enumerate(jobs):
        if not re.fullmatch(r'[A-Za-z0-9_-]+',name):
            raise ValueError("unexpected record id")
        run = f'{name}.{subset}.{method}'
        path = args.results/(run+'.json')
        if path.exists():
            rows = json.loads(path.read_text())
            if rows[-1]['method']!=method or rows[-1]['id']!=name or rows[-1]['subset']!=subset:
                raise ValueError("mismatched prior output")
            continue
        if args.min_available_mib and Path('/proc/meminfo').exists():
            line, = [s for s in Path('/proc/meminfo').read_text().splitlines() if s.startswith('MemAvailable:')]
            available = int(line.split()[1])//1024
            if available<args.min_available_mib:
                print('Paused before',run,'with available MiB',available,flush=True)
                return 75
        cmd = [sys.executable, str(HERE/'measure_case.py'),method,subset,str(args.data),name]
        if args.save_uv:
            cmd += ['--save-uv',str(args.save_uv)]
        t = time.monotonic()
        result = subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            if result.returncode != 0:
                raise ValueError(f'exit {result.returncode}')
            a = json.loads(result.stdout)
            if a[-1]['method']!=method or a[-1]['id']!=name:
                raise ValueError('invalid case output')
            temp = path.with_suffix('.tmp')
            temp.write_text(json.dumps(a,indent=1,allow_nan=False)+'\n')
            temp.rename(path)
            status='recorded'
        except (KeyError,ValueError,IndexError) as ex:
            status = 'FAILED'
            nfail += 1
            with path.with_suffix('.error').open('a') as out:
                out.write(str(ex)+'\n'+result.stderr[-4000:]+'\n'+result.stdout[:500]+'\n')
        print(j+1,len(jobs),run,status,round(time.monotonic()-t,2),flush=True)
    return int(nfail>0)

if __name__=='__main__':
    sys.exit(main())
