import unittest
from pathlib import Path
import sys
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import papyrus as p
from measures import measure


def plane(h=9, w=14):
    uv = p.grid((h,w), 2)
    return np.concatenate([uv,np.full((h,w,1),0.25)],axis=-1).astype('f4')


class TestSolver(unittest.TestCase):
    def test_isometric(self):
        for h,w in [(2,2), (3,17), (11,8), (4,4)]:
            xyz = plane(h,w)
            uv, hist = p.fit(xyz)
            self.assertEqual(len(hist),1)
            np.testing.assert_array_equal(uv,xyz[...,:2])
            self.assertLess(abs(hist[0,0]),1e-12)

    def test_gradient(self):
        rng = np.random.default_rng(101)
        x = plane(7,11)
        x[...,2] = rng.uniform(-0.6,0.6,x.shape[:2])
        uv = x[...,:2].astype('f8') + rng.normal(size=(7,11,2))*0.2
        m = np.ones((7,11),bool)
        m[2:4,3:5] = False
        e,g = p.energy_gradient(x,uv,m)
        score = measure(x,uv,p.faces(m))
        self.assertAlmostEqual(e,score['area']*score['energy'],places=9)
        np.testing.assert_allclose(g.sum(axis=(0,1)),0,atol=1e-12)
        for _ in range(6):
            q = rng.normal(size=g.shape)
            eps = 1.e-6
            fd = (p.energy_gradient(x,uv+eps*q,m)[0] - p.energy_gradient(x,uv-eps*q,m)[0])/(2*eps)
            self.assertAlmostEqual(fd,float((g*q).sum()),delta=2.e-6)

    def test_affine(self):
        x = plane(21,24)
        x[...,0] += 0.4*x[...,1]
        uv,h = p.fit(x,steps=70)
        self.assertLess(h[-1,0],h[0,0]*1e-3)
        self.assertTrue((np.diff(h[:,0])<=1e-12).all())
        self.assertGreater(h[:,1].min(),0)
        score = measure(x,uv,p.faces(np.ones(x.shape[:2],bool)))
        self.assertAlmostEqual(h[-1,0],score['energy'],places=10)

    def test_invalid(self):
        x = plane()
        self.assertRaises(ValueError,p.fit,x,pitch=0)
        self.assertRaises(ValueError,p.fit,x,valid=np.ones((2,8)))
        self.assertRaises(ValueError,p.fit,x,initial=x[:,:,:2][:,::-1])
        self.assertRaises(ValueError,p.fit,x,steps=-1)
        self.assertRaises(ValueError,p.fit,x,tol=float("nan"))
        self.assertRaises(ValueError,p.fit,x,valid=np.zeros(x.shape[:2]))
        self.assertRaises(ValueError,p.fit,x,initial=np.zeros((2,2,2)))
        x[1]=x[0]
        self.assertRaises(ValueError,p.fit,x)
        x[0,0]=np.inf
        self.assertRaises(ValueError,p.fit,x)

    def test_disconnected(self):
        x = plane(9,17)
        x[...,1] *= 1.45
        x[3:5,2:4]= -1
        x[:,8:10]= -1
        orig = x.copy()
        valid=x[...,0]>=0
        f=p.faces(valid)
        self.assertEqual(len(f),2*int(p.quads(valid).sum()))
        self.assertTrue(valid.ravel()[f].all())
        uv,h=p.fit(x)
        np.testing.assert_array_equal(orig,x)
        self.assertGreater(h[0,0],h[-1,0])
        self.assertEqual(measure(x,uv,f)['flips'],0)
        np.testing.assert_array_equal(uv[~valid],p.grid(valid.shape,2)[~valid])

    def test_deterministic_and_scale(self):
        x=plane(10,11)
        x[...,2] += 1.7*np.sin(0.4*x[...,0])
        v,h=p.fit(x,steps=13)
        w,k=p.fit(x,steps=13)
        np.testing.assert_array_equal(v,w)
        np.testing.assert_array_equal(h,k)
        z,d=p.fit(x*2,pitch=4,steps=13)
        np.testing.assert_allclose(v*2,z,atol=1e-8)
        np.testing.assert_allclose(h[:,0],d[:,0],atol=1e-10)


if __name__ == '__main__':
    unittest.main()
