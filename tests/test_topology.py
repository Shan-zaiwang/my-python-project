import unittest
import sys
from pathlib import Path

import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from papyrus import grid
from topology import validate_uv, _orient


class TestBoundary(unittest.TestCase):
    def test_plain_and_hole(self):
        mask = np.ones((13,16),bool)
        uv = grid(mask.shape,1)
        np.testing.assert_equal(validate_uv(uv,mask),dict(boundary_edges=54,outer_loops=1,holes=0))
        mask[3:6,4:9] = False
        check = validate_uv(uv,mask)
        self.assertEqual(check['holes'],1)
        self.assertEqual(check['boundary_edges'],74)
        self.assertEqual(check['outer_loops'],1)

    def test_island(self):
        mask = np.ones((18,20),bool)
        mask[3:15,3:17] = False
        mask[6:10,6:10] = True
        uv = grid(mask.shape,1)
        self.assertEqual(validate_uv(uv,mask)['outer_loops'],2)
        uv[6:10,6:10] = uv[6:10,6:10]*0.2
        with self.assertRaisesRegex(ValueError,"nested"):
            validate_uv(uv,mask)

    def test_separated_or_overlapping(self):
        mask = np.ones((8,16),bool)
        mask[:,7] = False
        uv = grid(mask.shape,1)
        self.assertEqual(validate_uv(uv,mask)['outer_loops'],2)
        for delta in [(2,0),(3,-2),(5,0)]:
            move = uv.copy()
            move[:,8:] -= delta
            with self.assertRaisesRegex(ValueError,"boundary"):
                validate_uv(move,mask)

    def test_wrap_without_local_flips(self):
        r,t = np.mgrid[0:6,0:32]
        t = t*0.24
        uv = np.stack(((10+r)*np.cos(t),-(10+r)*np.sin(t)),axis=2)
        with self.assertRaisesRegex(ValueError,"boundary"):
            validate_uv(uv,np.ones(r.shape,bool))
        self.assertEqual(validate_uv(uv[:,:23],np.ones((6,23),bool))['outer_loops'],1)

    def test_reverse_and_pinch(self):
        uv = grid((3,3),1)
        mask = np.ones(uv.shape[:2],bool)
        with self.assertRaisesRegex(ValueError,"flipped"):
            validate_uv(uv[:,::-1],mask)
        mask[0,2] = mask[2,0] = False
        with self.assertRaisesRegex(ValueError,"pinched"):
            validate_uv(uv,mask)

    def test_exact_when_nearly_collinear(self):
        self.assertEqual(_orient((0.,0.),(1.,3.),(2.,6.)),0)
        self.assertEqual(_orient((0.,0.),(1.,3.),(2.,float(np.nextafter(6.,7.)))),1)
        self.assertEqual(_orient((0.,0.),(1.,3.),(2.,float(np.nextafter(6.,5.)))),-1)


if __name__ == '__main__':
    unittest.main()
