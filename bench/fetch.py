"""Recover the pinned ATLAS evaluation surfaces via verified HTTP byte ranges.

Only the exact 18 public files named in ranges.json are supported. Read the
8 KiB footer of a requested shard, then 3 MiB at each of three offsets. The
purpose is to reproduce a convenience sample without downloading 8+ GB.
The tiny page decoder is private to this pinned sample and checks its input
hashes before parsing. For other Parquet files use a complete Parquet reader.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import time

import numpy as np
import requests

from atlas_pages import decode,metadata

HERE = Path(__file__).resolve().parent
REPO = 'https://huggingface.co/datasets/Qualzz20/ATLAS-15k'
REV = 'fabd0c5496d5584a5f4c5783ee60d471198e182f'
SPAN = 3*1024**2


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_range(shard,expected,offset=None):
    n = 8192 if offset is None else SPAN
    span = f'-{n}' if offset is None else f'{offset}-{offset+n-1}'
    url = f'{REPO}/resolve/{REV}/data/train-{shard:05d}-of-00018.parquet'
    for attempt in range(3):
        try:
            with requests.get(url,headers={'Range': 'bytes='+span,'Accept-Encoding':'identity'},
                              timeout=(12,75),stream=True) as r:
                if r.status_code in (401,403,404):
                    raise ValueError(f'public range unavailable ({r.status_code})')
                r.raise_for_status()
                m = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',r.headers.get('Content-Range',''))
                if not m or r.status_code!=206:
                    raise ValueError('expected HTTP 206 with a single exact range')
                start,stop,total = map(int,m.groups())
                if stop-start+1!=n or start!=(total-n if offset is None else offset):
                    raise ValueError('unexpected byte range')
                data = bytearray()
                for part in r.iter_content(65536):
                    data.extend(part)
                    if len(data)>n:
                        raise ValueError('oversized response')
            if len(data)!=n:
                raise IOError('incomplete prefix')
            if sha(data)!=expected:
                raise ValueError(f'checksum mismatch for shard {shard} at {span}')
            return bytes(data),start
        except (requests.RequestException,IOError):
            if attempt==2:
                raise
            time.sleep(2+attempt)


def extract(shard,manifest,ranges,dest):
    info = ranges[str(shard)]
    footer,base = read_range(shard,info['footer'])
    col = metadata(footer)
    allowed = decode(footer,base,col['3DINK_PRIZE_ALLOWED'])[0]
    points = []
    for k in 'xyz':
        off,expected = info['ranges'][k]
        raw,offset = read_range(shard,expected,off)
        if k=='x':
            names = decode(raw,offset,col['id'])[0]
            scans = decode(raw,offset,col['scan'])[0]
        points.append(decode(raw,offset,col[k]))
    n = min(len(x) for x,y in points)
    row = points[0][1][:n]
    if row[0]!=0 or not all(np.array_equal(row,y[:n]) for x,y in points):
        raise ValueError('axis nesting mismatch')
    cuts = np.flatnonzero(row==0)
    # A following row start, in all three prefixes, certifies completeness.
    found = {r for r in range(len(cuts)-1) if allowed[r]}
    expected = {m['row']:m for m in manifest if m['shard']==shard}
    if found!=set(expected):
        raise ValueError('eligible complete rows differ from manifest')
    for i in sorted(found):
        lo,hi = cuts[i:i+2]
        m = expected[i]
        key = names[i]
        if (key!=m['id'] or scans[i]!=m['scan'] or not re.fullmatch(r'PHerc[\w-]+',key)
                or m['3DINK_PRIZE_ALLOWED'] is not True):
            raise ValueError('metadata mismatch')
        h,w,c = m['shape']
        if (c!=3 or hi-lo!=h*w or
                not np.array_equal(np.flatnonzero(row[lo:hi]!=2),np.arange(h)*w)):
            raise ValueError('shape mismatch')
        xyz = np.column_stack([x[lo:hi] for x,y in points]).reshape(h,w,3)
        if (not np.isfinite(xyz).all() or sha(xyz.astype('<f4').tobytes())!=m['sha256_f32_xyz']
                or int(np.count_nonzero(xyz[...,0]>=0))!=m['valid']):
            raise ValueError('XYZ mismatch')
        path = dest/(key+'.npy')
        if path.exists():
            prior = np.load(path,allow_pickle=False)
            if prior.dtype!=xyz.dtype or not np.array_equal(xyz,prior):
                raise ValueError(f'existing sample differs at {key}')
            continue
        with path.open('xb') as f:
            np.save(f,xyz,allow_pickle=False)
    return len(found)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out',type=Path)
    parser.add_argument('--shards',type=int,nargs='+',choices=range(18))
    parser.add_argument('--development',action='store_true',help='select the separate development set')
    args = parser.parse_args()
    name = 'dev-manifest.json' if args.development else 'test-manifest.json'
    manifest = json.loads((HERE/name).read_text())
    ranges = json.loads((HERE/'ranges.json').read_text())
    eligible = [i for i in range(18) if (i%3==0)==args.development]
    shards = args.shards or eligible
    if not set(shards)<=set(eligible):
        parser.error('do not mix development shards 0,3,6,9,12,15 with test shards')
    args.out.mkdir(exist_ok=True,parents=True)
    for i in sorted(set(shards)):
        print('verified shard',i,'rows',extract(i,manifest,ranges,args.out),flush=True)


if __name__=='__main__':
    main()
