from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
import unittest

import numpy as np
import tifffile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from papyrus import faces,grid,quads
from measures import measure
from surfaces import load_surface,write_surface
from unwrap import unwrap
from raster import rasterize
from topology import validate_uv


def sheet(h=17,w=22):
    pos = grid((h,w),2.)
    return np.dstack([pos,2.+np.sin(pos[...,0])*.18]).astype(np.float32)


class TestSurfaceIO(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.inp = self.root/'original'
        self.out = self.root/'result'
        self.x = sheet()
        self.x[5:7,6:8] = -1
        write_surface(self.inp,self.x,2.,'example')

    def test_roundtrip(self):
        data,valid,pitch = load_surface(self.inp)
        np.testing.assert_array_equal(data,self.x)
        np.testing.assert_array_equal(valid,self.x[...,0]>=0)
        self.assertEqual(pitch,(2.,2.))
        self.assertRaises(FileExistsError,write_surface,self.inp,data,2.,'other')

    def test_anisotropic_and_mask(self):
        meta = self.inp/'meta.json'
        meta.write_text(json.dumps(dict(scale=[1./3.,.5])))
        h,w = self.x.shape[:2]
        mask = np.ones((2*h,3*w),np.uint8)*255
        mask[7,9] = 0
        tifffile.imwrite(self.inp/'mask.tif',mask,metadata=None)
        x,valid,pitch = load_surface(self.inp)
        self.assertEqual(pitch,(3.,2.))
        self.assertFalse(valid[3,3])
        self.assertEqual(valid.sum(),h*w-5)
        self.assertEqual(load_surface(self.inp,input_pitch=1.)[-1],(1.,1.))
        tifffile.imwrite(self.inp/'mask.tif',mask[:5,:6],metadata=None)
        self.assertRaises(ValueError,load_surface,self.inp)

    def test_full_job(self):
        r = unwrap(self.inp,self.out,steps=0,obj=True)
        self.assertEqual(r['iterations'],0)
        self.assertEqual(json.loads((self.out/'report.json').read_text()),r)
        self.assertAlmostEqual(r['resampled_area_fraction'],1.,places=7)
        x,valid,pitch = load_surface(self.out/'tifxyz')
        np.testing.assert_array_equal(x,self.x)
        with np.load(self.out/'map.npz',allow_pickle=False) as m:
            f = m['faces']
            np.testing.assert_array_equal(f,faces(valid))
            np.testing.assert_array_equal(m['uv'],grid(valid.shape,2.))
        with np.load(self.out/'samples.npz',allow_pickle=False) as m:
            ids,bary = m['face_id'],m['barycentric']
            np.testing.assert_array_equal(ids>=0,valid)
            rebuilt = np.einsum('ij,ijk->ik',bary[valid],self.x.reshape(-1,3)[f[ids[valid]]])
            np.testing.assert_allclose(rebuilt,x[valid],atol=1.e-6)
        lines = (self.out/'surface.obj').read_text().splitlines()
        self.assertEqual(len(f),sum(s.startswith('f ') for s in lines))
        self.assertEqual(valid.sum(),sum(s.startswith('v ') for s in lines))
        self.assertEqual(valid.sum(),sum(s.startswith('vt ') for s in lines))
        for s in lines:
            if s.startswith('vt '):
                self.assertTrue(all(0.<=float(v)<=1. for v in s.split()[1:]))
        self.assertRaises(FileExistsError,unwrap,self.inp,self.out)
        self.assertRaises(ValueError,unwrap,self.inp,self.inp/'sub')
        np.testing.assert_array_equal(self.x,load_surface(self.inp)[0])

    def test_no_partial_output(self):
        np.save(self.root/'bad.npy',np.zeros((8,9,3),np.float32))
        self.assertRaises(ValueError,unwrap,self.root/'bad.npy',self.out)
        self.assertFalse(self.out.exists())
        self.assertRaises(ValueError,unwrap,self.inp,self.out,max_pixels=5)
        self.assertFalse(self.out.exists())
        self.assertRaises(ValueError,unwrap,self.inp,self.out,pitch=1.e-10)
        self.assertFalse(self.out.exists())

    def test_no_raster(self):
        np.save(self.root/'x.npy',self.x)
        unwrap(self.root/'x.npy',self.out,map_only=True)
        self.assertFalse((self.out/'tifxyz').exists())
        self.assertFalse((self.out/'samples.npz').exists())
        self.assertTrue((self.out/'map.npz').exists())


class TestCorrection(unittest.TestCase):
    def test_corrected_surface_is_on_source(self):
        x = sheet(29,37)
        g = x[...,:2].astype(float)
        x[...,2] += np.random.default_rng(3).uniform(-2,2,x.shape[:2])
        x += [3000.,2000.,7000.]
        x[9:11,19:21] = -1
        orig = x.copy()
        raw,_,f0,w0 = rasterize(x,g,pitch=1.6,return_mapping=True)
        y,info,f1,w1 = rasterize(x,g,pitch=1.6,return_mapping=True,correction=.125)
        changed = info['correction']
        self.assertGreater(changed['adjusted_nodes'],0)
        self.assertLessEqual(changed['max_uv_shift_fraction'],.125)
        self.assertLessEqual(changed['max_xyz_shift_fraction'],.125)
        np.testing.assert_array_equal(orig,x)
        np.testing.assert_array_equal(f0,f1)
        ok = f1>=0
        np.testing.assert_array_equal(ok,y[...,0]>=0)
        np.testing.assert_allclose(w1[ok].sum(axis=1),1.,atol=1.e-12)
        self.assertGreaterEqual(w1.min(),-1.e-14)
        corners = faces(x[...,0]>=0)[f1[ok]]
        rebuilt = np.einsum('ij,ijk->ik',w1[ok],x.reshape(-1,3)[corners])
        np.testing.assert_array_equal(rebuilt.astype('f4'),y[ok])
        geomap = grid(f1.shape,1.6)
        geomap[ok] = np.einsum('ij,ijk->ik',w1[ok],g.reshape(-1,2)[corners])
        validate_uv(geomap,ok)
        np.testing.assert_array_less(np.linalg.norm(raw[ok]-y[ok],axis=1),.2+1.e-6)
        fixed = np.ones(ok.shape,bool)
        fixed[1:-1,1:-1] = ~quads(quads(ok))
        np.testing.assert_array_equal(raw[fixed],y[fixed])
        exact = grid(f1.shape,1.6)
        before = measure(raw,exact,faces(ok))
        after = measure(y,exact,faces(ok))
        self.assertLess(after['energy']*after['area'],before['energy']*before['area'])

    def test_identity_unchanged(self):
        x = sheet()
        x[...,2] = 0.
        y,meta = rasterize(x,x[...,:2],correction=.2)
        self.assertEqual(meta['correction']['adjusted_nodes'],0)
        np.testing.assert_array_equal(x,y)
        for r in [-.2,.21,np.inf,np.nan]:
            self.assertRaises(ValueError,rasterize,x,x[...,:2],correction=r)

if __name__=='__main__':
    unittest.main()
