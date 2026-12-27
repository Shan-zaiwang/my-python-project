from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory

import numpy as np
HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE),str(HERE/'bench')]

import papyrus as p
from conservative import conservative_sample
from demo import curl
from measures import measure,singular_values
from profiles import chunks,high_resolution,linear,required,interpolate
from raster import rasterize
from sections import directed,project,section,interpolate_midpoints
from surfaces import load_surface
from topology import validate_uv
from unwrap import unwrap


class TestSampling(unittest.TestCase):
    def test_constant_and_linear(self):
        g = p.grid((8,9),2.)
        xyz = np.dstack((g,30.+.5*g[...,0]))
        h = high_resolution(g)
        expected = 40.+.1*h[...,0]-.4*h[...,1]
        np.testing.assert_allclose(project(xyz,g,expected),expected,rtol=0.,atol=1.e-10)
        np.testing.assert_array_equal(high_resolution(xyz)[1::2,1::2],
                                      (xyz[:-1,1:]+xyz[1:,:-1])/2.)

    def test_midpoints_and_corners(self):
        shape = (2,2)
        f = p.faces(np.ones(shape,bool))
        # The center of a cell is the midpoint of the NE-SW diagonal.
        field = np.array([[.1,3.,8.],[7.,11.,23.],[60.,5.,9.]])
        P = np.eye(3)
        w = np.vstack((P,.5*(1.-P),np.full(3,1./3),[.7,.1,.2]))
        for i,(a,b,c) in enumerate(f):
            s = interpolate_midpoints(field,shape,f,np.full(len(w),i),w)
            row,col = np.array([a,b,c])//2,np.array([a,b,c])%2
            corner = field[2*row,2*col]
            mid = field[row.sum()-row,col.sum()-col]
            np.testing.assert_allclose(s[:3],corner,atol=1.e-12)
            np.testing.assert_allclose(s[3:6],mid,atol=1.e-12)
            self.assertAlmostEqual(s[6],mid.mean())
            self.assertAlmostEqual(s[7],.4*corner[0]+.2*mid[2]+.4*mid[1])

    def test_section(self):
        g = p.grid((5,9),2.)
        xyz = np.dstack((g,7+g[...,1]))
        lines = section(xyz,10.5)
        np.testing.assert_allclose(lines[:,:,1],3.5)
        self.assertEqual(lines[:,:,0].min(),0.)
        self.assertEqual(lines[:,:,0].max(),16.)
        self.assertAlmostEqual(directed(lines,lines)['maximum'],0.)
        self.assertAlmostEqual(directed(lines,lines+[0.,2.])['median'],2.)
        self.assertRaises(ValueError,section,xyz,100.)

    def test_xyz_to_zyx(self):
        shape = [320,350,400]
        pts = np.array([[127,127,127],[128,128,128],[1,254,22],[366,59,57]])
        index = linear(pts,shape)
        rebuilt = np.zeros_like(pts)
        for key,idx,inner in chunks(index,shape):
            z,y,x = map(int,key.split('/'))
            rebuilt[idx] = np.column_stack((inner%128+x*128,
                                             inner//128%128+y*128,
                                             inner//128**2+z*128))
        np.testing.assert_array_equal(pts,rebuilt)
        self.assertRaises(ValueError,linear,np.array([1,-1,3]),shape)

    def test_trilinear(self):
        shape = [10,11,12]
        xyz = np.array([[[2.5,4.2,8.25],[3.1,5.8,1.3]]])
        section_points = np.array([[[8,3,7],[9,3,7]]])
        indices = required(xyz,section_points,shape)
        z,y,x = np.unravel_index(indices,shape)
        values = (x+3*y+11*z).astype(np.uint8)
        field,xy = interpolate(xyz,section_points,shape,indices,values)
        np.testing.assert_allclose(field,xyz @ np.array([1.,3.,11.]),rtol=1.e-6)
        np.testing.assert_array_equal(xy,[[94,95]])


class TestGuards(unittest.TestCase):
    def test_guarded(self):
        u = p.grid((31,42),2.)
        xyz = np.dstack((u,np.zeros(u.shape[:2]))).astype(np.float32)
        xyz[...,2] += np.random.default_rng(19).uniform(-3.,3.,u.shape[:2])
        xyz += [2000.,3000.,2000.]
        xyz[8:11,13:16] = -1.
        a,_,f,w = rasterize(xyz,u,pitch=1.37,return_mapping=True)
        b,rep,g,k = conservative_sample(xyz,u,pitch=1.37,radius=.125)
        np.testing.assert_array_equal(f,g)
        ok = f>=0
        chart = p.grid(f.shape,1.37)
        tri = p.faces(ok)
        initial,final = [measure(v,chart,tri) for v in (a,b)]
        self.assertLess(final['energy'],initial['energy'])
        for key in ('p95_stretch','mean_stretch'):
            self.assertLessEqual(final[key],initial[key]+1.e-11)
        self.assertGreaterEqual(final['within_5pct'],initial['within_5pct']-1.e-11)
        def deviation(v):
            _,_,low,high = singular_values(v,chart,tri)
            return np.maximum(abs(low-1),abs(high-1))
        s0,s1 = deviation(a),deviation(b)
        self.assertFalse(np.any((s0<=.05)&(s1>.05)))
        self.assertLessEqual(s1.max(),s0.max()+1.e-10)
        self.assertFalse(rep['correction']['reverted'])
        self.assertGreater(rep['correction']['adjusted_nodes'],0)
        self.assertLessEqual(np.linalg.norm(b.astype(float)-a,axis=-1).max(),.125*1.37+1.e-10)
        corners = p.faces(xyz[...,0]>=0)[g[ok]]
        restored = np.einsum('ij,ijk->ik',k[ok],xyz.reshape(-1,3)[corners])
        np.testing.assert_array_equal(b[ok],restored.astype('f4'))
        base = np.einsum('ij,ijk->ik',w[ok],u.reshape(-1,2)[corners])
        chart[ok] = np.einsum('ij,ijk->ik',k[ok],u.reshape(-1,2)[corners])
        self.assertLessEqual(np.linalg.norm(chart[ok]-base,axis=-1).max(),.125*1.37+1.e-10)
        validate_uv(chart,ok)

    def test_cli_data_flow(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            np.save(root/'in.npy',curl(26,33))
            self.assertRaises(ValueError,unwrap,root/'in.npy',root/'bad',guarded=True)
            self.assertRaises(ValueError,unwrap,root/'in.npy',root/'bad',correction=.1,map_only=True)
            rep = unwrap(root/'in.npy',root/'out',guarded=True,correction=.125)
            self.assertEqual(rep['sampling']['correction']['mode'],'conservative')
            self.assertEqual(rep['boundary']['holes'] if 'boundary' in rep else rep['sampling']['holes'],1)
            xyz,mask,pitch = load_surface(root/'out'/'tifxyz')
            self.assertEqual(pitch,(2.,2.))
            self.assertTrue(np.all(xyz[~mask]==-1.))

    def test_stationary(self):
        chart = p.grid((3,3),2.)
        xyz = np.dstack((chart,np.ones(chart.shape[:2]))).astype('f4')
        out,report,_,_ = conservative_sample(xyz,chart)
        self.assertEqual(report['correction']['adjusted_nodes'],0)
        np.testing.assert_array_equal(xyz,out)
        self.assertRaises(ValueError,conservative_sample,xyz,chart,radius=.3)


class TestGuardedStudy(unittest.TestCase):
    def test_export_review(self):
        from unwrap import export_review
        s = dict(energy=.01,mean_stretch=.1,p95_stretch=.12,within_5pct=.85)
        self.assertEqual(export_review(s,s,0.,False)['warnings'],[])
        self.assertEqual(export_review(s,s,.125,True)['warnings'],[])
        bad = dict(s,p95_stretch=.13,within_5pct=.8,energy=.009)
        audit = export_review(s,bad,.125,False)
        self.assertEqual(audit['mode'],'bounded')
        self.assertEqual(audit['worse_than_input'],['p95_stretch','within_5pct'])
        self.assertEqual(len(audit['warnings']),2)

    def test_flat_triplet(self):
        from guarded import inspect_modes
        grid = p.grid((9,12),2.)
        x = np.dstack((grid,np.ones(grid.shape[:2]))).astype('f4')
        rows = list(inspect_modes(x,grid,8*11*4))
        self.assertEqual([r['method'] for r in rows],['exact','bounded','guarded'])
        self.assertEqual(len({r['xyz_sha256'] for r in rows}),1)
        for r in rows:
            self.assertEqual(r['moved'],0)
            self.assertEqual(r['lost_good_faces'],0)
            self.assertEqual(r['normal_nonpositive'],0)
            self.assertEqual(r['area_ratio'],1.)

    def test_round_trip_on_curved_sheet(self):
        from guarded import inspect_modes
        x = curl(34,49)
        # A smooth cylinder can be laid flat without a sampling correction.
        # Add transverse ridges to exercise both proposal and replay paths.
        j,i = np.indices(x.shape[:2])
        x[...,0] += np.where(x[...,0]>=0,3.5*np.sin(1.6*j+.6*i),0.)
        uv,_ = p.fit(x)
        source_area = measure(x,uv,p.faces(x[...,0]>=0))['area']
        a,b,c = list(inspect_modes(x,uv,source_area))
        self.assertEqual(a['face_id_sha256'],c['face_id_sha256'])
        self.assertGreater(c['moved'],0)
        self.assertLess(c['moved'],b['moved'])
        self.assertLessEqual(c['p95_stretch'],a['p95_stretch']+1.e-10)
        self.assertEqual(c['normal_nonpositive'],0)
        self.assertEqual(c['lost_good_faces'],0)

    def test_tie_rule_and_zero_denominator(self):
        from guard_report import contrast
        s = dict(energy=0.,p95_stretch=.22,mean_stretch=.1,within_5pct=.77)
        other = dict(s,p95_stretch=.22+5.e-11,mean_stretch=.1-2.e-10,within_5pct=.8)
        changes = contrast({'k':other},{'k':s})
        self.assertEqual(changes['p95_stretch']['tied'],1)
        self.assertEqual(changes['mean_stretch']['lower'],1)
        self.assertEqual(changes['within_5pct']['higher'],1)
        self.assertIsNone(changes['median_relative_energy_change'])
        self.assertRaises(ValueError,contrast,{'k':s},{'b':s})

    def test_missing_variant_is_rejected(self):
        from summarize import matched
        vals = dict(id='item',method='exact',energy=1.,mean_stretch=0.,
                    p95_stretch=0.,within_5pct=.8)
        self.assertRaises(ValueError,matched,[vals],{'item'},['exact','bounded','guarded'])
        self.assertRaises(ValueError,matched,[vals,vals],{'item'},['exact'])


if __name__=='__main__':
    unittest.main()
