"""Sample a piecewise-linear surface back onto a regular, isotropic UV grid."""
from __future__ import annotations
from collections import Counter
from math import ceil, floor
import numpy as np

from papyrus import quads,faces
from topology import boundary_edges,validate_uv


def _box_batches(positions,tri,start=0):
    # Group narrow triangle boxes and bound memory on long, thin faces.
    # Integer boxes are inclusive. Empty boxes produce no candidate pixels.
    for offset in range(0,len(tri),4096):
        sub = tri[offset:offset+4096]
        p = positions[sub]
        lo = np.ceil(p.min(axis=1)-1.e-9).astype(np.int64)
        hi = np.floor(p.max(axis=1)+1.e-9).astype(np.int64)
        dims = np.maximum(hi-lo+1,0)
        counts = dims[:,0]*dims[:,1]
        total = int(counts.sum())
        if total==0:
            continue
        if total>131072 and len(sub)>1:
            mid = len(sub)//2
            yield from _box_batches(positions,sub[:mid],start+offset)
            yield from _box_batches(positions,sub[mid:],start+offset+mid)
            continue
        if len(sub)==1:
            i = np.zeros(min(total,131072),np.int64)
            for k in range(0,total,131072):
                j = np.arange(k,min(k+131072,total),dtype=np.int64)
                yield i[:len(j)]+start+offset,lo[0,0]+j%dims[0,0],lo[0,1]+j//dims[0,0]
        else:
            i = np.repeat(np.arange(len(sub)),counts)
            k = np.arange(total)-(np.cumsum(counts)-counts)[i]
            yield i+start+offset,lo[i,0]+k%dims[i,0],lo[i,1]+k//dims[i,0]


def _inside_box(x0,y0,x1,y1,x,y):
    """Segment passing through the open interior of a unit target cell."""
    low,high = 0.,1.
    for a,b,left in ((x0,x1,x),(y0,y1,y)):
        lo,hi = left+1.e-10,left+1-1.e-10
        if a==b:
            if a<=lo or a>=hi:
                return False
        else:
            u,v = (lo-a)/(b-a),(hi-a)/(b-a)
            low,high = max(low,min(u,v)),min(high,max(u,v))
            if low>=high:
                return False
    return True


def _boundary_cells(a,b,w,h):
    """Enumerate cells crossed by one straight segment. Scan short rows."""
    x0,y0 = a
    x1,y1 = b
    if y0>y1:
        x0,y0,x1,y1 = x1,y1,x0,y0
    for y in range(max(0,floor(y0)),min(h-1,ceil(y1))):
        if y1>y0:
            v0 = x0+(x1-x0)*max(0.,(y-y0)/(y1-y0))
            v1 = x0+(x1-x0)*min(1.,(y+1-y0)/(y1-y0))
        else:
            v0,v1 = x0,x1
        for x in range(max(0,floor(min(v0,v1))),min(w-1,ceil(max(v0,v1)))):
            if _inside_box(x0,y0,x1,y1,x,y):
                yield y,x


def _trim_bridges(positions,source_mask,output):
    # A new quad could span a small hole even if all four point samples
    # hit material. Remove enough vertices that each such quad disappears.
    present = output[...,0]>=0
    h,w = present.shape
    full = quads(present)
    crossed = set()
    for i,j in boundary_edges(source_mask):
        for y,x in _boundary_cells(positions[i].tolist(),positions[j].tolist(),w,h):
            if full[y,x]:
                crossed.add((y,x))
    def corners(y,x):
        return ((y,x),(y,x+1),(y+1,x),(y+1,x+1))
    visits = Counter(c for cell in crossed for c in corners(*cell))
    removed = 0
    for y,x in sorted(crossed):
        if not present[y:y+2,x:x+2].all():
            continue
        # Prefer a node shared by several cuts and adjacent to fewer full cells.
        def score(node):
            v,u = node
            count = int(full[max(0,v-1):v+1,max(0,u-1):u+1].sum())
            return (visits[node],-count)
        node = max(corners(y,x),key=score)
        output[node] = -1.
        present[node] = False
        removed += 1
    return len(crossed),removed


def rasterize(xyz,uv,valid=None,*,pitch=2.,max_pixels=16_000_000,
              correction=0.,return_mapping=False):
    """Return a float32 XYZ array and a sampling report. Missing samples are -1.

    The map uses the same source triangles as fit(). Its grid has pitch
    in voxel units and is centered on the active UV bounding rectangle.
    Reject invalid maps rather than selecting a sheet by triangle order.
    """
    xyz = np.asarray(xyz,dtype=np.float32)
    uv = np.asarray(uv,dtype=np.float64)
    if xyz.ndim!=3 or xyz.shape[2]!=3 or uv.shape!=(*xyz.shape[:2],2):
        raise ValueError("XYZ and UV must be on the same grid")
    mask = xyz[...,0]>=0 if valid is None else np.asarray(valid,dtype=bool)
    if mask.shape!=xyz.shape[:2] or not np.isfinite(xyz[mask]).all() or np.any(xyz[...,0][mask]<0):
        raise ValueError("invalid XYZ mask or points")
    if not np.isfinite(pitch) or pitch<=0 or not 1<=max_pixels<=100_000_000:
        raise ValueError("invalid sampling parameters")
    report = validate_uv(uv,mask)
    f = faces(mask)
    p = uv.reshape(-1,2)
    active = np.zeros(len(p),bool)
    active[f] = True
    lo,hi = p[active].min(0),p[active].max(0)
    with np.errstate(over='ignore',divide='ignore'):
        span = (hi-lo)/pitch
    if not np.isfinite(span).all() or span.max()>max_pixels:
        raise ValueError("output too large, increase the sampling pitch")
    w,h = [floor(v+1.e-9)+1 for v in span]
    if min(h,w)<2:
        raise ValueError("output too small, reduce the sampling pitch")
    if h*w>max_pixels:
        raise ValueError("output exceeds max_pixels")
    origin = lo+0.5*((hi-lo)-pitch*np.array([w-1,h-1]))
    positions = np.zeros_like(p)
    positions[active] = (p[active]-origin)/pitch
    source = xyz.reshape(-1,3)
    out = np.full((h*w,3),-1.,np.float32)
    if not np.isfinite(correction) or not 0<=correction<=.2:
        raise ValueError("correction must be in [0,0.2]")
    track = bool(correction or return_mapping)
    if track:
        face_map = np.full(h*w,-1,np.int32)
        bary = np.zeros((h*w,3),float)
    for idx,x,y in _box_batches(positions,f):
        a,b,c = f[idx].T
        A = positions[a]
        u,v = positions[b]-A,positions[c]-A
        sx,sy = x-A[:,0],y-A[:,1]
        det = u[:,0]*v[:,1]-u[:,1]*v[:,0]
        if np.any(det<=0):
            raise ValueError("loss of precision in transformed UV")
        t = (sx*v[:,1]-sy*v[:,0])/det
        r = (u[:,0]*sy-u[:,1]*sx)/det
        weights = np.column_stack((1.-t-r,t,r))
        ok = (weights.min(axis=1)>=-1.e-9)&(x>=0)&(x<w)&(y>=0)&(y<h)
        if not ok.any():
            continue
        # Shared edges have two identical interpolants. Use first occurrence.
        pixel,which = np.unique(y[ok]*w+x[ok],return_index=True)
        fresh = out[pixel,0]<0
        select = np.flatnonzero(ok)[which[fresh]]
        wt = np.maximum(weights[select],0.)
        wt /= wt.sum(axis=1,keepdims=True)
        out[pixel[fresh]] = np.einsum('ij,ijk->ik',wt,source[f[idx[select]]])
        if track:
            face_map[pixel[fresh]] = idx[select]
            bary[pixel[fresh]] = wt
    out = out.reshape(h,w,3)
    crossed,trimmed = _trim_bridges(positions,mask,out)
    complete = int(quads(out[...,0]>=0).sum())
    if not complete:
        raise ValueError("no complete target cells, reduce the sampling pitch")
    report.update(pitch=float(pitch),origin_uv=origin.tolist(),shape=[h,w],
                  valid_nodes=int((out[...,0]>=0).sum()),complete_cells=complete,
                  boundary_crossed_cells=crossed,trimmed_nodes=trimmed)
    if track:
        miss = out[...,0].ravel()<0
        face_map[miss] = -1
        bary[miss] = 0.
        if correction:
            from refine import improve
            report['correction'] = improve(out,source,f,positions,face_map,bary,pitch,correction)
        if return_mapping:
            return out,report,face_map.reshape(h,w),bary.reshape(h,w,3)
    return out,report
