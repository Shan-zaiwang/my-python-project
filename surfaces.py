"""Local TIFXYZ and array IO. No network, volume or account access."""
import json
from pathlib import Path
import math
import numpy as np
import tifffile
import papyrus as p


def _image(path,limit):
    with tifffile.TiffFile(path) as src:
        page = src.pages[0]
        if page.samplesperpixel!=1 or len(page.shape)!=2 or math.prod(page.shape)>limit:
            raise ValueError(f"expected one scalar plane within size limit at {path.name}")
        if page.dtype.kind not in 'buif':
            raise ValueError(f"invalid array type at {path.name}")
        if len(src.pages)!=1 and path.name!='mask.tif':
            raise ValueError(f"multiple planes at {path.name}")
        return page.asarray(maxworkers=1)


def load_surface(path,*,input_pitch=None,limit=16_000_000):
    """Read a local TIFXYZ directory or a single (H,W,3) NPY array.

    Storage order is row, column, XYZ. Scale in meta.json is samples
    per voxel, ordered X then Y. An explicit scalar input_pitch overrides it.
    """
    path = Path(path)
    mask = None
    if path.is_dir():
        meta = json.loads((path/'meta.json').read_text(encoding='utf-8'))
        if not isinstance(meta,dict):
            raise ValueError("meta.json must contain an object")
        scale = meta.get("scale",[])
        if input_pitch is None:
            if (not isinstance(scale,list) or len(scale)!=2 or
                not all(type(v) in (float,int) and math.isfinite(v) and v>0 for v in scale)):
                raise ValueError("invalid scale, supply --input-pitch or fix meta.json")
            pitch = (1./scale[0],1./scale[1])
        x = _image(path/'x.tif',limit)
        h,w = x.shape
        xyz = np.empty((h,w,3),np.float32)
        xyz[...,0] = x
        for i,name in enumerate(('y.tif','z.tif'),1):
            a = _image(path/name,limit)
            if a.shape!=(h,w):
                raise ValueError(f"shape mismatch at {name}")
            xyz[...,i] = a
        if (path/'mask.tif').is_file():
            a = _image(path/'mask.tif',16*limit)
            if a.shape[0]%h or a.shape[1]%w or not np.isfinite(a).all():
                raise ValueError("mask dimensions must be integer multiples of the grid")
            mask = (a!=0).reshape(h,a.shape[0]//h,w,a.shape[1]//w).all(axis=(1,3))
    elif path.suffix.lower()=='.npy':
        xyz = np.load(path,mmap_mode='r',allow_pickle=False)
        if (not isinstance(xyz,np.ndarray) or xyz.ndim!=3 or xyz.shape[2]!=3 or
            xyz.dtype.kind not in 'uif' or xyz.size>limit*3):
            raise ValueError("expected a numeric H x W x 3 array within the node limit")
        xyz = np.require(xyz,dtype=np.float32,requirements=['C','A'])
        pitch = (2.,2.)
    else:
        raise ValueError("provide a TIFXYZ directory or a .npy file")
    if min(xyz.shape[:2])<2 or not np.isfinite(xyz).all():
        raise ValueError("expected at least 2x2 samples, finite positions and -1 for missing entries")
    if input_pitch is not None:
        pitch = (float(input_pitch),float(input_pitch))
    if not all(math.isfinite(q) and q>0 for q in pitch):
        raise ValueError("invalid input pitch")
    valid = xyz[...,0]>=0
    if mask is not None:
        valid &= mask
    return xyz,valid,pitch


def write_surface(directory,xyz,pitch,uid):
    """Write only output grid coordinates and new metadata, without stale channels."""
    path = Path(directory)
    if not (isinstance(uid,str) and uid and pitch>0 and math.isfinite(pitch)):
        raise ValueError("invalid uuid or sampling pitch")
    xyz = np.asarray(xyz,np.float32)
    if xyz.ndim!=3 or xyz.shape[-1]!=3 or not np.all(np.isfinite(xyz)):
        raise ValueError("expected finite XYZ array")
    ok = xyz[...,0]>=0
    if not p.quads(ok).any():
        raise ValueError("output has no complete quads")
    path.mkdir(parents=True,exist_ok=False)
    for i,stem in enumerate('xyz'):
        data = np.where(ok,xyz[...,i],np.float32(-1))
        tifffile.imwrite(path/(stem+'.tif'),data,photometric='minisblack',metadata=None,
                         compression=None,software='Papyrus grid flattening')
    meta = dict(uuid=uid,type='seg',format='tifxyz',scale=[1./pitch,1./pitch],
                bbox=[xyz[ok].min(axis=0).tolist(),xyz[ok].max(axis=0).tolist()])
    (path/'meta.json').write_text(json.dumps(meta,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def write_obj(filename,xyz,uv,triangles):
    """Write a compact mesh with square UV normalization and upward texture v."""
    indices = np.unique(triangles.ravel())
    flat = uv.reshape(-1,2)[indices]
    pos = xyz.reshape(-1,3)[indices]
    uv0 = flat.min(axis=0)
    scale = float(np.max(flat.max(axis=0)-uv0))
    if not scale>0:
        raise ValueError("collapsed UV extents")
    tex = (flat-uv0)/scale
    compact = np.zeros(xyz.shape[0]*xyz.shape[1],dtype=np.int64)
    compact[indices] = np.arange(1,len(indices)+1)
    with Path(filename).open('x',encoding='ascii',newline='\n') as out:
        out.write('# Texture coordinates use one common normalization for both axes\n')
        out.write(f'# min_u {uv0[0]:.17g} min_v {uv0[1]:.17g} span {scale:.17g}\n')
        for x,y,z in pos:
            out.write(f'v {x:.9g} {y:.9g} {z:.9g}\n')
        for u,v in tex:
            out.write(f'vt {u:.17g} {1-v:.17g}\n')
        for a,b,c in compact[triangles]:
            out.write(f'f {a}/{a} {b}/{b} {c}/{c}\n')
