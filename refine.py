"""Optional bounded sampling correction on the original piecewise-linear sheet.

The grid used to *address* the output stays regular. The actual positions
sampled from the source may shift within their original source face. This
is for a new geometric TIFXYZ, not for resampling registered textures.
"""
from __future__ import annotations
import numpy as np
from papyrus import quads


def _dot(x,y):
    return np.einsum('...k,...k->...',x,y)


def _score(a,b,c):
    # In pitch-normalized 3D coordinates, a,c are squared edge lengths,
    # b their inner product. The scalar factor 1/2 cancels in comparisons.
    disc = a*c-b*b
    area = np.sqrt(np.maximum(disc,1.e-30))
    e = np.where(disc>1.e-22,(a+c)*(1.+1./(area*area))-4.,np.inf)
    return (e*area).sum(axis=1), e.sum(axis=1), e.max(axis=1), area.sum(axis=1)


def _star(w):
    # Faces are written with the right angle of the domain triangle first.
    # NE-SW split. Consecutive vertices around the central site need not be
    # consecutive in memory.
    return np.array([[0,1,w],[0,-1,-w],[-1,0,w-1],
                     [w,w-1,0],[-w,1-w,0],[1,0,1-w]])


def _options(base,src,flat,local_w,step):
    """Candidate positions and weights within both UV and 3D distance budgets."""
    du = flat - np.einsum('ij,ijk->ik',local_w,flat)[:,None,:]
    dx = (src - base[:,None,:])/step
    # Each ray ends at a triangle corner, midpoint or centroid. A convex
    # combination stays in the source face without a closest-point lookup.
    for goal in [(1.,0.,0.),(0.,1.,0.),(0.,0.,1.),
                 (.5,.5,0.),(.5,0.,.5),(0.,.5,.5),(1./3,)*3]:
        z = np.asarray(goal)
        x = np.einsum('ijk,j->ik',dx,z)
        d = np.einsum('ijk,j->ik',du,z)
        magnitude = np.maximum(np.linalg.norm(x,axis=1),np.linalg.norm(d,axis=1))
        # Scale the rays by the requested radius, passed back to the caller.
        yield z,x,np.maximum(magnitude,1.e-28)


def improve(output,source,f,positions,face_map,bary,pitch,radius):
    """Move each chosen vertex once. Boundary vertices are fixed."""
    if not np.isfinite(radius) or not 0<radius<=.2:
        raise ValueError("sample correction radius must be in (0,0.2]")
    h,w = output.shape[:2]
    # A node in the open interior has all four cell neighbors. The phase
    # coloring ensures no two concurrent updates touch the same triangle.
    full = quads(output[...,0]>=0)
    fy,fx = np.nonzero(quads(full))
    center = (fy+1)*w+fx+1
    color = (fy+2*fx)%3
    neighbors = _star(w)
    au = ((neighbors[:,1]==0).astype(int)-(neighbors[:,0]==0)).astype(float)
    av = ((neighbors[:,2]==0).astype(int)-(neighbors[:,0]==0)).astype(float)
    flat_out = output.reshape(-1,3)
    ids = face_map.ravel()
    weights = bary.reshape(-1,3)
    changes = 0
    uv_max = xyz_max = 0.
    for phase in range(3):
        nodes = center[color==phase]
        for lo in range(0,len(nodes),4096):
            selected = nodes[lo:lo+4096]
            triples = selected[:,None,None]+neighbors[None,:,:]
            vertices = flat_out[triples].astype(float)
            u = (vertices[:,:,1]-vertices[:,:,0])/pitch
            v = (vertices[:,:,2]-vertices[:,:,0])/pitch
            a,b,c = _dot(u,u),_dot(u,v),_dot(v,v)
            I,E,M,A = _score(a,b,c)
            # Stay away from the well-sampled portion of the map.
            hit = M>.5
            if not hit.any():
                continue
            selected = selected[hit]
            u,v,a,b,c = u[hit],v[hit],a[hit],b[hit],c[hit]
            I,E,M,A = I[hit],E[hit],M[hit],A[hit]
            src = source[f[ids[selected]]].astype(float)
            flat = positions[f[ids[selected]]]
            b0 = weights[selected]
            base = np.einsum('ij,ijk->ik',b0,src)
            best = I.copy()
            winner = b0.copy()
            for z,x,magnitude in _options(base,src,flat,b0,pitch):
                du = np.einsum('ijk,ik->ij',u,x)
                dv = np.einsum('ijk,ik->ij',v,x)
                ds = _dot(x,x)[:,None]
                for fraction in (1.,.5):
                    t = np.minimum(1.,fraction*.99*radius/magnitude)[:,None]
                    tu,tv = t*au,t*av
                    aa = a+tu*(2*du+tu*ds)
                    bb = b+tu*dv+tv*du+tu*tv*ds
                    cc = c+tv*(2*dv+tv*ds)
                    i,e,m,area = _score(aa,bb,cc)
                    # Slight tether to the nominal location. Do not improve
                    # the integral by shrinking a badly sampled neighborhood.
                    obj = i+(.5*(t[:,0]*magnitude)**2)
                    better = (obj<best-1.e-6)&(e<=E)&(m<=M)&(area>=A*.995)&np.isfinite(obj)
                    if better.any():
                        best[better] = obj[better]
                        winner[better] = b0[better]+t[better]*(z-b0[better])
            changed = np.any(winner!=b0,axis=1)
            if not changed.any():
                continue
            # Evaluate the selected move again *after* float32 rounding.
            # Keep the movement budget in both the chart and the stored XYZ.
            xnew = np.einsum('ij,ijk->ik',winner,src).astype(np.float32)
            delta = (xnew.astype(float)-flat_out[selected])/pitch
            d = np.einsum('ij,ijk->ik',winner-b0,flat)
            duv = np.linalg.norm(d,axis=1)
            dxyz = np.linalg.norm(delta,axis=1)
            u2 = u+delta[:,None,:]*au[None,:,None]
            v2 = v+delta[:,None,:]*av[None,:,None]
            ii,ee,mm,aa = _score(_dot(u2,u2),_dot(u2,v2),_dot(v2,v2))
            keep = (changed & (duv<=radius) & (dxyz<=radius) &
                    (ii<I) & (ee<=E) & (mm<=M) & (aa>=.995*A))
            if not keep.any():
                continue
            chosen = selected[keep]
            weights[chosen] = winner[keep]
            flat_out[chosen] = xnew[keep]
            uv_max = max(uv_max,float(duv[keep].max()))
            xyz_max = max(xyz_max,float(dxyz[keep].max()))
            changes += len(chosen)
    return dict(radius_fraction=float(radius),adjusted_nodes=changes,
                max_uv_shift_fraction=uv_max,max_xyz_shift_fraction=xyz_max)
