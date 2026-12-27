"""Optional surface and XY measurements from the public Vesuvius open data bucket.

For noncommercial research within the Vesuvius Challenge. Read the license and
citation requirements at https://scrollprize.org/data before fetching scans.
Only selected voxels from four named public scroll scans are sampled. This is
independent of the geometry benchmark. No credentials or cloud account needed.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import itertools
import json
from pathlib import Path
import re
import time
import numpy as np

SHARDS = (1,5,10,14)
BASE = 'https://vesuvius-challenge-open-data.s3.amazonaws.com/'
P = Path(__file__).resolve().parent


def sha(data):
    return hashlib.sha256(data).hexdigest()


def high_resolution(g):
    """Subdivide each triangle into four, preserving the NE-SW diagonal."""
    h,w = g.shape[:2]
    refined = np.empty((2*h-1,2*w-1,g.shape[-1]),np.float64)
    refined[::2,::2] = g
    refined[1::2,::2] = (g[1:]+g[:-1])*.5
    refined[::2,1::2] = (g[:,1:]+g[:,:-1])*.5
    refined[1::2,1::2] = (g[:-1,1:]+g[1:,:-1])*.5
    return refined


def section_frame(grid):
    points = grid.reshape(-1,3)
    cut = int(round(np.median(points[:,2])))
    x,y = np.floor(points[:,:2].min(0)).astype(int)-24
    x1,y1 = np.ceil(points[:,:2].max(0)).astype(int)+25
    gy,gx = np.mgrid[y:y1,x:x1]
    plane = np.stack((gx,gy,np.full_like(gx,cut)),axis=-1)
    return plane


def linear(xyz,shape):
    z,y,x = shape
    if (xyz<0).any() or (xyz>=[x,y,z]).any():
        raise ValueError('query outside source scan')
    return (xyz[...,2]*y+xyz[...,1])*x+xyz[...,0]


def required(grid,plane,shape):
    base = np.floor(grid).astype(np.int64).reshape(-1,3)
    corners = [linear(base+d,shape) for d in itertools.product((0,1),repeat=3)]
    return np.unique(np.concatenate(corners+[linear(plane,shape).ravel()]))


def interpolate(grid,plane,shape,index,values):
    low = np.floor(grid).astype(np.int64)
    frac = grid-low
    surface = np.zeros(grid.shape[:2],float)
    for d in itertools.product((0,1),repeat=3):
        keys = linear(low+d,shape)
        offsets = np.searchsorted(index,keys)
        weight = np.where(np.array(d,dtype=bool),frac,1-frac).prod(axis=2)
        surface += values[offsets]*weight
    xy = values[np.searchsorted(index,linear(plane,shape))]
    return surface.astype('f4'),xy


def chunks(index,shape):
    _,y,x = shape
    vz,rem = divmod(index,x*y)
    vy,vx = divmod(rem,x)
    code = (vz//128)*1024**2+(vy//128)*1024+vx//128
    inner = (vz%128)*128**2+(vy%128)*128+vx%128
    rank = np.argsort(code)
    splits = np.flatnonzero(np.diff(code[rank]))+1
    for r in np.split(rank,splits):
        c = int(code[r[0]])
        name = f'{c//1024**2}/{c//1024%1024}/{c%1024}'
        yield name,r,inner[r]


def get_range(url,lo,hi):
    import requests
    headers = {'Range':f'bytes={lo}-{hi}', 'Accept-Encoding':'identity'}
    for attempt in range(3):
        try:
            with requests.get(url,headers=headers,timeout=(12,50),stream=True) as r:
                if r.status_code in (401,403,404):
                    raise ValueError(f'unavailable public chunk {r.status_code}')
                r.raise_for_status()
                if r.status_code==206:
                    if r.headers.get('Content-Range')!=f'bytes {lo}-{hi}/{128**3}':
                        raise ValueError('unexpected byte range')
                    raw = b''.join(r.iter_content(65536))
                elif r.status_code==200 and r.headers.get('Content-Length')==str(128**3):
                    raw = r.content[lo:hi+1]
                else:
                    raise ValueError('unexpected chunk response')
                if len(raw)!=hi-lo+1:
                    raise IOError('incomplete chunk')
                return raw
        except (IOError,requests.exceptions.RequestException):
            if attempt==2:
                raise
            time.sleep(2.+attempt)


def collect(record,data,output):
    import requests
    name,scan = record['id'],record['scan']
    records = json.loads((P/'readings.json').read_text())
    expected, = [r for r in records if r['id']==name and r['scan']==scan]
    if not re.fullmatch(r'PHerc[\w-]+',name) or not re.fullmatch(
            re.escape(BASE)+r'PHerc\w+/volumes/[\w.-]+\.zarr/0',scan):
        raise ValueError('unexpected scan path')
    outfile = output/(name+'.npz')
    x = np.load(data/(name+'.npy'),allow_pickle=False)
    if (sha(x.astype('<f4').tobytes())!=record['sha256_f32_xyz']
            or not record['3DINK_PRIZE_ALLOWED'] or (x[...,0]<0).any()):
        raise ValueError('incorrect input or mask')
    if outfile.exists() and outfile.with_suffix('.json').exists():
        prior = json.loads(outfile.with_suffix('.json').read_text())
        with np.load(outfile,allow_pickle=False) as data_file:
            if (any(prior[k]!=expected[k] for k in expected if k!='chunk_count') or
                sha(data_file['surface'].astype('<f4').tobytes())!=prior['sha256_surface'] or
                sha(data_file['xy'].tobytes())!=prior['sha256_section'] or
                not np.array_equal(data_file['origin_xyz'],section_frame(high_resolution(x.astype(float)))[0,0])):
                raise ValueError('cached measurement failed verification')
        print('using checked measurement',name,flush=True)
        return
    meta = requests.get(scan+'/.zarray',timeout=(8,25))
    meta.raise_for_status()
    layout = meta.json()
    supported = dict(dtype='|u1',zarr_format=2,compressor=None,filters=None,order='C',
                     chunks=[128,128,128],dimension_separator='/')
    if any(layout.get(k)!=v for k,v in supported.items()) or max(layout['shape'])>128*1024:
        raise ValueError('only the four pinned uncompressed Zarr arrays are supported')
    h = high_resolution(x.astype(float))
    plane = section_frame(h)
    numbers = required(h,plane,layout['shape'])
    values = np.zeros(len(numbers),np.uint8)
    jobs = list(chunks(numbers,layout['shape']))
    cache = output/'voxel-cache'/name
    cache.mkdir(parents=True,exist_ok=True)
    print('fetch',name,len(jobs),'chunks',len(numbers),'samples',flush=True)
    def read(job):
        key,ii,pos = job
        token = sha(pos.astype('<i8').tobytes())[:16]
        f = cache/(key.replace('/','_')+'-'+token+'.bin')
        lo,hi = int(pos.min()),int(pos.max())
        if not f.is_file() or f.stat().st_size!=len(pos):
            raw = get_range(scan+'/'+key,lo,hi)
            selected = np.frombuffer(raw,np.uint8)[pos-lo]
            tmp = f.with_suffix('.tmp')
            tmp.write_bytes(selected.tobytes())
            tmp.replace(f)
        v = f.read_bytes()
        values[ii] = np.frombuffer(v,np.uint8)
        return dict(chunk=key,lo=lo,hi=hi,n=len(pos),selected_sha256=sha(v))
    audit = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for entry in pool.map(read,jobs):
            audit.append(entry)
            print(name,len(audit),len(jobs),entry['chunk'],flush=True)
    surf,xy = interpolate(h,plane,layout['shape'],numbers,values)
    origin = plane[0,0]
    if (len(jobs)!=expected['chunk_count'] or sha(values.tobytes())!=expected['sha256_input_voxels']
        or sha(surf.astype('<f4').tobytes())!=expected['sha256_surface']
        or sha(xy.tobytes())!=expected['sha256_section'] or int(origin[2])!=expected['z']):
        raise ValueError('unexpected scan readings, check data version and local voxel-cache')
    with outfile.with_suffix('.tmp').open('wb') as f:
        np.savez(f,surface=surf,xy=xy,origin_xyz=origin)
    outfile.with_suffix('.tmp').replace(outfile)
    report = dict(scan=scan,id=name,surface_shape=list(surf.shape),xy_shape=list(xy.shape),
                  z=int(origin[2]),sha256_input_voxels=sha(values.tobytes()),
                  sha256_surface=sha(surf.astype('<f4').tobytes()),sha256_section=sha(xy.tobytes()),
                  chunks=audit)
    outfile.with_suffix('.json').write_text(json.dumps(report,indent=1)+'\n')
    print('done',name,report['surface_shape'],report['xy_shape'],flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--shards',nargs='+',choices=SHARDS,type=int,default=SHARDS)
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    manifest = json.loads((P/'test-manifest.json').read_text())
    for shard in args.shards:
        first = min((r for r in manifest if r['shard']==shard),key=lambda r:r['row'])
        collect(first,args.data,args.output)
