"""Boundary checks before turning a UV map back into sampled surface data.

Strictly positive faces alone do not rule out global overlap. Here a grid
with holes or several components must have a manifold boundary, disjoint
simple image loops, and a total winding number of 0 or 1. For an oriented
triangulation with positive face signs the winding number equals coverage
at any point off the projected edges (internal contributions cancel).
All checks are on the floating point mesh actually supplied by the caller.
"""
from fractions import Fraction
from math import fsum
import numpy as np
from papyrus import quads


def boundary_edges(valid):
    """Directed grid edges, domain on the left in coordinates (column,row)."""
    q = quads(valid)
    w = q.shape[1] + 1
    padded = np.pad(q, 1)
    chunks = []
    for a,b,dy,dx in [(0,1,-1,0), (1,w+1,0,1), (w+1,w,1,0), (w,0,0,-1)]:
        neighbors = padded[1+dy:1+dy+q.shape[0],1+dx:1+dx+q.shape[1]]
        y,x = np.nonzero(q & ~neighbors)
        p = y*w+x
        chunks.append(np.stack((p+a,p+b),axis=1))
    return np.concatenate(chunks,axis=0)


def _orient(a,b,c):
    """Return the sign, resolving near-cancellation with exact float ratios."""
    x = (b[0]-a[0])*(c[1]-a[1])
    y = (b[1]-a[1])*(c[0]-a[0])
    if abs(x-y) > 2.e-14*(abs(x)+abs(y)):
        return 1 if x > y else -1
    if x == y == 0 and (a[0] == b[0] == c[0] or a[1] == b[1] == c[1]):
        return 0
    ax,ay = map(Fraction,a)
    bx,by = map(Fraction,b)
    cx,cy = map(Fraction,c)
    det = (bx-ax)*(cy-ay)-(by-ay)*(cx-ax)
    return (det > 0)-(det < 0)


def _winding(point,loop):
    total = 0
    p = loop[-1]
    for q in loop:
        if p[1] <= point[1] < q[1] and _orient(p,q,point)>0:
            total += 1
        if q[1] <= point[1] < p[1] and _orient(p,q,point)<0:
            total -= 1
        p = q
    return total


def _loops(flat, edges):
    nxt = {}
    segments = []
    for i,j in edges.tolist():
        if i in nxt:
            raise ValueError("pinched source boundary: split corner-touching components")
        nxt[i] = j
        a,b = flat[i],flat[j]
        if a == b:
            raise ValueError("collapsed boundary edge")
        segments.append((min(a[0],b[0]),max(a[0],b[0]),
                         min(a[1],b[1]),max(a[1],b[1]),i,j))
    if set(nxt.values()) != set(nxt):
        raise ValueError("source boundary does not form disjoint cycles")
    # Sweep along the axis whose boundary projections are less congested.
    # A candidate pair must overlap along both axes.
    if sum(e[1]-e[0] for e in segments) > sum(e[3]-e[2] for e in segments):
        segments = [(c,d,a,b,i,j) for a,b,c,d,i,j in segments]
    active = []
    for e in sorted(segments):
        x,_,lo,hi,i,j = e
        active = [f for f in active if f[1] >= x]
        for _,_,l,h,k,m in active:
            if h < lo or l > hi:
                continue
            if i == m or j == k:
                # Adjacent projected segments may meet only at the common
                # endpoint. In particular, reject backtracking over an edge.
                u,v,w = (k,i,j) if i == m else (i,j,m)
                a,b,c = flat[u],flat[v],flat[w]
                if _orient(a,b,c) == 0:
                    d = int(a[0] == b[0])
                    if (a[d] > b[d]) == (c[d] > b[d]):
                        raise ValueError("overlapping adjacent boundary segments")
                continue
            a,b,c,d = flat[i],flat[j],flat[k],flat[m]
            if _orient(a,b,c)*_orient(a,b,d) <= 0 and _orient(c,d,a)*_orient(c,d,b) <= 0:
                raise ValueError(f"crossing or touching boundary edges ({i},{j}) and ({k},{m})")
        active.append(e)
    while nxt:
        point = start = next(iter(nxt))
        loop = []
        while True:
            loop.append(flat[point])
            point = nxt.pop(point)
            if point == start:
                break
        yield loop


def _orientation(loop):
    a,b = loop[0]
    terms = [((p[0]-a)*(q[1]-b), (p[1]-b)*(q[0]-a))
             for p,q in zip(loop,loop[1:])]
    det = fsum(x-y for x,y in terms)
    if abs(det) > 2.e-14*fsum(abs(x)+abs(y) for x,y in terms):
        return 1 if det>0 else -1
    # A lexicographically minimal point on a non-intersecting loop is convex.
    i = min(range(len(loop)),key=loop.__getitem__)
    return _orient(loop[i-1],loop[i],loop[(i+1)%len(loop)])


def validate_uv(uv,valid):
    """Fail on nonpositive/unstable faces, pinches, touches or overlaps."""
    uv = np.asarray(uv,dtype=np.float64)
    valid = np.asarray(valid,dtype=bool)
    if valid.ndim!=2 or min(valid.shape)<2 or uv.shape != (*valid.shape,2):
        raise ValueError("expected H x W x 2 and H x W")
    if not np.all(np.isfinite(uv[valid])):
        raise ValueError("non-finite UV")
    q = quads(valid)
    if not q.any():
        raise ValueError("no complete cells")
    # Chunk the face tests and conservatively reject near-singular maps.
    for y in range(0,len(q),128):
        z = uv[y:y+129]
        use = q[y:y+128]
        a,b,c,d = z[:-1,:-1],z[:-1,1:],z[1:,:-1],z[1:,1:]
        for orig,u,v in [(a,b,c),(d,c,b)]:
            left,right = (u[use]-orig[use]), (v[use]-orig[use])
            area2 = left[:,0]*right[:,1]-left[:,1]*right[:,0]
            length2 = (left*left+right*right).sum(axis=1)
            if not np.all(np.isfinite(area2) & (area2>1.e-13*length2)):
                raise ValueError("flipped, degenerate or ill-conditioned UV triangle")
    edges = boundary_edges(valid)
    vertices = np.unique(edges)
    flat = dict(zip(vertices.tolist(),map(tuple,uv.reshape(-1,2)[vertices].tolist())))
    loops = list(_loops(flat,edges))
    pos = neg = 0
    boxes = []
    for ring in loops:
        xs,ys = zip(*ring)
        boxes.append((min(xs),max(xs),min(ys),max(ys)))
    for i,ring in enumerate(loops):
        orientation = _orientation(ring)
        x,y = ring[0]
        outside = sum(_winding(ring[0],loops[k]) for k,(u,v,w,z) in enumerate(boxes)
                      if k!=i and u<=x<=v and w<=y<=z)
        if not (orientation in (-1,1) and outside in (0,1) and outside+orientation in (0,1)):
            raise ValueError("nested contours produce overlapping coverage")
        if orientation > 0:
            pos += 1
        else:
            neg += 1
    return dict(boundary_edges=len(edges), outer_loops=pos, holes=neg)
