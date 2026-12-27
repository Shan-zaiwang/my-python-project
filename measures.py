"""Independent geometry checks. No calls to the optimizer."""
import numpy as np


def singular_values(xyz, uv, triangles, block_size=65536):
    """Return physical triangle area, signed area ratio, low and high singular value."""
    pos = np.asarray(xyz, float).reshape(-1, 3)
    flat = np.asarray(uv, float).reshape(-1, 2)
    result = np.empty((4, len(triangles)), dtype=float)
    for start in range(0, len(triangles), block_size):
        idx = slice(start, start + block_size)
        a,b,c = triangles[idx].T
        u,v = pos[b]-pos[a], pos[c]-pos[a]
        s,t = flat[b]-flat[a], flat[c]-flat[a]
        length = np.linalg.norm(u, axis=1)
        area2 = np.linalg.norm(np.cross(u, v), axis=1)
        if not (area2 > 0).all():
            raise ValueError("zero area source")
        # Write the 3D triangle in its own orthonormal basis by QR decomposition.
        q0 = s / length[:,None]
        proj = (u*v).sum(axis=1)/length
        q1 = (t-q0*proj[:,None])*(length/area2)[:,None]
        signed = q0[:,0]*q1[:,1] - q0[:,1]*q1[:,0]
        # The sum and absolute difference of singular values can be obtained
        # from the conformal and anticonformal parts of the differential.
        alpha = np.hypot(q0[:,0]+q1[:,1], q0[:,1]-q1[:,0])
        beta = np.hypot(q0[:,0]-q1[:,1], q0[:,1]+q1[:,0])
        hi = (alpha+beta)*0.5
        lo = np.divide(np.abs(signed),hi,out=np.zeros_like(hi),where=hi>0)
        result[:,idx] = np.stack((area2/2,signed,lo,hi))
    return result


def measure(xyz,uv,triangles):
    if len(triangles) == 0:
        raise ValueError("empty mesh")
    a,j,lo,hi = singular_values(xyz,uv,triangles)
    if (lo<=0).any() or not np.isfinite(j).all():
        raise ValueError("degenerate output")
    excess = (hi-1/hi)**2 + (lo-1/lo)**2
    stretch = np.maximum(np.abs(hi-1),np.abs(lo-1))
    return dict(faces=len(a), flips=int(np.count_nonzero(j<=0)),
                energy=float(np.average(excess,weights=a)), area=float(a.sum()),
                min_ratio=float(j.min()), max_ratio=float(j.max()),
                mean_stretch=float(np.average(stretch, weights=a)),
                p95_stretch=float(np.quantile(stretch,0.95)),
                within_5pct=float(a[stretch<=0.05].sum()/a.sum()))
