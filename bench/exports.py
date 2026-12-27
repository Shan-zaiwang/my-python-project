"""Measure the actual re-triangulated outputs separately from mesh quality."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
from run import choose

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import papyrus as p
from measures import measure
from raster import rasterize
from surfaces import load_surface,write_surface


def digest(data,typ):
    return hashlib.sha256(data.astype(typ,copy=False).tobytes()).hexdigest()


def require(ok,reason):
    if not ok:
        raise ValueError(reason)


def norm_max(values):
    return float(np.linalg.norm(values,axis=-1).max(initial=0.))


def recover(field,vertices,weights):
    q = field.reshape(-1,field.shape[-1])
    return np.einsum('ij,ijk->ik',weights,q[vertices])


def paired_export(name,record,method,source,uv,source_area,pitch=2.,radius=.125):
    f = p.faces(source[...,0]>=0)
    base = None
    for bound in (0.,radius):
        t0 = perf_counter()
        out,report,face_id,weights = rasterize(source,uv,pitch=pitch,
                                               correction=bound,return_mapping=True)
        seconds = perf_counter()-t0
        with TemporaryDirectory(prefix='table-') as d:
            path = Path(d)/'surface'
            write_surface(path,out,pitch,name+'-flat')
            q,ok,pitches = load_surface(path)
            provenance = Path(d)/'weights.npz'
            np.savez(provenance,face_id=face_id,barycentric=weights)
            with np.load(provenance,allow_pickle=False) as v:
                ids,w = v['face_id'],v['barycentric']
        require(pitches==(pitch,pitch) and np.array_equal(out,q),'TIFXYZ round trip')
        require(np.array_equal(ok,ids>=0) and np.all(w[~ok]==0.) and
                np.all(ids[~ok]==-1) and np.all(q[~ok]==-1.),'missing value mismatch')
        require(np.all(w>=0.) and np.max(np.abs(w[ok].sum(1)-1.))<1.e-12,'non-convex weights')
        vertices = f[ids[ok]]
        expected = recover(source,vertices,w[ok]).astype('<f4')
        require(np.array_equal(q[ok],expected),'provenance reconstruction')
        mapped = np.zeros((*ok.shape,2))
        mapped[ok] = recover(uv,vertices,w[ok])
        regular = p.grid(ok.shape,pitch)
        nominal = regular+report['origin_uv']
        if base is None:
            require(norm_max(mapped[ok]-nominal[ok])<1.e-6,'inverse interpolation')
            base = q,ids,w,mapped
        q0,ids0,w0,uv0 = base
        require(np.array_equal(ids0,ids),'correction changed mask or source face')
        interior = np.zeros_like(ok)
        interior[1:-1,1:-1] = p.quads(p.quads(ok))
        require(np.array_equal(w0[~interior],w[~interior]),'boundary moved')
        moved = int(np.count_nonzero(np.any(w0!=w,axis=2)))
        require(moved==report.get('correction',{}).get('adjusted_nodes',0),'movement count')
        delta_xyz = norm_max(q.astype(float)-q0)/pitch
        delta_uv = norm_max(mapped-uv0)/pitch
        require(max(delta_xyz,delta_uv)<=bound+1.e-12,'bound exceeded')
        tri = p.faces(ok)
        a,b,c = mapped.reshape(-1,2)[tri].transpose(1,0,2)
        x,y = b-a,c-a
        det = (x[:,0]*y[:,1]-x[:,1]*y[:,0])/pitch**2
        require(np.all(det>0),'flipped triangle in source chart')
        scores = measure(q,regular,tri)
        yield dict(id=name,shard=record['shard'],scroll=record['scroll'],method=method,
                   pitch=pitch,radius=bound,rows=ok.shape[0],cols=ok.shape[1],
                   sampled_nodes=int(ok.sum()),moved=moved,max_xyz_frac=delta_xyz,
                   max_uv_frac=delta_uv,chart_min_ratio=float(det.min()),
                   chart_flips=int(np.count_nonzero(det<=0.)),
                   area_ratio=scores['area']/source_area,raster_wall_s=seconds,
                   xyz_sha256=digest(q,'<f4'),face_id_sha256=digest(ids,'<i4'),
                   barycentric_sha256=digest(w,'<f8'),**scores)


def one(r,method,data,maps,results):
    name = r['id']
    prefix = f'{name}.full.{method}'
    source = np.load(data/(name+'.npy'),allow_pickle=False)
    uv = np.load(maps/(prefix+'.npy'),allow_pickle=False)
    score = json.loads((results/(prefix+'.json')).read_text())[-1]
    require(score['method']==method and score['id']==name,'wrong solver result')
    require(digest(source,'<f4')==r['sha256_f32_xyz'],'input geometry digest')
    require(digest(uv,'<f8')==score['uv_sha256'],'UV digest')
    return list(paired_export(name,r,method,source,uv,score['area']))


def main():
    a = argparse.ArgumentParser(description=__doc__)
    for arg in ['data','maps','results','destination']:
        a.add_argument(arg,type=Path)
    args = a.parse_args()
    args.destination.mkdir(exist_ok=True,parents=True)
    manifest = json.loads((HERE/'test-manifest.json').read_text())
    failures = 0
    for rec in choose(manifest,'primary'):
        for method in ('pyramid','slim'):
            name = rec['id']+'.'+method
            path = args.destination/(name+'.json')
            try:
                rows = one(rec,method,args.data,args.maps,args.results)
                path.with_suffix('.tmp').write_text(json.dumps(rows,indent=1,allow_nan=False)+'\n')
                path.with_suffix('.tmp').replace(path)
                print(name,*(round(x['energy'],6) for x in rows),flush=True)
            except (OSError,ValueError,KeyError) as e:
                failures += 1
                path.with_suffix('.error').write_text(str(e)+'\n')
                print(name,'failed',e,flush=True)
    return int(failures>0)


if __name__=='__main__':
    sys.exit(main())
