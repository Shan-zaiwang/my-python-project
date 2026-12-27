from pathlib import Path
import sys
import unittest
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import papyrus as p
from raster import rasterize, _boundary_cells, _box_batches


def flat(h=12,w=13):
    g = p.grid((h,w),1.)
    return np.concatenate([g,(2+0.5*g[...,0]-0.15*g[...,1])[...,None]],axis=2).astype('f4')


class TestSampling(unittest.TestCase):
    def test_identity(self):
        x = flat(23,37)
        y,rep = rasterize(x,x[...,:2]+[3.7,-5.2],pitch=1)
        np.testing.assert_allclose(y,x,rtol=0,atol=2.e-6)
        self.assertEqual(rep['complete_cells'],22*36)
        self.assertEqual(rep['trimmed_nodes'],0)

    def test_pitched(self):
        x = flat(7,8)
        y,rep = rasterize(x,x[...,:2],pitch=.5)
        u = p.grid((13,15),.5)
        np.testing.assert_allclose(y[...,:2],u,atol=1.e-7)
        np.testing.assert_allclose(y[...,2],2+.5*u[...,0]-.15*u[...,1],atol=5.e-7)

    def test_diagonal(self):
        x = flat(2,2)
        x[...,2] = [[2,1],[3,6]]
        y,_ = rasterize(x,x[...,:2],pitch=.25)
        self.assertEqual(y[2,2,2],2)
        self.assertEqual(y[1,1,2],2)
        self.assertEqual(y[3,3,2],4)

    def test_missing(self):
        x = flat()
        uv = x[...,:2].copy()
        x[3:5,6:9] = -1
        out,r = rasterize(x,uv,pitch=1)
        np.testing.assert_array_equal(out,x)
        self.assertEqual(r['holes'],1)
        self.assertEqual(r['trimmed_nodes'],0)

    def test_gap_smaller_than_target_grid(self):
        x = flat(21,21)
        uv = x[...,:2].copy()
        x[10,10] = -1.
        out,r = rasterize(x,uv,pitch=4)
        self.assertEqual(r['boundary_crossed_cells'],1)
        self.assertEqual(r['trimmed_nodes'],1)
        self.assertFalse(p.quads(out[...,0]>=0)[2,2])

    def test_boundary_scan(self):
        for a,b,n in [((0,0),(0,3),0),((0,2),(4,2),0),
                      ((.25,.25),(3.75,.25),4),((1.5,1.5),(3.5,3.5),3),
                      ((3.8,0.75),(.25,.4),4),((1.5,-.1),(1.5,4),4),
                      ((.5,.5),(.5,.65),1)]:
            cells = set(_boundary_cells(a,b,5,5))
            self.assertEqual(len(cells),n)
            self.assertEqual(cells,set(_boundary_cells(b,a,5,5)))

    def test_large_boxes(self):
        positions = np.array([[0,0],[500,0],[0,500],[2,1]],float)
        tri = np.array([[0,1,2],[0,3,2]],int)
        counts = [0,0]
        for i,x,y in _box_batches(positions,tri):
            self.assertLessEqual(len(i),131072)
            self.assertEqual(x.shape,y.shape)
            for k in range(len(counts)):
                counts[k]+=int(np.sum(i==k))
        self.assertEqual(counts,[501**2,3*501])

    def test_bad(self):
        x = flat()
        for pitch in [0,-1,np.inf,np.nan,1.e-12,100.]:
            self.assertRaises(ValueError,rasterize,x,x[...,:2],pitch=pitch)
        self.assertRaises(ValueError,rasterize,x,x[...,:2],max_pixels=8)
        self.assertRaises(ValueError,rasterize,x,x[::-1,:,:2])

    def test_wrapped_sheet(self):
        u = p.grid((14,23),1.)
        a = u[...,0]*.1
        x = np.stack((25+10*np.sin(a),u[...,1],25+10*np.cos(a)),axis=2).astype('f4')
        y,report = rasterize(x,u,pitch=.5)
        np.testing.assert_allclose(y[::2,::2],x,atol=1.e-6)
        radius = np.hypot(y[...,0]-25,y[...,2]-25)
        self.assertLess(np.abs(radius-10).max(),.013)


if __name__=='__main__':
    unittest.main()
