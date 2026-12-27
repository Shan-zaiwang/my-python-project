"""Audit the three export modes on the remaining proposed full charts."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np
from run import HERE, choose
from exports import digest, norm_max, recover, require
import papyrus as p
from conservative import conservative_sample
from measures import measure, singular_values
from raster import rasterize
from surfaces import load_surface, write_surface

PITCH = 2.
RADIUS = .125


def roundtrip(out, ids, w):
    with TemporaryDirectory(prefix='guard-') as tmp:
        target = Path(tmp)/'surface'
        write_surface(target,out,PITCH,'guarded-audit')
        xyz,ok,steps = load_surface(target)
        sidecar = Path(tmp)/'provenance.npz'
        np.savez(sidecar,face=ids,weights=w)
        with np.load(sidecar,allow_pickle=False) as saved:
            require(np.array_equal(ids,saved['face']) and np.array_equal(w,saved['weights']),
                    'provenance round trip')
    require(steps==(PITCH,PITCH) and np.array_equal(xyz,out),'coordinate round trip')
    require(np.array_equal(ids>=0,ok) and np.all(xyz[~ok]==-1) and
            np.all(ids[~ok]==-1) and np.all(w[~ok]==0),'missing sentinel')
    require(np.all(w>=0) and np.all(np.abs(w[ok].sum(1)-1)<1.e-12),'invalid weights')
    return xyz,ok


def normals(x,tri):
    a,b,c = x.astype(float).reshape(-1,3)[tri.T]
    return np.cross(b-a,c-a)


def inspect_modes(source,uv,source_area):
    f = p.faces(source[...,0]>=0)
    for mode in ('exact','bounded','guarded'):
        radius = 0. if mode=='exact' else RADIUS
        if mode=='guarded':
            out,report,ids,w = conservative_sample(source,uv,pitch=PITCH,radius=radius)
        else:
            out,report,ids,w = rasterize(source,uv,pitch=PITCH,correction=radius,
                                         return_mapping=True)
        x,ok = roundtrip(out,ids,w)
        vertices = f[ids[ok]]
        expected = recover(source,vertices,w[ok]).astype('<f4')
        require(np.array_equal(x[ok],expected),'reconstruction failure')
        chart = np.zeros((*ok.shape,2))
        chart[ok] = recover(uv,vertices,w[ok])
        if mode=='exact':
            regular = p.grid(ok.shape,PITCH)
            expected_chart = regular+report['origin_uv']
            require(norm_max(chart[ok]-expected_chart[ok])<1.e-6,'interpolation error')
            mask = np.zeros_like(ok)
            mask[1:-1,1:-1] = p.quads(p.quads(ok))
            x0,ids0,w0,chart0 = x,ids,w,chart
            tri = p.faces(ok)
            n0 = normals(x0,tri)
        require(np.array_equal(ids,ids0),'source face or mask changed')
        require(np.array_equal(w[~mask],w0[~mask]),'boundary changed')
        du = norm_max(chart-chart0)/PITCH
        dx = norm_max(x.astype(float)-x0)/PITCH
        require(max(dx,du)<=radius+1.e-12,'movement bound exceeded')
        changed = np.any(w!=w0,axis=2)
        moved = int(changed.sum())
        correction = report.get('correction',{})
        require(moved==correction.get('adjusted_nodes',0),'incorrect movement count')
        if mode=='bounded':
            proposals = w
            proposed = moved
        if mode=='guarded':
            require(proposed==correction['proposed_nodes'],'proposal count mismatch')
            require(np.array_equal(w[changed],proposals[changed]),'unknown proposal')
        a,b,c = chart.reshape(-1,2)[tri.T]
        v,t = b-a,c-a
        ratio = (v[:,0]*t[:,1]-v[:,1]*t[:,0])/PITCH**2
        require(np.all(ratio>0),'inverted face in input chart')
        normal_dot = np.sum(normals(x,tri)*n0,axis=1)
        scores = measure(x,regular,tri)
        _,_,lo,hi = singular_values(x,regular,tri)
        stretch = np.maximum(np.abs(lo-1),np.abs(hi-1))
        if mode=='exact':
            good = stretch<=.05
        yield dict(method=mode,pitch=PITCH,radius=radius,moved=moved,
                   reverted=int(correction.get('reverted',False)),
                   lost_good_faces=int(np.count_nonzero(good & (stretch>.05))),
                   normal_nonpositive=int(np.count_nonzero(normal_dot<=0)),
                   sampled_nodes=int(ok.sum()),area_ratio=scores['area']/source_area,
                   chart_min_ratio=float(ratio.min()),max_xyz_frac=dx,max_uv_frac=du,
                   face_id_sha256=digest(ids,'<i4'),xyz_sha256=digest(x,'<f4'),
                   barycentric_sha256=digest(w,'<f8'),**scores)


def one(r,data,maps,results):
    key = r['id']+'.full.pyramid'
    x = np.load(data/(r['id']+'.npy'),allow_pickle=False)
    uv = np.load(maps/(key+'.npy'),allow_pickle=False)
    row = json.loads((results/(key+'.json')).read_text())[-1]
    require(row['id']==r['id'] and row['method']=='pyramid' and row['subset']=='full',
            'wrong chart')
    require(digest(x,'<f4')==row['xyz_sha256']==r['sha256_f32_xyz'],'wrong surface')
    require(digest(uv,'<f8')==row['uv_sha256'],'wrong UV digest')
    return [dict(id=r['id'],scroll=r['scroll'],shard=r['shard'],
                 uv_sha256=row['uv_sha256'],**scores)
            for scores in inspect_modes(x,uv,row['area'])]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ('data','maps','results','destination'):
        ap.add_argument(name,type=Path)
    ap.add_argument('--resume',action='store_true',
                    help='reuse completed triplets from an interrupted, unchanged run')
    args = ap.parse_args()
    folder = args.destination
    folder.mkdir(exist_ok=True,parents=True)
    failures = 0
    records = list(choose(json.loads((HERE/'test-manifest.json').read_text()),'other'))
    for i,r in enumerate(records,1):
        path = folder/(r['id']+'.json')
        if args.resume and path.is_file():
            rows = json.loads(path.read_text())
            require([z['method'] for z in rows]==['exact','bounded','guarded'] and
                    all(z['id']==r['id'] for z in rows),'invalid cached entry')
            continue
        try:
            rows = one(r,args.data,args.maps,args.results)
            tmp = path.with_suffix('.tmp')
            tmp.write_text(json.dumps(rows,indent=1,allow_nan=False)+'\n')
            tmp.replace(path)
            print(i,len(records),r['id'],*(round(z['energy'],7) for z in rows),flush=True)
        except (OSError,ValueError,IndexError,KeyError) as exc:
            failures += 1
            path.with_suffix('.error').write_text(str(exc)+'\n')
            print(i,len(records),r['id'],'failed',exc,flush=True)
    return int(failures>0)


if __name__=='__main__':
    sys.exit(main())
