"""A conservative sampling option for users concerned with local tails.

First obtain the ordinary bounded proposals. Replay only a subset that
keeps initially good faces within tolerance and limits the number of
large deviations. Check the stored, rounded coordinates throughout.
"""
from __future__ import annotations
import numpy as np

import papyrus as p
from measures import measure,singular_values
from raster import rasterize
from refine import improve,_star


def _statistics(a,b,pitch):
    """Geometry in oriented right-triangle coordinates of the regular chart."""
    u = (a[:,:,1]-a[:,:,0])/pitch
    v = (a[:,:,2]-a[:,:,0])/pitch
    normals = np.cross(u,v)
    twice_area = np.linalg.norm(normals,axis=2)
    uu = np.sum(u*u,axis=2)
    vv = np.sum(v*v,axis=2)
    uv = np.sum(u*v,axis=2)
    longest = np.sqrt((uu+vv+np.hypot(uu-vv,2*uv))/2.)
    with np.errstate(divide='ignore',invalid='ignore'):
        stretch = np.maximum(np.abs(longest/twice_area-1),np.abs(1/longest-1))
        energy = (uu+vv)*(1.+1./(twice_area**2))-4.
    totals = np.column_stack((
        (energy*twice_area).sum(1), (stretch*twice_area).sum(1),
        ((stretch<=b)*twice_area).sum(1), twice_area.sum(1)))
    return totals,stretch,normals


def _replay(x,proposal,weights,proposed_weights,pitch):
    """Retain good samples and protect the upper tail of the distribution.

    Use local differences in numerators minus the original global mean
    times the area change. Adding these differences keeps the correct sign
    across disjoint stars and successive color phases.
    """
    ok = x[...,0]>=0
    h,w = ok.shape
    f = p.faces(ok)
    uv = p.grid(ok.shape,pitch)
    before = measure(x,uv,f)
    # Preserve the counts at both order statistics defining the original
    # 95th percentile and at fixed multiples of the acceptance band.
    band = .05
    _,_,low,high = singular_values(x,uv,f)
    strain = np.maximum(np.abs(low-1),np.abs(high-1))
    k = (len(strain)-1)*95//100
    cuts = [k,min(k+1,len(strain)-1)]
    quantiles = np.partition(strain,cuts)[cuts]
    thresholds = np.unique([band,2*band,4*band,*quantiles])
    original = x.copy()
    old_weights = weights.copy()
    moved = np.any(proposed_weights!=weights,axis=2)
    inside = np.zeros_like(ok)
    inside[1:-1,1:-1] = p.quads(p.quads(ok))
    if np.any(moved & ~inside):
        raise ValueError('unexpected boundary proposal')
    row,col = np.nonzero(moved)
    indexes = row*w+col
    colors = (row+2*col)%3
    star = _star(w)
    values = x.reshape(-1,3)
    candidate = proposal.reshape(-1,3)
    old = weights.reshape(-1,3)
    new = proposed_weights.reshape(-1,3)
    moments = np.array([before['energy'],before['mean_stretch'],before['within_5pct']])
    balance = 0.
    for i in range(3):
        nodes = indexes[colors==i]
        for start in range(0,len(nodes),4096):
            ids = nodes[start:start+4096]
            triangles = ids[:,None,None]+star[None,:,:]
            a = values[triangles].astype(float)
            b = np.where((star==0)[None,:,:,None],candidate[ids,None,None,:],a)
            ta,sa,na = _statistics(a,band,pitch)
            tb,sb,nb = _statistics(b,band,pitch)
            # Compare to the exact sampler for the orientation certificate.
            orig = original.reshape(-1,3)[triangles].astype(float)
            no = np.cross(orig[:,:,1]-orig[:,:,0],orig[:,:,2]-orig[:,:,0])
            differences = tb-ta
            effects = differences[:,:3]-differences[:,3:]*moments
            preserve = (np.all((sa>band)|(sb<=band),axis=1)
                        & (sb.max(1)<=sa.max(1)+1.e-12)
                        & np.all(np.sum(nb*no,axis=2)>0.,axis=1)
                        & np.all(np.sum(nb*na,axis=2)>0.,axis=1)
                        & (effects[:,0]<-1.e-9) & (effects[:,1]<=0.)
                        & (tb[:,3]>=.995*ta[:,3]))
            for limit in thresholds:
                # At an order statistic measure the count above, including
                # an allowance for equivalent SVD formulae at equality.
                preserve &= ((sb>limit+1.e-12).sum(1)<=(sa>limit+1.e-12).sum(1))
            # An area increase on a bad triangle can reduce the weighted
            # good fraction even if no face crosses the threshold. Admit
            # such moves only within gains already realized elsewhere.
            gain = effects[:,2]
            balance += float(gain[preserve & (gain>=0)].sum())
            spend = np.flatnonzero(preserve & (gain<0))
            price = gain[spend]/effects[spend,0]
            order = spend[np.argsort(price,kind='stable')]
            affordable = -np.cumsum(gain[order])<=balance
            preserve[order[~affordable]] = False
            balance += float(gain[order[affordable]].sum())
            select = ids[preserve]
            values[select] = candidate[select]
            old[select] = new[select]
    after = measure(x,uv,f)
    _,_,low,high = singular_values(x,uv,f)
    updated = np.maximum(np.abs(low-1),np.abs(high-1))
    if (np.any((strain<=band)&(updated>band)) or
        any((updated>t+1.e-10).sum()>(strain>t).sum() for t in thresholds) or
        updated.max()>strain.max()+1.e-10 or
        any(after[k]>before[k]+1.e-11 for k in ('energy','mean_stretch','p95_stretch')) or
        after['within_5pct']<before['within_5pct']-1.e-11):
        # Roundoff at an exact threshold must never silently invalidate the guarantee.
        x[...] = original
        weights[...] = old_weights
        return 0,thresholds.tolist(),True
    return int(np.any(weights!=old_weights,axis=2).sum()),thresholds.tolist(),False


def conservative_sample(xyz,uv,valid=None,*,pitch=2.,radius=.125,max_pixels=16_000_000):
    """Return an adjusted surface, report, face ids and barycentric weights.

    No new points outside the original source triangles. A corrected chart
    is for geometry export. For registered texture data use exact sampling.
    """
    source = np.asarray(xyz,dtype=np.float32)
    mask = source[...,0]>=0 if valid is None else np.asarray(valid,bool)
    x,report,face_id,weights = rasterize(source,uv,mask,pitch=pitch,
                                         max_pixels=max_pixels,return_mapping=True)
    f = p.faces(mask)
    proposal,proposed_weights = x.copy(),weights.copy()
    positions = (np.asarray(uv,float).reshape(-1,2)-report['origin_uv'])/pitch
    suggested = improve(proposal,source.reshape(-1,3),f,positions,face_id,proposed_weights,
                         pitch,radius)
    initial = x.copy()
    previous = weights.copy()
    count,thresholds,reverted = _replay(x,proposal,weights,proposed_weights,pitch)
    hit = np.any(weights!=previous,axis=2)
    if int(hit.sum())!=count:
        raise ValueError('inconsistent movement count')
    delta_3d = np.linalg.norm(x[hit].astype(float)-initial[hit],axis=1)/pitch
    delta_uv = np.einsum('ij,ijk->ik',weights[hit]-previous[hit],
                         positions[f[face_id[hit]]])
    max_xyz = float(delta_3d.max(initial=0.))
    max_uv = float(np.linalg.norm(delta_uv,axis=1).max(initial=0.))
    if max(max_xyz,max_uv)>radius+1.e-12:
        raise ValueError('correction exceeded its movement bound')
    report['correction'] = dict(mode='conservative',radius_fraction=radius,
                                  proposed_nodes=suggested['adjusted_nodes'],
                                  adjusted_nodes=count,max_xyz_shift_fraction=max_xyz,
                                  max_uv_shift_fraction=max_uv,stretch_limits=thresholds,
                                  reverted=reverted)
    return x,report,face_id,weights
