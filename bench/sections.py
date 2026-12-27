"""Use the same subdivided scalar field in three parameterizations.

CT is sampled once by profiles.py. Here we use only those numerical samples
and the original XYZ positions. The cross section is a separate computation
on the exported surfaces, not an outline drawn from the scalar field.
"""
import numpy as np
from papyrus import faces
from raster import rasterize


def interpolate_midpoints(field,source_shape,triangles,which,weights):
    """Linear interpolation on each of four mid-edge subtriangles.

    For each source face we have three vertex and three mid-edge readings.
    A weight >= 1/2 means a point lies in the corresponding corner triangle.
    Otherwise the three opposite edge midpoints have weights 1-2*w_i.
    """
    h,w = source_shape
    if field.shape!=(2*h-1,2*w-1):
        raise ValueError('wrong scalar field shape')
    points = triangles[which]
    row,col = points//w,points%w
    opposite = field[row.sum(1,keepdims=True)-row,col.sum(1,keepdims=True)-col]
    # Extend the central affine interpolant to all four triangles.
    value = np.sum((1.-2.*weights)*opposite,axis=1)
    # Replace the extrapolated corner values by the measured ones.
    r,c = np.nonzero(weights>.5)
    correction = (field[2*row[r,c],2*col[r,c]]+opposite[r,c]
                  -opposite[r,(c+1)%3]-opposite[r,(c+2)%3])
    value[r] += (2.*weights[r,c]-1.)*correction
    return value


def project(xyz,uv,field):
    valid = xyz[...,0]>=0
    tri = faces(valid)
    out,_,idx,w = rasterize(xyz,uv,valid,pitch=1.,return_mapping=True)
    seen = out[...,0]>=0
    image = np.full(idx.shape,np.nan)
    image[seen] = interpolate_midpoints(np.asarray(field,float),valid.shape,
                                         tri,idx[seen],w[seen])
    return image


def section(xyz,z):
    """Pairs of XY positions at a horizontal cut. Use a half-open test at z."""
    f = faces(xyz[...,0]>=0)
    p = xyz.reshape(-1,3)[f].astype(float)
    zz = p[:,:,2]
    test = (zz.min(1)<=z)&(zz.max(1)>z)
    a = p[test]
    if not len(a):
        raise ValueError('empty intersection')
    b = np.roll(a,-1,axis=1)
    hit = (a[:,:,2]>z)!=(b[:,:,2]>z)
    if not np.all(hit.sum(1)==2):
        raise ValueError('invalid triangle cut')
    u,v = a[hit],b[hit]
    alpha = (z-u[:,2])/(v[:,2]-u[:,2])
    points = u[:,:2]+alpha[:,None]*(v[:,:2]-u[:,:2])
    lines = points.reshape(-1,2,2)
    return lines[np.linalg.norm(lines[:,0]-lines[:,1],axis=1)>1.e-10]


def directed(a,b):
    """Point-to-closest-segment distances for both ends and center of each segment."""
    d = b[:,1]-b[:,0]
    inv = 1./(d*d).sum(1)
    probes = np.vstack([a[:,0],a[:,1],a.mean(1)])
    values = []
    for i in range(0,len(probes),96):
        r = probes[i:i+96,None,:]-b[None,:,0,:]
        t = np.clip((r*d[None,:,:]).sum(2)*inv[None,:],0.,1.)
        v = r-t[:,:,None]*d[None,:,:]
        values.append(np.sqrt((v*v).sum(2).min(1)))
    q = np.concatenate(values)
    return dict(probes=len(q),median=float(np.median(q)),p95=float(np.quantile(q,.95)),
                maximum=float(np.max(q)))


def trace_report(xyz,chart,origin,field):
    out,_ = rasterize(xyz,chart,pitch=2.)
    surface = project(xyz,chart,field)
    a = section(xyz,origin[2])
    b = section(out,origin[2])
    summary = dict(cut_z=int(origin[2]),original_segments=len(a),output_segments=len(b),
                   original_to_output=directed(a,b),output_to_original=directed(b,a))
    return surface,b-origin[:2],summary
