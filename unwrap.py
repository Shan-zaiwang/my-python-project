"""Low-distortion flattening of rectilinearly sampled papyrus surfaces."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import numpy as np
import papyrus as p
from topology import validate_uv
from raster import rasterize
from measures import measure
from surfaces import load_surface,write_surface,write_obj


def export_review(original,sampled,correction,guarded):
    """Screen for regressions relative to the initial input grid.

    Input and output typically have different triangles. Compare the summary
    metrics only. Changes in area coverage can affect all four measures.
    """
    mode = 'guarded' if guarded else ('bounded' if correction else 'exact')
    worse = [k for k in ('energy','mean_stretch','p95_stretch')
             if sampled[k]>original[k]+1.e-10]
    if sampled['within_5pct']<original['within_5pct']-1.e-10:
        worse.append('within_5pct')
    warnings = []
    if worse:
        warnings.append('Export metrics worsened relative to the input grid ('+
                        ', '.join(worse)+'). Inspect the surface and compare with map.npz.')
    if mode=='bounded':
        warnings.append('Unguarded corrections can change local surface normals sharply. '
                        'Compare with --guarded or use exact sampling for registered textures.')
    return dict(mode=mode,worse_than_input=worse,warnings=warnings)


def unwrap(source,output,*,steps=72,tol=1.e-7,input_pitch=None,pitch=None,
           obj=False,map_only=False,max_pixels=16_000_000,correction=0.,guarded=False):
    """Write a new result directory. No partial published outputs on errors."""
    source,output = Path(source),Path(output)
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"output already exists: {output}")
    if source.resolve() in output.resolve().parents:
        raise ValueError("output must be outside the input surface")
    if not 4<=max_pixels<=50_000_000:
        raise ValueError("max_pixels must be in [4,50000000]")
    if not np.isfinite(correction) or not 0<=correction<=.2:
        raise ValueError("correction must be in [0,0.2]")
    if map_only and correction:
        raise ValueError("sample correction requires raster output")
    if guarded and not correction:
        raise ValueError("guarded sampling requires a positive correction radius")
    xyz,valid,(sx,sy) = load_surface(source,input_pitch=input_pitch,limit=max_pixels)
    if pitch is None:
        pitch = min(sx,sy)
    if not np.isfinite(pitch) or pitch<=0:
        raise ValueError("output pitch must be positive and finite")
    tri = p.faces(valid)
    if not len(tri):
        raise ValueError("no complete input quads")
    initial = p.grid(valid.shape,1.)
    initial *= (sx,sy)
    t = perf_counter()
    uv,history = p.fit(xyz,valid=valid,initial=initial,steps=steps,tol=tol)
    seconds = perf_counter()-t
    after = measure(xyz,uv,tri)
    if (abs(history[-1,0]-after['energy'])>1.e-8*max(1.,after['energy']) or
        after['flips'] or not np.isfinite(history).all()):
        raise ValueError("inconsistent optimizer output")
    report = dict(input_shape=list(valid.shape),input_pitch_xy=[sx,sy],iterations=len(history)-1,
                  max_iterations=steps,relative_tolerance=tol,solver_wall_seconds=seconds,
                  valid_input_nodes=int(valid.sum()),active_nodes=int(len(np.unique(tri))),
                  before=measure(xyz,initial,tri),after=after)
    if map_only:
        report['boundary'] = validate_uv(uv,valid)
    else:
        t = perf_counter()
        if guarded:
            from conservative import conservative_sample
            out,sampling,ids,weights = conservative_sample(xyz,uv,valid,pitch=pitch,
                                                           max_pixels=max_pixels,radius=correction)
        else:
            out,sampling,ids,weights = rasterize(xyz,uv,valid,pitch=pitch,max_pixels=max_pixels,
                                                 correction=correction,return_mapping=True)
        report['sampling'] = sampling
        report['resample_wall_seconds'] = perf_counter()-t
        output_mask = out[...,0]>=0
        out_grid = p.grid(output_mask.shape,pitch)
        report['resampled'] = measure(out,out_grid,p.faces(output_mask))
        report['resampled_area_fraction'] = report['resampled']['area']/after['area']
        report['export_review'] = export_review(report['before'],report['resampled'],
                                                 correction,guarded)
    output.parent.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(prefix='papyrus-',dir=output.parent) as work:
        dest = Path(work)/'result'
        dest.mkdir()
        np.savez(dest/'map.npz',uv=uv,input_valid=valid,faces=tri,history=history)
        if obj:
            write_obj(dest/'surface.obj',xyz,uv,tri)
        if not map_only:
            np.savez(dest/'samples.npz',face_id=ids,barycentric=weights)
            write_surface(dest/'tifxyz',out,pitch,output.name+'-flat')
        (dest/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
        if output.exists() or output.is_symlink():
            raise FileExistsError(f"output already exists: {output}")
        os.rename(dest,output)
    return report


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("source",type=Path,help="TIFXYZ directory or H x W x 3 NumPy file")
    a.add_argument("output",type=Path,help="new directory, outside the source")
    a.add_argument("--steps",type=int,default=72,help="maximum iterations (default 72)")
    a.add_argument("--tol",type=float,default=1.e-7,help="relative energy drop stopping criterion")
    a.add_argument("--input-pitch",type=float,help="override input pitch, in voxels per node (NPY default 2)")
    a.add_argument("--pitch",type=float,help="output pitch in voxels per node (default smaller source pitch)")
    a.add_argument("--correction",type=float,default=0.,
                   help="optional per-node UV and XYZ shift bound as a fraction of pitch, 0 to 0.2")
    a.add_argument("--guarded",action='store_true',
                   help="filter proposed corrections to preserve accepted faces and upper-tail metrics")
    a.add_argument("--obj",action='store_true',help="also write OBJ with vertex texture coordinates")
    a.add_argument("--map-only",action='store_true',help="skip surface resampling, keep geometry audit")
    a.add_argument("--max-pixels",type=int,default=16_000_000,help="limit on nodes per grid")
    args = a.parse_args()
    try:
        report = unwrap(**vars(args))
    except (OSError,ValueError,RuntimeError,MemoryError) as ex:
        a.exit(1,f'error: {ex}\n')
    print(f"{report['iterations']} iterations, original triangles, mean excess "
          f"{report['before']['energy']:.7g} -> {report['after']['energy']:.7g}")
    if not args.map_only:
        print(f"resampled mean excess {report['resampled']['energy']:.7g}, "
              f"area ratio {report['resampled_area_fraction']:.4f}")
        for warning in report['export_review']['warnings']:
            print('Warning:',warning,file=sys.stderr)
    print(args.output/'report.json')


if __name__=='__main__':
    main()
