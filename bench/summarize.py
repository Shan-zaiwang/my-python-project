"""Build compact, auditable tables and recompute the statistics from the CSVs.

Use --collect with the measurement directory containing res, export and
repeat. Without it, this script needs only the published tables and Python.
"""
from __future__ import annotations
import argparse
import csv
import json
from math import isfinite
from pathlib import Path
from statistics import median
from run import choose,HERE

STAT = ('energy','mean_stretch','p95_stretch','within_5pct')
COST = ('cpu_s','wall_s','rss_peak')
REFS = {'full':(5,10),'center80':(5,10,50)}


def require(test,msg):
    if not test:
        raise ValueError(msg)


def collect(source,dest):
    if list(source.glob('*.error')):
        raise ValueError(f'worker errors in {source}, inspect before reporting')
    files = sorted(source.glob('*.json'))
    rows = []
    for f in files:
        rows.extend(json.loads(f.read_text()))
    if not rows:
        raise ValueError(f'missing measurements in {source}')
    fields = sorted(set().union(*(r.keys() for r in rows)))
    order = ['id','shard','scroll','subset','method','steps','radius']
    header = [k for k in order if k in fields]+[k for k in fields if k not in order]
    with dest.open('w',encoding='utf-8',newline='') as out:
        w = csv.DictWriter(out,fieldnames=header,lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def read(file):
    with file.open(encoding='utf-8',newline='') as f:
        return list(csv.DictReader(f))


def matched(rows,names,methods,kind='solve'):
    result = {m:{} for m in methods}
    for r in rows:
        key = r['method']
        if kind=='export':
            key += '@'+r['radius']
        elif key=='slim':
            key += r['steps']
        require(key in result and r['id'] in names and r['id'] not in result[key],
                'unexpected or duplicate record '+r['id']+' '+key)
        for m in STAT:
            require(isfinite(float(r[m])),'missing or nonfinite measurements')
        result[key][r['id']] = r
    for key,items in result.items():
        require(set(items)==names,'missing items in '+key)
    return result


def value(a,k):
    return float(a[k])


def stats(series,keys):
    scores = {k:median(value(r,k) for r in series.values()) for k in keys}
    scores.update(n=len(series),flips=sum(int(r['flips']) for r in series.values()))
    if 'topology' in next(iter(series.values())):
        scores['boundary_failures'] = sum(r['topology']!='ok' for r in series.values())
    return scores


def compare(candidate,reference,keys):
    require(set(candidate)==set(reference),'incomplete comparison')
    result = {}
    for k in keys:
        delta = [value(candidate[t],k)-value(reference[t],k) for t in candidate]
        ratios = [value(candidate[t],k)/value(reference[t],k) for t in candidate
                  if value(reference[t],k)>0.]
        row = dict(lower=sum(d<0 for d in delta),equal=sum(d==0 for d in delta),
                   higher=sum(d>0 for d in delta),median_delta=median(delta),
                   max_delta=max(delta),min_delta=min(delta))
        if len(ratios)==len(delta):
            row.update(median_ratio=median(ratios),min_ratio=min(ratios),max_ratio=max(ratios))
        result[k] = row
    return result


def paired(rows,names,steps):
    methods = ['grid','pyramid']+['slim'+str(n) for n in steps]
    groups = matched(rows,names,methods)
    a = groups['pyramid']
    for key,series in groups.items():
        for i,item in series.items():
            require(item['xyz_sha256']==a[i]['xyz_sha256'] and item['faces']==a[i]['faces'],
                    'different geometry within comparison')
    result = {key:stats(series,STAT+(() if key=='grid' else COST))
              for key,series in groups.items()}
    result['pyramid_over_grid'] = compare(a,groups['grid'],STAT)
    for n in steps:
        b = groups['slim'+str(n)]
        ratios = [value(b[i],'cpu_s')/value(a[i],'cpu_s') for i in a]
        contrast = compare(a,b,STAT+COST)
        contrast['cpu_reference_over_pyramid'] = dict(median=median(ratios),
                                                        minimum=min(ratios),maximum=max(ratios))
        contrast['core_cpu_s_median'] = median(value(v,'core_cpu') for v in b.values())
        result['pyramid_over_slim'+str(n)] = contrast
    return result,groups


def replication(a,b):
    return {key:dict(repeated=len(group),
                     same_uv=sum(v['uv_sha256']==b[key][i]['uv_sha256'] for i,v in group.items()),
                     max_energy_diff=max(abs(value(v,'energy')-value(b[key][i],'energy'))
                                         for i,v in group.items()))
            for key,group in a.items() if key in b}


def exported(rows,names,source):
    keys = [method+'@'+r for method in ('pyramid','slim') for r in ('0.0','0.125')]
    sets = matched(rows,names,keys,'export')
    result = {}
    for method in ('pyramid','slim'):
        a,b = (sets[method+'@'+r] for r in ('0.0','0.125'))
        for i in a:
            require(a[i]['face_id_sha256']==b[i]['face_id_sha256'],'changed face IDs')
            require(all(int(group[i]['chart_flips'])==0 for group in (a,b)),'inverted chart')
        fields = STAT+('area_ratio','sampled_nodes')
        result[method] = dict(exact=stats(a,fields),bounded=stats(b,fields+('moved',)),
            max_xyz=max(value(v,'max_xyz_frac') for v in b.values()),
            max_uv=max(value(v,'max_uv_frac') for v in b.values()),
            min_area=min(value(v,'area_ratio') for v in a.values()),
            bounded_over_exact=compare(b,a,fields),
            exact_over_input=compare(a,source,STAT),bounded_over_input=compare(b,source,STAT))
    return result


def report(folder,extended=False):
    cases = json.loads((HERE/'test-manifest.json').read_text())
    names = {m['id'] for m in cases}
    primary = {m['id'] for m in choose(cases,'primary')}
    centers = {m['id'] for m in choose(cases,'centers')}
    data = read(folder/'geometry.csv')
    full = [r for r in data if r['subset']=='full']
    crops = [r for r in data if r['subset']=='center80']
    require(len(full)+len(crops)==len(data),'unexpected subset')
    summary = dict(nodes=sum(m['shape'][0]*m['shape'][1] for m in cases),
                   valid_nodes=sum(m['valid'] for m in cases),scrolls=len({r['scroll'] for r in cases}))
    rows = [r for r in full if r['method']!='slim']
    summary['all'],all_groups = paired(rows,names,())
    for m in cases:
        require(all_groups['grid'][m['id']]['xyz_sha256']==m['sha256_f32_xyz'],'wrong input')
    rows = [r for r in full if r['id'] in primary]
    require(len(full)==2*len(names)+2*len(primary),'unexpected number of full rows')
    summary['primary'],pg = paired(rows,primary,REFS['full'])
    summary['centers'],cg = paired(crops,centers,REFS['center80'])
    repeat = read(folder/'repeat.csv')
    require(all(r['subset']=='center80' for r in repeat),'bad repeat')
    summary['repeat'],rg = paired(repeat,centers,REFS['center80'])
    summary['repeat_check'] = replication(cg,rg)
    summary['exports'] = exported(read(folder/'exports.csv'),primary,pg['grid'])
    if extended:
        extra = read(folder/'full50.csv')
        require(all(r['subset']=='full' for r in extra),'bad full 50 input')
        summary['full50'],extra_groups = paired(extra,primary,[50])
        summary['full50_check'] = replication(pg,extra_groups)
        summary['exports50'] = exported(read(folder/'exports50.csv'),primary,pg['grid'])
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path,nargs='?',default=HERE.parent/'evidence')
    parser.add_argument('--collect',type=Path)
    parser.add_argument('--extended',action='store_true',help='include secondary 50-step full cases')
    args = parser.parse_args()
    if args.collect:
        args.folder.mkdir(exist_ok=True,parents=True)
        files = dict(res='geometry',repeat='repeat',export='exports')
        if args.extended:
            files.update(extended='full50',xexport='exports50')
        for src,dst in files.items():
            collect(args.collect/src,args.folder/(dst+'.csv'))
    obj = report(args.folder,args.extended)
    print(json.dumps(obj,indent=2,allow_nan=False))


if __name__=='__main__':
    main()
