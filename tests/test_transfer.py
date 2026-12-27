from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import sys
import unittest

import numpy as np
import tifffile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import transfer
from papyrus import faces, grid
from unwrap import unwrap
from surfaces import load_surface


class TestField(unittest.TestCase):
    def setUp(self):
        self.observed = np.ones((2, 2), bool)
        self.f = faces(self.observed)
        self.ids = np.array([[0, 1], [0, -1]], np.int32)
        self.w = np.array([[[0, .5, .5], [.5, .5, 0]],
                           [[.15, .25, .6], [0, 0, 0]]])
        self.a = np.arange(4).reshape(2, 2) * 4

    def run_case(self, mode, values=None, mask=None):
        return transfer.apply(self.a if values is None else values,
                              self.observed, self.f, self.ids, self.w, mode=mode, mask=mask)

    def test_linear_and_chunk_boundaries(self):
        with patch.object(transfer, '_BLOCK', 1):
            result, mask = self.run_case('linear')
        np.testing.assert_allclose(result, [[2, 6], [3.6, 0]], rtol=0, atol=1.e-14)
        np.testing.assert_array_equal(mask, self.ids >= 0)

    def test_integer_identity_zero_and_ties(self):
        labels = np.array([[0, 2**61+3], [7, 9]], np.uint64)
        out, ok = self.run_case('labels', labels)
        self.assertEqual(out.dtype, labels.dtype)
        np.testing.assert_array_equal(out, np.array([[0, 2**61+3], [2**61+3, 0]], np.uint64))
        self.assertTrue(ok[0, 0])
        self.assertFalse(ok[1, 1])

    def test_missing_is_not_zero(self):
        a = self.a.astype(float)
        a[1, 0] = np.nan
        out, ok = self.run_case('linear', a)
        np.testing.assert_array_equal(ok, [[True, False], [False, False]])
        self.assertEqual(out[0, 0], 2.)
        m = np.array([[1, 0], [1, 1]], np.uint8)
        out, ok = self.run_case('labels', mask=m)
        np.testing.assert_array_equal(ok, [[True, False], [False, False]])
        self.assertFalse(out.any())
        self.assertFalse(self.run_case('linear', mask=m)[1].any())

    def test_invalid_inputs(self):
        for mode, data in [('other', self.a), ('labels', self.a * 1.),
                           ('linear', self.a[:, :1]), ('linear', self.a[..., None])]:
            with self.assertRaises(ValueError):
                self.run_case(mode, data)
        with self.assertRaises(ValueError):
            self.run_case('labels', mask=np.zeros((2, 3), bool))
        with self.assertRaises(ValueError):
            self.run_case('linear', mask=np.ones((2, 2), float))

    def test_invalid_geometry(self):
        for face in (-2, 2):
            self.ids[0, 0] = face
            with self.assertRaises(ValueError):
                self.run_case('linear')
        self.ids[0, 0] = 0
        for value in (-.1, .32, np.nan):
            self.w[0, 0, 0] = value
            with self.assertRaises(ValueError):
                self.run_case('linear')
        self.w[0, 0, 0] = 0
        self.w[1, 1, 0] = 1
        with self.assertRaisesRegex(ValueError, 'missing'):
            self.run_case('labels')
        self.f[0, 1] = 3
        with self.assertRaisesRegex(ValueError, 'face table'):
            self.run_case('linear')


class TestFiles(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        xy = grid((15, 19), 2.)
        self.xyz = np.dstack([xy, 5 + np.sin(xy[..., 0] * .2)]).astype(np.float32)
        self.xyz[5:8, 4:7] = -1
        self.source = self.root/'xyz.npy'
        self.result = self.root/'out'
        self.field = self.root/'input.npy'
        np.save(self.source, self.xyz)
        np.save(self.field, self.xyz[..., 2])

    def test_export_coordinates_with_hole(self):
        for label, opts in [('exact', {}), ('guard', dict(correction=.125, guarded=True))]:
            result = self.root/label
            unwrap(self.source, result, **opts)
            dest = self.root/('channel-'+label)
            report = transfer.transfer(result, self.field, dest, mode='linear')
            positions, valid, _ = load_surface(result/'tifxyz')
            self.assertTrue(np.any(~valid))
            self.assertEqual(report['observed_nodes'], int(valid.sum()))
            self.assertEqual(report, json.loads((dest/'report.json').read_text()))
            values = tifffile.imread(dest/'values.tif')
            mask = tifffile.imread(dest/'valid.tif')
            np.testing.assert_array_equal(mask, valid.astype(np.uint8)*255)
            np.testing.assert_allclose(values[valid], positions[..., 2][valid],
                                       atol=5.e-7, rtol=0)

    def test_mask_and_integer_codes(self):
        unwrap(self.source, self.result)
        dest = self.root/'codes'
        tag = self.root/'tag.tif'
        obs = self.root/'observed.tiff'
        data = np.zeros(self.xyz.shape[:2], np.int32)
        data[:, 10:] = 35209
        tifffile.imwrite(tag, data)
        mask = np.ones(data.shape, np.uint8)
        mask[:3] = 0
        tifffile.imwrite(obs, mask)
        r = transfer.transfer(self.result, tag, dest, mode='labels', mask=obs)
        self.assertTrue(0 < r['observed_nodes'] < r['geometric_nodes'])
        ok = tifffile.imread(dest/'valid.tif') != 0
        self.assertEqual(set(tifffile.imread(dest/'values.tif')[ok]), {0, 35209})
        with self.assertRaises(FileExistsError):
            transfer.transfer(self.result, tag, dest, mode='labels')
        np.testing.assert_array_equal(tifffile.imread(tag), data)

    def test_reject_wrong_grid_and_partial_files(self):
        unwrap(self.source, self.result)
        dest = self.root/'bad'
        np.save(self.field, self.xyz[1:, :, 2])
        with self.assertRaisesRegex(ValueError, 'source grid'):
            transfer.transfer(self.result, self.field, dest, mode='linear')
        self.assertFalse(dest.exists())
        with self.assertRaisesRegex(ValueError, 'outside'):
            transfer.transfer(self.result, self.field, self.result/'wrong', mode='linear')
        with self.assertRaisesRegex(ValueError, 'limit'):
            transfer.transfer(self.result, self.field, dest, mode='linear', limit=4)
        with self.assertRaises(ValueError):
            transfer.transfer(self.result, self.source, dest, mode='linear')
        self.assertFalse(dest.exists())

    def test_no_map_only_transfer(self):
        unwrap(self.source, self.result, map_only=True)
        with self.assertRaisesRegex(ValueError, 'raster'):
            transfer.transfer(self.result, self.field, self.root/'wrong', mode='linear')


if __name__ == '__main__':
    unittest.main()
