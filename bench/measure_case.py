"""One measured run. Import and quality evaluation are outside the solve timer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import sys
import time
from datetime import datetime, timezone
for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS','OPENBLAS_NUM_THREADS','BLIS_NUM_THREADS'):
    os.environ[key] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import papyrus as p
from measures import measure
from topology import validate_uv

def rss():
    """Peak resident set size for this process, in MiB."""
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/(1024.**(2 if sys.platform=='darwin' else 1))

def digest(x):
    return hashlib.sha256(x.tobytes(order='C')).hexdigest()

def score(x,uv,f,valid):
    result = measure(x,uv,f)
    try:
        result.update(validate_uv(uv, valid))
        result['topology'] = 'ok'
    except ValueError as e:
        result['topology'] = str(e)
    result.update(uv_sha256=digest(uv.astype('<f8',copy=False)))
    return result

def run(method,case,subset,data_dir,save_uv):
    if method=='slim':
        import igl
    else:
        p._library()
    name = case['id']
    xyz = np.load(data_dir/(name+'.npy'),allow_pickle=False)
    if list(xyz.shape)!=case['shape'] or xyz.dtype!=np.float32 or digest(xyz.astype('<f4',copy=False))!=case['sha256_f32_xyz']:
        raise ValueError("input data differs from the manifest")
    if subset=='center80':
        y,x = ((i-80)//2 for i in xyz.shape[:2])
        if min(y,x)<0:
            raise ValueError("crop larger than sample")
        xyz = xyz[y:y+80,x:x+80].copy()
    valid = xyz[...,0] >= 0
    shape = xyz.shape[:2]
    row = dict(id=name, scroll=case['scroll'], shard=case['shard'], row=case['row'],
               subset=subset, method=method, rows=shape[0], cols=shape[1],
               xyz_sha256=digest(xyz), utc=datetime.now(timezone.utc).isoformat(timespec='seconds'),
               rss_before=rss())
    results = []
    def record(uv,steps,cpu,wall,peak,extra):
        scores = score(xyz,uv,triangles,valid)
        results.append(dict(row,steps=steps,cpu_s=cpu,wall_s=wall,rss_peak=peak,**extra,**scores))

    if method=='slim':
        # Timed from the same H x W x 3 and mask. A dense patch needs no
        # reindexing. Construct a compact mesh in the masked case.
        t0,t1 = time.process_time(),time.perf_counter()
        f = p.faces(valid)
        grid = p.grid(shape,2.)
        if valid.all():
            idx = slice(None)
            F = np.asfortranarray(f,np.int32)
        else:
            idx,inv = np.unique(f.ravel(),return_inverse=True)
            F = np.asfortranarray(inv.reshape(f.shape),np.int32)
        V = np.asfortranarray(xyz.reshape(-1,3)[idx],np.float64)
        U = np.asfortranarray(grid.reshape(-1,2)[idx],np.float64)
        anchors = np.empty(0,np.int32)
        fixed = np.empty((0,2),np.float64)
        pack_cpu,pack_wall = time.process_time()-t0,time.perf_counter()-t1
        triangles = f
        t0,t1 = time.process_time(), time.perf_counter()
        data = igl.slim_precompute(V,F,U,igl.SYMMETRIC_DIRICHLET,anchors,fixed,0.)
        prep_cpu,prep_wall = time.process_time()-t0,time.perf_counter()-t1
        checkpoints = (5,10) if subset=='full' else (5,10,50)
        staged = []
        for step in range(1,max(checkpoints)+1):
            result = igl.slim_solve(data,1)
            if step in checkpoints:
                cpu,wall,peak = time.process_time()-t0,time.perf_counter()-t1,rss()
                # A copy is needed only to save the checkpoint.
                cut_cpu,cut_wall = time.process_time(),time.perf_counter()
                staged.append((step,cpu,wall,peak,result.copy()))
                t0 += time.process_time()-cut_cpu
                t1 += time.perf_counter()-cut_wall
        del data
        for step,cpu,wall,peak,result in staged:
            uv = grid.copy()
            uv.reshape(-1,2)[idx] = result
            record(uv,step,pack_cpu+cpu,pack_wall+wall,peak,
                   dict(pack_cpu=pack_cpu,pack_wall=pack_wall,precompute_cpu=prep_cpu,
                        precompute_wall=prep_wall,core_cpu=cpu,core_wall=wall))
    elif method=='pyramid':
        t0,t1 = time.process_time(), time.perf_counter()
        uv,h = p.fit(xyz, valid=valid,pitch=2.,steps=72,tol=1.e-7)
        cpu,wall,peak = time.process_time()-t0,time.perf_counter()-t1,rss()
        triangles = p.faces(valid)
        if not (np.isfinite(h).all() and np.all(np.diff(h[:,0])<=1.e-11) and np.all(h[:,1]>0)):
            raise ValueError("invalid energy or signed Jacobian history")
        record(uv,len(h)-1,cpu,wall,peak,dict(max_steps=72,tolerance=1.e-7))
        if abs(results[-1]['energy']-h[-1,0])>1.e-9:
            raise ValueError("independent energy calculation disagrees with solver")
        g = p.grid(shape,2.)
        orig = score(xyz,g,triangles,valid)
        results.insert(0,dict(row,method='grid',steps=0,**orig))
    else:
        raise ValueError(method)
    if save_uv:
        save_uv.mkdir(exist_ok=True,parents=True)
        np.save(save_uv/f'{name}.{subset}.{method}.npy',uv,allow_pickle=False)
    return results

if __name__=='__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('method',choices=['slim','pyramid'])
    ap.add_argument('subset',choices=['full','center80'])
    ap.add_argument('data',type=Path)
    ap.add_argument('name')
    ap.add_argument('--save-uv',type=Path)
    ap.add_argument('--manifest',type=Path,default=Path(__file__).with_name('test-manifest.json'))
    a=ap.parse_args()
    case, = [m for m in json.loads(a.manifest.read_text()) if m['id']==a.name]
    print(json.dumps(run(a.method,case,a.subset,a.data,a.save_uv),allow_nan=False))
