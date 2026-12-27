"""Move a scalar channel from the original grid to the exported sample locations.

Read one value per source node. Use the result directory from a single unwrap
run. Keep the output mask separate so zero can be a real class or intensity.
"""
import argparse
import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import tifffile

from papyrus import faces

_BLOCK = 65536


def apply(values, input_valid, triangles, face_id, barycentric, *, mode, mask=None):
    """Return a scalar field and a boolean support mask on the exported grid.

    Linear interpolation requires every positive-weight contributor to be
    observed. Class transfer takes the largest weight and breaks exact ties
    by smallest source flat index. A missing winner stays missing.
    """
    values = np.asarray(values)
    support = np.asarray(input_valid)
    ids = np.asarray(face_id)
    weights = np.asarray(barycentric)
    tri = np.asarray(triangles)
    if mode not in ('linear', 'labels'):
        raise ValueError('choose linear or labels')
    if (values.ndim != 2 or values.shape != support.shape or support.dtype.kind != 'b'
            or min(values.shape) < 2 or values.dtype.kind not in 'buif'):
        raise ValueError('expected a scalar array on the source grid')
    if mode == 'labels' and values.dtype.kind == 'f':
        raise ValueError('use integer or boolean labels')
    if tri.dtype.kind not in 'iu' or not np.array_equal(tri, faces(support)):
        raise ValueError('face table does not match the source grid')
    if (ids.ndim != 2 or ids.dtype.kind != 'i' or weights.shape != ids.shape + (3,)
            or weights.dtype.kind != 'f' or not ids.size or ids.min() < -1
            or ids.max() >= len(tri) or ids.max() < 0):
        raise ValueError('inconsistent face indices or barycentric shape')
    known = support & np.isfinite(values)
    if mask is not None:
        mask = np.asarray(mask)
        if mask.shape != known.shape or mask.dtype.kind not in 'bui':
            raise ValueError('expected an integer or boolean observation mask on the source grid')
        known &= mask != 0

    dtype = np.float64 if mode == 'linear' else values.dtype
    out = np.zeros(ids.size, dtype)
    valid = np.zeros(ids.size, bool)
    data, observed = values.ravel(), known.ravel()
    f, w = ids.ravel(), weights.reshape(-1, 3)
    for start in range(0, ids.size, _BLOCK):
        batch = slice(start, start + _BLOCK)
        hit = f[batch] >= 0
        if np.any(w[batch][~hit] != 0):
            raise ValueError('nonzero weights for a missing output node')
        if not np.any(hit):
            continue
        index = start + np.flatnonzero(hit)
        b = w[index].astype(np.float64, copy=False)
        if (not np.isfinite(b).all() or np.any(b < 0)
                or np.any(np.abs(b.sum(axis=1) - 1) > 1.e-10)):
            raise ValueError('invalid barycentric coordinates')
        vertices = tri[f[index]]
        if mode == 'linear':
            usable = observed[vertices]
            ok = np.all(usable | (b == 0), axis=1)
            numbers = np.where(usable, data[vertices], 0.).astype(np.float64)
            with np.errstate(over='raise', invalid='raise'):
                samples = np.sum(b * numbers, axis=1)
        else:
            winners = b == b.max(axis=1, keepdims=True)
            vertex = np.where(winners, vertices, data.size).min(axis=1)
            ok = observed[vertex]
            samples = data[vertex]
        valid[index] = ok
        out[index[ok]] = samples[ok]
    return out.reshape(ids.shape), valid.reshape(ids.shape)


def _read(path, limit):
    path = Path(path)
    if path.suffix.lower() == '.npy':
        array = np.load(path, mmap_mode='r', allow_pickle=False)
        if not isinstance(array, np.ndarray):
            array.close()
            raise ValueError('expected a single NPY array')
        if array.ndim != 2 or array.size > limit:
            raise ValueError('expected one scalar layer within the size limit')
        return array
    if path.suffix.lower() not in ('.tif', '.tiff'):
        raise ValueError('expected NPY or TIFF input')
    with tifffile.TiffFile(path) as src:
        page = src.pages[0]
        if (len(src.pages) != 1 or page.samplesperpixel != 1 or len(page.shape) != 2
                or math.prod(page.shape) > limit or page.dtype.kind not in 'buif'):
            raise ValueError('expected one scalar TIFF layer within the size limit')
        return page.asarray(maxworkers=1)


def transfer(result, channel, output, *, mode, mask=None, limit=16_000_000):
    """Transfer to a new directory. Never update a channel in place."""
    source, dest = Path(result), Path(output)
    if dest.exists() or dest.is_symlink():
        raise FileExistsError('choose a new output directory')
    if source.resolve() in dest.resolve().parents:
        raise ValueError('keep the new channel outside the geometry result')
    if not (source/'samples.npz').is_file():
        raise ValueError('requires a raster export from unwrap.py, not a map-only result')
    if not 4 <= limit <= 50_000_000:
        raise ValueError('invalid grid size limit')
    data = _read(channel, limit)
    mask_data = None if mask is None else _read(mask, limit)
    # Read only maps produced locally. No need to load the original CT data.
    with np.load(source/'map.npz', allow_pickle=False) as m, \
            np.load(source/'samples.npz', allow_pickle=False) as samples:
        src = m['input_valid']
        ids = samples['face_id']
        if src.size > limit or ids.size > limit:
            raise ValueError('map exceeds grid size limit')
        values, ok = apply(data, src, m['faces'], ids, samples['barycentric'],
                           mode=mode, mask=mask_data)
    if not np.array_equal(ids >= 0, _read(source/'tifxyz'/'x.tif', limit) >= 0):
        raise ValueError('map support differs from exported surface')
    counts = dict(mode=mode, source_shape=list(data.shape), output_shape=list(ids.shape),
                  dtype=str(values.dtype), geometric_nodes=int((ids >= 0).sum()),
                  observed_nodes=int(ok.sum()))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='field-', dir=dest.parent) as folder:
        tmp = Path(folder)/'result'
        tmp.mkdir()
        for name, a in [('values', values), ('valid', ok.astype(np.uint8)*255)]:
            tifffile.imwrite(tmp/(name+'.tif'), a, photometric='minisblack', metadata=None,
                             compression=None, software=False)
        (tmp/'report.json').write_text(json.dumps(counts, indent=2)+'\n', encoding='utf-8')
        if dest.exists() or dest.is_symlink():
            raise FileExistsError('output appeared during transfer')
        os.rename(tmp, dest)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('result', type=Path, help='directory produced by unwrap.py')
    parser.add_argument('channel', type=Path, help='registered scalar TIFF or NPY')
    parser.add_argument('output', type=Path, help='new directory, outside the result')
    parser.add_argument('--mode', choices=['linear', 'labels'], required=True)
    parser.add_argument('--mask', type=Path, help='optional observation mask, zero means unknown')
    parser.add_argument('--limit', type=int, default=16_000_000, help='maximum nodes per grid')
    args = parser.parse_args()
    try:
        report = transfer(**vars(args))
    except (OSError, ValueError, KeyError, FloatingPointError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, allow_nan=False))


if __name__ == '__main__':
    main()
