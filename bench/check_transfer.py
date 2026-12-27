"""Check transferred coordinates, CT scalar samples and synthetic IDs on four patches.

Run from the root after bench/profiles.py. Results are counts and errors only.
The class field is a construction to test provenance, not a papyrus annotation.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np
import tifffile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from surfaces import load_surface
from transfer import apply, transfer
from unwrap import unwrap


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(a):
    return hashlib.sha256(a.astype('<f4', copy=False).tobytes()).hexdigest()


def check(source, reading, patch, out, guarded):
    xyz = np.load(source, allow_pickle=False)
    require(digest(xyz) == patch['sha256_f32_xyz'], 'unexpected mesh')
    h, w = xyz.shape[:2]
    with np.load(reading[0], allow_pickle=False) as data:
        field = data['surface']
    require(digest(field) == reading[1]['sha256_surface'], 'unexpected CT field')
    require(field.shape == (2*h-1, 2*w-1), 'unexpected subdivision')
    # Only original vertices are observations here. Figure rendering additionally
    # uses the measured midpoints of the edges.
    observations = field[::2, ::2].astype(np.float64)
    require(np.isfinite(observations).all(), 'missing surface values')
    np.save(out/'field.npy', observations)
    unwrap(source, out/'chart', correction=.125 if guarded else 0., guarded=guarded)
    target, kept, _ = load_surface(out/'chart'/'tifxyz')
    with np.load(out/'chart'/'map.npz', allow_pickle=False) as m:
        src, tri = m['input_valid'], m['faces']
    with np.load(out/'chart'/'samples.npz', allow_pickle=False) as m:
        ids, weights = m['face_id'], m['barycentric']
    edges = (src, tri, ids, weights)
    require(np.array_equal(ids >= 0, kept), 'geometry support mismatch')
    mismatch = 0
    for i in range(3):
        v, ok = apply(xyz[:, :, i], *edges, mode='linear')
        require(np.array_equal(ok, kept), 'coordinate support mismatch')
        mismatch += int(np.count_nonzero(v[ok].astype(np.float32) != target[:, :, i][ok]))
    require(mismatch == 0, 'different float32 coordinates after transfer')
    transfer(out/'chart', out/'field.npy', out/'ct', mode='linear')
    v = tifffile.imread(out/'ct'/'values.tif')
    require(np.array_equal(tifffile.imread(out/'ct'/'valid.tif') != 0, kept), 'CT mask')
    vertices = tri[ids[kept]]
    b = weights[kept]
    values = observations.ravel()[vertices]
    # Independent affine form around the first source corner.
    ref = values[:, 0] + (values[:, 1]-values[:, 0])*b[:, 1] + (values[:, 2]-values[:, 0])*b[:, 2]
    discrepancy = float(np.max(np.abs(v[kept] - ref)))
    require(discrepancy <= 1.e-9, 'intensity interpolation error')

    unique = np.arange(h*w, dtype=np.int64).reshape(h, w)
    tag, tag_ok = apply(unique, *edges, mode='labels')
    require(np.array_equal(tag_ok, kept), 'label support mismatch')
    selected = tag[kept, None]
    require(np.all(np.any(vertices == selected, axis=1)), 'label outside face')
    require(np.all(np.sum(b*(vertices == selected), axis=1) == b.max(axis=1)), 'wrong corner')
    require(not np.any((vertices < selected) & (b == b.max(axis=1, keepdims=True))), 'wrong tie')
    return dict(id=patch['id'], guarded=guarded, valid=int(kept.sum()),
                max_scalar_error=discrepancy, coordinate_mismatches=mismatch,
                checked_ids=len(selected))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path)
    parser.add_argument('measurements', type=Path)
    args = parser.parse_args()
    cases = {r['id']: r for r in json.loads((HERE/'test-manifest.json').read_text())}
    for rec in json.loads((HERE/'readings.json').read_text()):
        name = rec['id']
        source = args.data/(name+'.npy')
        field = args.measurements/(name+'.npz')
        for guarded in (False, True):
            with TemporaryDirectory() as work:
                result = check(source, (field, rec), cases[name], Path(work), guarded)
            print(json.dumps(result, allow_nan=False), flush=True)


if __name__ == '__main__':
    main()
