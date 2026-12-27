"""Additional full-size SLIM 50 comparison on every primary pair.

This is a separate validation. Run the 50 iterations in one call, with
no Python checkpointing, and re-run the proposed solver in a new process.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from run import choose,ROOT,HERE

def worker(rec,method,data,maps):
    from measure_case import np,run,p,digest,rss,score,datetime,timezone
    name = rec['id']
    if method=='pyramid':
        return run(method,rec,'full',data,maps)
    import igl
    xyz = np.load(data/(name+'.npy'),allow_pickle=False)
    if (digest(xyz.astype('<f4',copy=False))!=rec['sha256_f32_xyz'] or
            list(xyz.shape)!=rec['shape'] or xyz.dtype!=np.float32):
        raise ValueError('input mismatch')
    valid = xyz[...,0]>=0
    if not valid.all():
        raise ValueError('this replication uses only the dense primary patches')
    info = dict(id=name,scroll=rec['scroll'],shard=rec['shard'],row=rec['row'],
                subset='full',method='slim',rows=xyz.shape[0],cols=xyz.shape[1],
                xyz_sha256=digest(xyz),utc=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                rss_before=rss(),steps=50)
    t0,t1 = time.process_time(),time.perf_counter()
    faces = p.faces(valid)
    grid = p.grid(valid.shape,2.)
    F = np.asfortranarray(faces,np.int32)
    V = np.asfortranarray(xyz.reshape(-1,3),np.float64)
    U = np.asfortranarray(grid.reshape(-1,2),np.float64)
    pins = np.empty(0,np.int32)
    fixed = np.empty((0,2),np.float64)
    pack_cpu,pack_wall = time.process_time()-t0,time.perf_counter()-t1
    t0,t1 = time.process_time(),time.perf_counter()
    parameters = igl.slim_precompute(V,F,U,igl.SYMMETRIC_DIRICHLET,pins,fixed,0.)
    prep_cpu,prep_wall = time.process_time()-t0,time.perf_counter()-t1
    result = igl.slim_solve(parameters,50)
    cpu,wall,peak = time.process_time()-t0,time.perf_counter()-t1,rss()
    uv = np.array(result.reshape(grid.shape),order='C',copy=True)
    del parameters
    info.update(pack_cpu=pack_cpu,pack_wall=pack_wall,precompute_cpu=prep_cpu,
                precompute_wall=prep_wall,core_cpu=cpu,core_wall=wall,
                cpu_s=cpu+pack_cpu,wall_s=wall+pack_wall,rss_peak=peak)
    info.update(score(xyz,uv,faces,valid))
    np.save(maps/(name+'.full.slim.npy'),uv,allow_pickle=False)
    return [info]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('data','results','maps'):
        p.add_argument(key,type=Path)
    p.add_argument('--min-available-mib',type=int,default=0)
    p.add_argument('--case',nargs=2,help=argparse.SUPPRESS)
    args = p.parse_args()
    manifest = json.loads((HERE/'test-manifest.json').read_text())
    pairs = list(choose(manifest,'primary'))
    if args.case is not None:
        name,method = args.case
        if method not in ('slim','pyramid'):
            p.error('unexpected method')
        case, = [r for r in pairs if r['id']==name]
        print(json.dumps(worker(case,method,args.data,args.maps),allow_nan=False))
        return 0
    sources = [ROOT/f for f in ['papyrus.py','flatten.cpp','measures.py','topology.py',
                                'bench/measure_case.py','bench/test-manifest.json',
                                'bench/run.py','bench/extended.py']]
    tag = hashlib.sha256(b'\0'.join(f.read_bytes() for f in sources)).hexdigest()
    args.results.mkdir(exist_ok=True,parents=True)
    args.maps.mkdir(exist_ok=True,parents=True)
    protocol = args.results/'protocol.txt'
    if protocol.exists() and protocol.read_text().strip()!=tag:
        p.error('sources changed, use a new result directory')
    protocol.write_text(tag+'\n')
    print('additional 50-step run',tag,flush=True)
    errors = 0
    for i,r in enumerate(pairs):
        order = ['pyramid','slim'] if i%2==0 else ['slim','pyramid']
        for method in order:
            stem = f"{r['id']}.full.{method}"
            out = args.results/(stem+'.json')
            if out.exists() and (args.maps/(stem+'.npy')).exists():
                row = json.loads(out.read_text())[-1]
                if row['id']!=r['id'] or row['method']!=method or row['subset']!='full':
                    raise ValueError('invalid previous output')
                continue
            if args.min_available_mib and Path('/proc/meminfo').is_file():
                line, = [s for s in Path('/proc/meminfo').read_text().splitlines()
                         if s.startswith('MemAvailable:')]
                free = int(line.split()[1])//1024
                if free<args.min_available_mib:
                    print('paused before',stem,'at',free,'MiB',flush=True)
                    return 75
            t = time.monotonic()
            cmd = [sys.executable,str(HERE/'extended.py'),str(args.data),str(args.results),
                   str(args.maps),'--case',r['id'],method]
            child = subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                if child.returncode:
                    raise ValueError('exit '+str(child.returncode))
                rows = json.loads(child.stdout)
                if rows[-1]['id']!=r['id'] or rows[-1]['method']!=method:
                    raise ValueError('wrong output')
                tmp = out.with_suffix('.tmp')
                tmp.write_text(json.dumps(rows,indent=1,allow_nan=False)+'\n')
                tmp.replace(out)
                status = 'ok'
            except (KeyError,IndexError,ValueError) as e:
                status = 'failed'
                errors += 1
                with out.with_suffix('.error').open('a') as f:
                    f.write(str(e)+'\n'+child.stderr[-2000:]+'\n'+child.stdout[:200]+'\n')
            print(i+1,len(pairs),stem,status,round(time.monotonic()-t,2),flush=True)
    return int(errors>0)


if __name__=='__main__':
    sys.exit(main())
