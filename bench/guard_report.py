"""Audit the guarded export table with the standard library only."""
from __future__ import annotations
import argparse
import json
import math
from pathlib import Path
import re
from statistics import median

from summarize import STAT, collect, matched, read, require, stats, value
from run import HERE, choose

TIE = 1.e-10
MODES = ['exact','bounded','guarded']


def contrast(series,reference):
    require(set(series)==set(reference),'unmatched pairs')
    result = {}
    for key in STAT:
        delta = [value(x,key)-value(reference[i],key) for i,x in series.items()]
        result[key] = dict(lower=sum(d < -TIE for d in delta),
                           higher=sum(d > TIE for d in delta),
                           tied=sum(abs(d)<=TIE for d in delta),
                           median_delta=median(delta),min_delta=min(delta),max_delta=max(delta))
    ratios = [value(x,'energy')/value(reference[i],'energy')-1
              for i,x in series.items() if value(reference[i],'energy')>0.]
    result['n_positive_energy'] = len(ratios)
    result['median_relative_energy_change'] = median(ratios) if ratios else None
    return result


def check_triplet(record,chart,series):
    key = record['id']
    exact = series['exact'][key]
    for mode in MODES:
        row = series[mode][key]
        require(row['scroll']==record['scroll'] and int(row['shard'])==record['shard'],
                'wrong record metadata')
        for field in ('face_id_sha256','xyz_sha256','barycentric_sha256','uv_sha256'):
            require(re.fullmatch('[0-9a-f]{64}',row[field]),'invalid digest')
        require(row['uv_sha256']==chart['uv_sha256'],'different chart from solver study')
        for field in ('face_id_sha256','sampled_nodes','faces'):
            require(row[field]==exact[field],'different output topology')
        expected = 0. if mode=='exact' else .125
        require(value(row,'pitch')==2. and value(row,'radius')==expected,'wrong settings')
        require(0. < value(row,'chart_min_ratio') < math.inf and int(row['flips'])==0,
                'invalid orientation')
        for k in ('max_xyz_frac','max_uv_frac'):
            require(0. <= value(row,k) <= expected+1.e-12,'invalid movement')
        require(0 < int(row['faces']) and 0. < value(row,'area_ratio') < math.inf and
                0. <= value(row,'within_5pct') <= 1. and value(row,'energy')>=0.,
                'invalid measurement')
        require(math.isclose(value(row,'area_ratio'),value(row,'area')/value(chart,'area'),
                             rel_tol=1.e-12),'inconsistent area ratio')
        require(0<=int(row['moved'])<=int(row['sampled_nodes']) and
                int(row['reverted']) in (0,1),'invalid counts')
        for k in ('lost_good_faces','normal_nonpositive'):
            require(0<=int(row[k])<=int(row['faces']),'invalid face count')
        if mode!='guarded':
            require(int(row['reverted'])==0,'invalid rollback')
        if mode=='exact' or int(row['reverted']):
            require(int(row['moved'])==0,'unexpected motion')
        if not int(row['moved']):
            require(all(row[k]==exact[k] for k in ('xyz_sha256','barycentric_sha256')),
                    'inconsistent no-op')
    require(int(series['guarded'][key]['moved'])<=int(series['bounded'][key]['moved']),
            'more retained moves than proposals')


def report(folder):
    manifest = json.loads((HERE/'test-manifest.json').read_text())
    selected = {r['id']:r for r in choose(manifest,'other')}
    names = set(selected)
    base = matched([r for r in read(folder/'geometry.csv')
                    if r['id'] in names and r['subset']=='full'],names,['pyramid','grid'])
    series = matched(read(folder/'guarded.csv'),names,MODES)
    for name,record in selected.items():
        chart = base['pyramid'][name]
        require(chart['xyz_sha256']==record['sha256_f32_xyz']==base['grid'][name]['xyz_sha256'],
                'wrong input geometry')
        check_triplet(record,chart,series)
    results = dict(patches=len(names),scrolls=len({r['scroll'] for r in selected.values()}),
                   tie_threshold=TIE)
    for mode,rows in series.items():
        out = results[mode] = stats(rows,STAT+('area_ratio','moved','sampled_nodes'))
        for key in ('lost_good_faces','normal_nonpositive','moved','reverted'):
            counts = [int(r[key]) for r in rows.values()]
            out[key+'_total'] = sum(counts)
            out[key+'_patches'] = sum(k>0 for k in counts)
        for k in ('max_xyz_frac','max_uv_frac'):
            out[k] = max(value(r,k) for r in rows.values())
        out['min_chart_ratio'] = min(value(r,'chart_min_ratio') for r in rows.values())
        out['vs_grid'] = contrast(rows,base['grid'])
        if mode!='exact':
            out['vs_exact'] = contrast(rows,series['exact'])
    total = results['bounded']['moved_total']
    results['overall_retained_fraction'] = results['guarded']['moved_total']/total if total else None
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path,nargs='?',default=HERE.parent/'evidence')
    parser.add_argument('--collect',type=Path,help='results folder with guarded/ triplets')
    args = parser.parse_args()
    if args.collect:
        collect(args.collect/'guarded',args.folder/'guarded.csv')
    print(json.dumps(report(args.folder),allow_nan=False,indent=2))


if __name__=='__main__':
    main()
