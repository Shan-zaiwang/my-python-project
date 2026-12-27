"""Generate quantitative SVG figures from the paired maps and optional CT readings.

The first eligible records of shards 1/5/10/14 were fixed before opening any
of the volumes. Omit --ct to build geometry-only panels without the scans.
"""
from __future__ import annotations
import argparse
import base64
import hashlib
from html import escape
import json
from pathlib import Path
import struct
import sys
import zlib

import numpy as np
from run import choose,ROOT,HERE
sys.path.insert(0,str(ROOT))
import papyrus as p
from measures import singular_values
from sections import trace_report,section
from profiles import SHARDS


def data_url(values):
    """Store a dense matrix as a lossless PNG data layer for SVG rendering."""
    def chunk(name,payload):
        return (struct.pack('>I',len(payload))+name+payload+
                struct.pack('>I',zlib.crc32(name+payload)))
    a = np.ascontiguousarray(values,dtype=np.uint8)
    h,w = a.shape[:2]
    color = 0 if a.ndim==2 else 2
    header = struct.pack('>IIBBBBB',w,h,8,color,0,0,0)
    rows = b''.join(b'\0'+r.tobytes() for r in a)
    data = (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',header)+
            chunk(b'IDAT',zlib.compress(rows,9))+chunk(b'IEND',b''))
    return 'data:image/png;base64,'+base64.b64encode(data).decode('ascii')


def gray(x,limits):
    lo,hi = limits
    a = 255.*(np.asarray(x,float)-lo)/max(1.,hi-lo)
    return np.where(np.isfinite(a),np.clip(np.rint(a),0,255),17).astype(np.uint8)


PALETTE = [(0.,'#12293e'),(.025,'#105b75'),(.05,'#1b968c'),(.1,'#c0cf80'),
           (.15,'#f9bd51'),(.20,'#ed754a'),(.25,'#bc3750')]


def color_field(field):
    stop = [z for z,c in PALETTE]
    rgb = np.array([list(bytes.fromhex(c[1:])) for z,c in PALETTE])
    return np.rint(np.stack([np.interp(field,stop,channel)
                             for channel in rgb.T],axis=2)).astype(np.uint8)


def label(x,y,s,size=15,color='#102c3a',weight=400,anchor='start'):
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
            f'font-weight="{weight}" text-anchor="{anchor}">{escape(str(s))}</text>')


def box(x,y,w,h,fill,r=0):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"/>'


def svg_intro(title,description,width,height):
    return [f'<svg xmlns="http://www.w3.org/2000/svg" '
            'xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            'font-family="DejaVu Sans, Arial, sans-serif">',
            f'<title>{escape(title)}</title><desc>{escape(description)}</desc>',
            box(0,0,width,height,'#f6f4ed')]


def place(doc,grid,cx,cy,scale,link=None):
    h,w = grid.shape[:2]
    # The center of a displayed voxel is offset by half a raster cell.
    x,y = cx-scale*w/2,cy-scale*h/2
    if link:
        doc.append(f'<use xlink:href="#{link}" transform="translate({x:.5f} {y:.5f}) scale({scale:.6f})"/>')
    else:
        doc.append(f'<image x="{x:.5f}" y="{y:.5f}" width="{w*scale:.5f}" height="{h*scale:.5f}" '
                   f'xlink:href="{data_url(grid)}"/>')
    return x+scale/2,y+scale/2


def bar(doc,x,y,scale,voxel):
    doc.append(box(x,y,scale*1000./voxel,3,'#1c4356'))
    doc.append(label(x+scale*1000./voxel+9,y+5,'1 mm',12,'#244e60',600))


def chart_data(xyz,r,maps,results):
    name = r['id']
    if (hashlib.sha256(xyz.astype('<f4').tobytes()).hexdigest()!=r['sha256_f32_xyz']
            or (xyz[...,0]<0).any()):
        raise ValueError('unexpected input surface')
    columns = {}
    for method in ('pyramid','slim'):
        stem = f'{name}.full.{method}'
        rows = json.loads((results/(stem+'.json')).read_text())
        score = rows[-1]
        uv = np.load(maps/(stem+'.npy'),allow_pickle=False)
        if hashlib.sha256(uv.astype('<f8').tobytes()).hexdigest()!=score['uv_sha256']:
            raise ValueError('UV mismatch')
        columns[method] = (uv,score)
        if method=='pyramid':
            columns['grid'] = (p.grid(xyz.shape[:2],2.),rows[0])
    return [columns[k] for k in ('grid','slim','pyramid')]


def geometry(doc,xyz,columns,y):
    h,w = xyz.shape[:2]
    tri = p.faces(xyz[...,0]>=0)
    doc.append(label(36,y,'LOCAL STRETCH  /  MATCHED SOURCE CELLS',14,'#205c61',700))
    doc.append(label(36,y+24,'Larger of the two face errors per cell. Same source coordinates in every panel.',14))
    doc.append('<defs><linearGradient id="legend">'+''.join(
        f'<stop offset="{400*t}%" stop-color="{c}"/>' for t,c in PALETTE)+'</linearGradient></defs>')
    doc.append(box(811,y-9,341,11,'url(#legend)',3))
    for t,strval in [(0,'0%'),(.05,'5%'),(.1,'10%'),(.15,'15%'),(.2,'20%'),(.25,'25%+')]:
        doc.append(label(round(811+341*t/.25),y+21,strval,12,'#264e5a',500,'middle'))
    for i,(uv,report) in enumerate(columns):
        _,_,lo,hi = singular_values(xyz,uv,tri)
        stretch = np.maximum(np.abs(lo-1.),np.abs(hi-1.))
        heat = stretch.reshape(h-1,w-1,2).max(2)
        x = 36+380*i
        doc.append(box(x,y+39,360,273,'#e3e9e7',5))
        scale = min(354/(w-1),267/(h-1))
        place(doc,color_field(heat),x+180,y+175.5,scale)
        doc.append(label(x,y+339,f"Mean excess {report['energy']:.5f}",15,'#133542',700))
        doc.append(label(x,y+362,f"P95 stretch {100*report['p95_stretch']:.2f}%    ·    "
                                 f"Within 5% {100*report['within_5pct']:.1f}%",14))


def scans(doc,xyz,r,columns,ct,output,y):
    name = r['id']
    record = json.loads((ct/(name+'.json')).read_text())
    with np.load(ct/(name+'.npz'),allow_pickle=False) as d:
        field,xy,origin = d['surface'],d['xy'],d['origin_xyz']
    if (record['id']!=name or record['scan']!=r['scan'] or record['z']!=origin[2] or
        hashlib.sha256(field.astype('<f4').tobytes()).hexdigest()!=record['sha256_surface'] or
        hashlib.sha256(xy.tobytes()).hexdigest()!=record['sha256_section']):
        raise ValueError('CT reading mismatch')
    bounds = np.quantile(field,[.01,.99])
    xy_bounds = np.quantile(xy,[.01,.99])
    surfaces = [field]
    lines = [section(xyz,origin[2])-origin[:2]]
    audit = {'id':name,'shard':r['shard'],'z':int(origin[2]),'scan':r['scan'],
             'surface_limits':bounds.tolist(),'xy_limits':xy_bounds.tolist()}
    for uv,score in columns[1:]:
        surface,segments,stats = trace_report(xyz,uv,origin,field)
        key = score['method']
        audit[key] = dict(stats,steps=score['steps'])
        surfaces.append(surface)
        lines.append(segments)
    doc.append(label(36,y,'CT ON THE SURFACE  /  ONE FIELD, THREE MAPS',14,'#205c61',700))
    doc.append(label(36,y+23,f"Same mid-surface samples, fixed 1st–99th percentile window "
                               f"({bounds[0]:.0f}–{bounds[1]:.0f}). No ink model.",14))
    scale = min(min(352/s.shape[1],327/s.shape[0]) for s in surfaces)
    bar(doc,970,y+8,scale,r['voxel_um'])
    mid = y+379
    z = int(origin[2])
    doc.append(label(36,mid+30,f'XY SECTION  /  Z = {z} VOXELS',14,'#205c61',700))
    doc.append(label(36,mid+54,f'Orange line follows each mesh through the same slice. '
                              f'Right two use exact inverse sampling at pitch 2.',14))
    scale2 = min(352/xy.shape[1],218/xy.shape[0])
    bar(doc,970,mid+41,scale2,r['voxel_um'])
    doc.append(f'<defs><image id="plane" x="0" y="0" width="{xy.shape[1]}" height="{xy.shape[0]}" '
               f'xlink:href="{data_url(gray(xy,xy_bounds))}"/></defs>')
    for i,(surface,segments) in enumerate(zip(surfaces,lines)):
        x = 36+380*i
        doc.append(box(x,y+39,360,335,'#111111',5))
        place(doc,gray(surface,bounds),x+180,y+206.5,scale)
        doc.append(box(x,mid+69,360,226,'#111111',5))
        u,v = place(doc,xy,x+180,mid+182,scale2,link='plane')
        coords = segments*scale2+np.array([u,v])
        path = ''.join(f'M{x0:.2f},{y0:.2f}L{x1:.2f},{y1:.2f}' for (x0,y0),(x1,y1) in coords)
        doc.append(f'<path d="{path}" fill="none" stroke="#ff992c" stroke-width="1.45" '
                   'stroke-linecap="round"/>')
        if i==0:
            msg = f"Original trace    ·    {len(segments)} segments"
        else:
            d = audit[columns[i][1]['method']]['output_to_original']
            msg = f"P95 distance to source trace    {d['p95']:.3f} vx"
        doc.append(label(x,mid+319,msg,14))
    (output/(r['scroll']+'-section.json')).write_text(json.dumps(audit,indent=2,allow_nan=False)+'\n')


def figure(r,data,maps,results,output,ct):
    name = r['id']
    xyz = np.load(data/(name+'.npy'),allow_pickle=False)
    cols = chart_data(xyz,r,maps,results)
    ref = cols[1][1]['steps']
    height = 1364 if ct else 608
    title = r['scroll']+'   /   '+name.split('-',1)[1]
    doc = svg_intro(title,'Source, SLIM and pyramid flattening of the same ATLAS patch.',1192,height)
    doc.append(label(36,44,title,25,'#103342',700))
    doc.append(label(1156,43,f"ATLAS-15k    /    SHARD {r['shard']:02d}    /    ROW {r['row']:02d}",
                     14,'#356367',700,'end'))
    doc.append(label(36,74,f"{xyz.shape[0]} × {xyz.shape[1]} nodes    ·    "
                           f"{r['voxel_um']:.3f} μm per voxel    ·    "
                           f"{r['area_cm2']:.3f} cm² reported area    ·    pitch 2 voxels",15))
    for i,k in enumerate(('Original grid',f'libigl SLIM   /   {ref} steps','Pyramid   /   72-step budget')):
        x = 36+380*i
        doc.append(box(x,94,360,43,'#1b414e' if i<2 else '#126459',6))
        doc.append(label(x+13,122,k,18,'#ffffff',600))
    if ct:
        scans(doc,xyz,r,cols,ct,output,168)
        geometry(doc,xyz,cols,915)
        doc.append(label(36,1311,'G. Angelotti et al. · Vesuvius Challenge – CT Scans of Herculaneum Papyri '
                         '· CC BY-NC 4.0 · Scalar sampling and cross sections added.',13))
        doc.append(label(36,1336,'Section distances use ends and midpoints, in voxels. A single cut cannot '
                         'exclude jumps elsewhere. See DATA.md and the section JSON for both directions.',13))
    else:
        geometry(doc,xyz,cols,175)
        doc.append(label(36,580,'Mesh measurements before resampling. Mean excess is area weighted. '
                        'P95 is by face. Within 5% is the input area meeting both stretch bounds.',13))
    doc.append('</svg>')
    path = output/(r['scroll']+('-ct.svg' if ct else '-geometry.svg'))
    path.write_text('\n'.join(doc)+'\n',encoding='utf-8')
    print(path.name,path.stat().st_size,flush=True)


def main():
    a = argparse.ArgumentParser(description=__doc__)
    for arg in ('data','maps','results','output'):
        a.add_argument(arg,type=Path)
    a.add_argument('--ct',type=Path,help='optional measurements directory from profiles.py')
    a.add_argument('--all-primary',action='store_true',help='all 12 records, for geometry only')
    args = a.parse_args()
    if args.all_primary and args.ct:
        a.error('CT was not collected for all records')
    args.output.mkdir(exist_ok=True,parents=True)
    manifest = json.loads((HERE/'test-manifest.json').read_text())
    for r in choose(manifest,'primary'):
        if args.all_primary or r['shard'] in SHARDS:
            dest = args.output
            if args.all_primary:
                dest = dest/f"shard-{r['shard']:02d}"
                dest.mkdir(exist_ok=True)
            figure(r,args.data,args.maps,args.results,dest,args.ct)


if __name__=='__main__':
    main()
