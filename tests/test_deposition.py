"""Synthetic, offline geometric witnesses. No external projects or printer required."""
import sys,math,tempfile,unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import deposition as dp
from simplecam.beads import Trace,nearest,intervals,unsupported,ray_margins,EMPTY
from simplecam.common import digest,sha


def bead(x,y,u,v,kind=0,width=.4,line=1):
    return [x,y,u,v,width,kind,line]


def box(x=5,y=1,z=.3,dx=5.,dy=1.,dz=.1):
    vertices=np.array([[x+a*dx,y+b*dy,z+c*dz] for c in (-1,1)for b in (-1,1)for a in (-1,1)])
    faces=[]
    for a,b,c,d in ((0,1,2,3),(4,5,6,7),(0,2,4,6),(1,3,5,7),(0,1,4,5),(2,3,6,7)):
        faces+=[[a,b,c],[c,d,b]]
    tri=vertices[faces]
    for face in tri:
        normal=np.cross(face[1]-face[0],face[2]-face[0])
        if np.dot(normal,face[0]-[x,y,z])<0:
            face[[1,2]]=face[[2,1]]
    return tri,tri.min(1),tri.max(1)


class Deposition(unittest.TestCase):
    def setUp(self):
        self.prev=np.array([bead(0,1,2,1),bead(8,1,10,1)])
        self.path=np.array([bead(0,1,10,1,3,.42,55)])
        self.gap=np.array([bead(4,0,4,2,4)])
        self.model={.2:self.prev,.4:self.path}
        self.src=dict(surface_mm=[5,1,.2],axis='Y',layer=2,span_mm=5.6,anchor_mm=[2,2])
    def test_span_from_previous_layer(self):
        s=unsupported([[0,1],[10,1]],self.prev,EMPTY)
        self.assertAlmostEqual(s['span_mm'],5.6)
        np.testing.assert_allclose(s['anchor_mm'],[2.2,2.2])
        self.assertFalse(s['support_overlap'])
        self.assertTrue(unsupported([[0,1],[10,1]],self.prev,self.gap)['support_overlap'])
    def test_interval_consistency(self):
        rng=np.random.default_rng(56)
        for i in range(15):
            rows=rng.normal(size=(9,7));rows[:,4]=.33
            query=rng.normal(size=(2,2))
            width=math.dist(*query)
            segments=intervals(query,rows)
            for f in np.linspace(.01,.99,19):
                p=query[0]+f*(query[1]-query[0])
                self.assertEqual(any(a<=f*width<=b for a,b in segments),nearest(rows,p)[0]<0)
    def test_owner_bridge_limits_and_direction(self):
        def test(c,support=None,top=.0):
            return dp.bridge(self.src,np.asarray,box(),self.model,support or {},.2,top,c)
        cfg=dict(bridge_max_mm=6.,anchor_mm=1.9)
        q=test(cfg)
        self.assertEqual(q['status'],'pass')
        self.assertEqual(q['path']['angle_deg'],0.)
        self.assertEqual(q['path']['line'],55)
        self.assertEqual(test({})['status'],'unknown')
        self.assertEqual(test(dict(cfg,anchor_mm=2.3))['status'],'warning')
        self.assertEqual(test(dict(cfg,bridge_max_mm=5.))['status'],'warning')
        self.assertEqual(test(cfg,{.2:self.gap})['status'],'unknown')
        self.assertIsNone(test(cfg,{.2:self.gap},None)['path']['support_overlap'])
        self.model[.4][:,5]=1
        self.assertEqual(test(cfg)['reason'],'other_extrusion_role')
    def test_lost_land(self):
        result=unsupported([[0,1],[10,1]],self.prev[:1],EMPTY)
        self.assertEqual(result['anchor_mm'][1],0.)
        self.assertAlmostEqual(result['span_mm'],7.8)
    def test_deposition_scope_is_strictest(self):
        plate=dict(materials=['ABS'],preset={'a':1})
        owner=dict(material='ABS',preset_sha256=digest(plate['preset']),anchor_mm=2,bridge_max_mm=10)
        c=dict(closure={'localcheck':dict(bridge_max_mm=8,anchor_mm=.9)},deposition=dict(profiles=[owner]))
        self.assertEqual(dp.settings(c,plate),dict(bridge_max_mm=8,anchor_mm=2))
        for other in (dict(plate,materials=['TPE']),dict(plate,preset={'a':2})):
            self.assertEqual(dp.settings(c,other),dict(bridge_max_mm=8,anchor_mm=.9))
        c['deposition']['tool_diameter_mm']=-1.
        with self.assertRaises(ValueError):dp.settings(c,plate)
    def test_probe_clearance(self):
        tri=box(z=1.,dz=.2)[0]
        margins=ray_margins(tri,[5.,1.,0.])
        self.assertEqual(margins['+Z'],0.)
        self.assertAlmostEqual(margins['-Z'],.8)
        self.assertAlmostEqual(margins['+X'],.8)
        self.assertTrue(all(x==0 for x in ray_margins(tri,[5.,1.,1.]).values()))
        rows=dp.removal({.2:self.gap},{.6:self.path},box(z=.5)[0],.2,.2,.1)
        self.assertTrue(rows['samples'][0]['tool_rays'])
        self.assertNotIn('+Z',rows['samples'][0]['tool_rays'])
        self.assertEqual(rows['status'],'unknown')
        wide=dp.removal({.2:self.gap},{.6:self.path},box(z=.5)[0],.2,.2,1.)
        self.assertEqual(wide['status'],'warning')
        lost=dp.removal({.2:self.gap},{.6:self.path},box(z=.5)[0],.2,None,1.)
        self.assertEqual(lost['status'],'unknown')
    def test_sections(self):
        walls=np.array([bead(0,.2,10,.2),bead(0,.6,10,.6)])
        span=[[6,0,.3],[6,2,.3]]
        q=dp.section('Y',span,np.asarray,box(),{.4:walls},.2)
        self.assertEqual(q['count'],2);self.assertAlmostEqual(q['model_width_mm'],.8)
        fail=dp.section('Y',span,np.asarray,box(),{.4:walls},.2,dict(min_paths=3,id='seal'))
        self.assertEqual(fail['status'],'blocked')
        miss=dp.section('Y',span,np.asarray,box(x=25),{.4:walls},.2)
        self.assertEqual(miss['status'],'unknown')
        z=dp.section('Z',[[5,1,.2],[5,1,.4]],np.asarray,box(),self.model,.2)
        self.assertEqual(z['count'],1)
    def test_ambiguous_placement(self):
        m=dict(bounds_mm=[[0,1,0],[10,1,.4]])
        self.assertIs(dp.match(self.model,[m],.4,.2),m)
        with self.assertRaises(ValueError):dp.match(self.model,[m,m],.4,.2)
        with self.assertRaises(ValueError):dp.match(self.model,[dict(bounds_mm=[[0,1,0],[6,1,.4]])],.4,.2)
    def test_rotation_and_translation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            # STL in rebased frame; CAD orientation frame translated by +[3,2,7].
            tri=box()[0]
            stl=root/'test.stl'
            stl.write_bytes(bytes(80)+len(tri).to_bytes(4,'little')+b''.join(
                bytes(12)+np.asarray(t,dtype='<f4').tobytes()+bytes(2)for t in tri))
            pose=np.eye(3).tolist()
            cad=root/'token.step';cad.write_bytes(b'fixture identity token')
            local=dict(bounds_mm=[[3,2,7.2],[13,4,7.4]],sha256=sha(cad),rotation=pose)
            part=dict(stock=False,file=cad.name,sha256=sha(cad),rotation=pose)
            member=dict(stl=dict(file=stl.name,sha256=sha(stl)),source_sha256=sha(cad),rotation=pose)
            mesh=dict(transform=[[0,1,0],[-1,0,0],[0,0,1],[22,10,0]],
                       triangles=len(tri),bounds_mm=[[20,10,.2],[22,20,.4]])
            rot,offset,_=dp.frame(local,part,member,mesh,root)
            np.testing.assert_allclose(np.array([8,3,7.3])@rot+offset,[21,15,.3])
            local['sha256']='stale'
            with self.assertRaises(ValueError):dp.frame(local,part,member,mesh,root)
    def test_arcs_and_ownership(self):
        trace=Trace()
        with self.assertRaises(ValueError):trace.add(None,.2,'Bridge',9,.4,1,1,4,1)
        trace.add('x',.2,'Outer wall',99,.4,1,0,-1,0,(-1,0,True))
        trace.add('x',.2,'Support',101,.4,0,0,0,1)
        _,m,s=next(trace.split())
        self.assertGreater(len(m[.2]),2)
        self.assertAlmostEqual(nearest(m[.2],np.array([0,1]))[0],-.2,delta=.01)
        self.assertEqual(s[.2][0,6],101)
    def test_partial_job_never_passes(self):
        q=dp.analyze(dict(deposition={},closure={'slicing':{'plates':[{'id':'unbound'}]}}),{})
        self.assertEqual(q['status'],'unknown')
        self.assertFalse(q['print_authorized']or q['physical_release'])
        self.assertEqual(q['findings'][0]['code'],'deposition.identity')
    def test_annular_recess_is_not_an_empty_bore(self):
        import build123d as bd
        from simplecam.print_features import scan_features
        solid=bd.Box(15,15,8)-bd.Pos(0,0,4)*(bd.Cylinder(5,6)-bd.Cylinder(2,7))
        features=scan_features(solid,-4,dict(min_bore_mm=11,first_layer_growth_mm=.2))
        self.assertEqual(len(features['bores']),1)
        self.assertEqual(features['bores'][0]['flags'],['occupied_axis'])
        self.assertIs(features['bores'][0]['center_solid'],True)
        through=scan_features(bd.Box(15,15,8)-bd.Cylinder(5,10),-4,{})
        self.assertIs(through['bores'][0]['center_solid'],False)
        tri=box()[0]
        self.assertTrue(dp.solid_at(tri,np.array([5.,1.,.3])))
        self.assertFalse(dp.solid_at(tri,np.array([5.,1.,1.])))
    def test_gcode_width_and_real_labels(self):
        from test_bambu import DATA
        from simplecam import bambu
        trace=Trace()
        machine=dict(model='Fake',nozzle_mm=.4,layer_mm=.2,build_mm=[10]*3)
        preset=dict(generator='BambuStudio 0.0',bed_type='SomeTestPlate',bed_c=50,nozzle_c=190,initial_layer_mm=.2)
        with self.assertRaises(ValueError):
            bambu.parse(DATA.encode(),machine,['PETG'],preset,trace=trace)
        witness=DATA.replace('; OBJECT_ID: 1','; OBJECT_ID: 1\n; LINE_WIDTH: 0.45')
        bambu.parse(witness.encode(),machine,['PETG'],preset,trace=trace)
        label,model,support=next(trace.split())
        self.assertEqual(label,'1')
        self.assertEqual(model[.2][0,4],.45)
        self.assertGreater(len(support[.3]),3)
