"""Fit a low-distortion UV map to the complete cells of a 3D grid."""
from __future__ import annotations
import ctypes as ct
from functools import lru_cache
import os
import pathlib
import sys
import numpy as np

_ERRORS = {
    -1: "invalid shape or argument",
    -2: "no complete quads",
    -3: "zero-area or numerically degenerate 3D triangle",
    -4: "initial map must have a positive finite Jacobian on every triangle",
    -5: "unstable step, check scale and geometry",
    -6: "line search exhausted",
    -7: "insufficient memory",
    -8: "unexpected solver exception",
}


@lru_cache(maxsize=1)
def _library():
    suffix = ".dylib" if sys.platform == "darwin" else ".so"
    path = pathlib.Path(__file__).resolve().parent / ("libpapyrus" + suffix)
    if not path.is_file():
        raise RuntimeError(f"Build the library first. Missing {path.name}")
    lib = ct.CDLL(os.fspath(path))
    arr = np.ctypeslib.ndpointer
    xy = arr(np.float64, ndim=3, flags=("C_CONTIGUOUS", "ALIGNED"))
    args = [ct.c_int, ct.c_int,
            arr(np.float32, ndim=3, flags=("C_CONTIGUOUS", "ALIGNED")),
            arr(np.uint8, ndim=2, flags=("C_CONTIGUOUS", "ALIGNED")), xy]
    lib.papyrus_solve.argtypes = args + [ct.c_int, ct.c_double, arr(np.float64, ndim=2, flags="C_CONTIGUOUS")]
    lib.papyrus_evaluate.argtypes = args + [xy, ct.POINTER(ct.c_double)]
    for fn in [lib.papyrus_solve, lib.papyrus_evaluate]:
        fn.restype = ct.c_int
    return lib


def _success(n):
    if n < 0:
        raise ValueError(_ERRORS.get(n, f"error {n}"))


def grid(shape, pitch):
    """Return in-plane source-scale UVs, increasing to the right and down."""
    h, w = shape
    if not (np.isfinite(pitch) and pitch > 0):
        raise ValueError("pitch must be finite and positive")
    v = np.empty((h, w, 2), dtype=np.float64)
    v[..., 0] = np.arange(w) * float(pitch)
    v[..., 1] = np.arange(h)[:, None] * float(pitch)
    return v


def _prepare(xyz, valid, pitch, init):
    xyz = np.require(xyz, dtype=np.float32, requirements=['C', 'A'])
    if xyz.ndim != 3 or xyz.shape[-1] != 3 or min(xyz.shape[:2]) < 2 or xyz.shape[0]*xyz.shape[1] > 50_000_000:
        raise ValueError("expected H x W x 3 with H,W >= 2 and at most 50 million nodes")
    h, w = xyz.shape[:2]
    if valid is None:
        valid = xyz[..., 0] >= 0
    valid = np.require(np.asarray(valid, dtype=bool), dtype=np.uint8, requirements=['C','A'])
    if valid.shape != (h, w):
        raise ValueError("mask must have shape H x W")
    if np.any(valid & ~np.isfinite(xyz).all(axis=2)):
        raise ValueError("non-finite input at a valid node")
    uv = grid((h,w), pitch) if init is None else np.array(init, dtype=np.float64, order='C', copy=True)
    if uv.shape != (h, w, 2) or not np.all(np.isfinite(uv)):
        raise ValueError("initial coordinates must be finite H x W x 2")
    return h, w, xyz, valid, uv


def fit(xyz, *, pitch=2., valid=None, initial=None, steps=72, tol=1.e-7):
    """Return (uv, history). Entries without incident complete quads stay at their initial UV.

    History columns are area-averaged symmetric Dirichlet energy minus four,
    min and max area ratio, accepted step length, and number of trial steps.
    Row zero records the initial UVs. Caller-owned inputs are never modified.
    """
    if not isinstance(steps, (int, np.integer)) or steps < 0 or steps > 10_000:
        raise ValueError("steps must be an integer from 0 to 10000")
    if not 0 <= tol < 1:
        raise ValueError("tol must be in [0,1)")
    inputs = _prepare(xyz, valid, pitch, initial)
    history = np.empty((int(steps)+1, 5), np.float64)
    n = _library().papyrus_solve(*inputs, int(steps), float(tol), history)
    _success(n)
    return inputs[-1], history[:n+1]


def energy_gradient(xyz, uv, valid=None):
    """Return the integral (without area normalization) and its gradient."""
    inputs = _prepare(xyz, valid, 1., uv)
    grad = np.empty_like(inputs[-1])
    value = ct.c_double()
    _success(_library().papyrus_evaluate(*inputs, grad, ct.byref(value)))
    return value.value, grad


def quads(valid):
    """Upper-left index mask for cells with four valid samples."""
    v = np.asarray(valid, dtype=bool)
    return v[:-1,:-1] & v[1:,:-1] & v[:-1,1:] & v[1:,1:]


def faces(valid):
    """Return both triangles per valid cell, using the same diagonal as VC3D."""
    v = np.asarray(valid, dtype=bool)
    w = v.shape[1]
    y, x = np.nonzero(quads(v))
    a = (y*w+x).astype(np.int32)
    out = np.empty((len(a), 2, 3), dtype=np.int32)
    out[:,0,0] = a+w
    out[:,0,1] = a
    out[:,0,2] = a+1
    out[:,1,0] = a+w
    out[:,1,1] = a+1
    out[:,1,2] = a+w+1
    return out.reshape(-1,3)
