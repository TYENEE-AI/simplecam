"""Function surfaces, interrupted paths and assembly-state-specific clearances."""
from pathlib import Path
import sys
import tempfile
import unittest
import numpy as np
import build123d as bd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import localcheck,states,contacts,transmission
from simplecam.common import digest,sha
from simplecam.regions import _recover


class ShapeCase(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctx=dict(stage='check',parts={},root=Path(tmp.name))
    def shape(self,k,body):
        path=self.ctx['root']/(k+'.step')
        bd.export_step(body,path)
        p=dict(id=k,file=path.name,sha256=sha(path),rotation=np.eye(3).tolist(),matrix_mm=np.eye(4).tolist())
        self.ctx['parts'][k]=p
        return p


class Regions(ShapeCase):
    def scan(self,solid,width,offset=0):
        p=self.shape('part',solid)
        feat=dict(center=[offset,0,0],axis='Z',span='X',hole=False,mm=width)
        cfg=dict(layer_mm=.2,floor_screen_mm=.5,wall_screen_mm=.9,process='fdm')
        return localcheck.inspect(p,self.ctx['root'],cfg,6,features=[(dict(id='boss'),feat)])['regions'][0]
    def test_hollow(self):
        ring=bd.Cylinder(4,5)-bd.Cylinder(2,6)
        good=self.scan(ring,8)
        self.assertEqual('pass',good['status'])
        self.assertEqual(2,len(good['samples']))
        for s in good['samples']:
            self.assertEqual('hollow_exit',s['witness']['method'])
            self.assertEqual(8,s['witness']['neighbours'])
        self.assertEqual('unknown',self.scan(ring,8,.2)['status'])
        self.assertEqual('unknown',self.scan(ring,4)['status'])
    def test_nested(self):
        rings=(bd.Cylinder(4,5)-bd.Cylinder(2,6))+(bd.Cylinder(7,5)-bd.Cylinder(6,6))
        joined=rings+bd.Pos(0,0,-2)*bd.Cylinder(7,1)
        self.assertEqual('unknown',self.scan(joined,14)['status'])
        self.assertEqual('unknown',self.scan(joined,8)['status'])
    def test_shared_edge(self):
        def trace(p,d):
            start=[(2,'in',k)for k in ([1,2] if not d[1] else [1] if d[1]<0 else [2])]
            return False,start+[(6,'out',3)]
        ray=(np.zeros(3),np.eye(3)[0],np.eye(3)[2],True,[2])
        r=_recover(*ray,trace)
        self.assertEqual([1,2],r['witness']['faces'])
        for events in ([(2,'in',1),(2,'out',2)],[(2,'in',1),(2,'in',2),(4,'out',6)],
                       [(2,None,2),(4,'out',6)]):
            self.assertIsNone(_recover(*ray,lambda *args:(False,events)))
        self.assertIsNone(_recover(*ray,lambda p,d:(True,trace(p,d)[1])))
        self.assertIsNone(_recover(*ray,lambda p,d:trace(p,d) if p[2]==0 else (False,[])))


def move(k,start):
    return dict(ids=[k],method='rigid'if any(start)else 'base',waypoints_mm={k:[start,[0,0,0]]})


class Service(ShapeCase):
    def setUp(self):
        super().setUp()
        self.shape('base',bd.Pos(0,0,-3)*bd.Box(5,5,1))
        self.shape('pin',bd.Box(2,2,2))
        self.shape('cover',bd.Pos(0,0,3)*bd.Box(5,5,1))
        self.spec=dict(id='rebuild',part='pin',remove_first=['cover'])
        self.case=dict(assembly=dict(moves=[move('base',[0,0,0]),move('pin',[0,0,12]),
                                            move('cover',[0,0,12])]),dfma=dict(states=[self.spec]))
    def replay(self):
        doc=states.analyze(self.case,self.ctx)
        digest(doc)
        self.assertFalse(doc['physical_release'])
        return doc['checks'][0]
    def test_installed_set(self):
        c=self.replay()
        self.assertEqual('pass',c['withdrawal_status'])
        self.assertEqual('unknown',c['status'])
        self.assertEqual('pass',c['phases']['insert']['status'])
        self.assertEqual(['base'],c['phases']['withdraw']['installed'])
        self.spec['remove_first']=[]
        c=self.replay()
        self.assertEqual('blocked',c['withdrawal_status'])
        self.assertEqual('cover',c['phases']['withdraw']['hits'][0]['parts'][1])
    def test_bad_sequence(self):
        self.spec['remove_first']=['cover','cover']
        self.assertEqual('blocked',self.replay()['status'])
        self.spec['remove_first']=['pin']
        self.assertEqual('blocked',self.replay()['status'])
    def test_planning_does_not_borrow_step(self):
        self.ctx['stage']='plan'
        c=self.replay()
        self.assertEqual('unknown',c['withdrawal_status'])
        self.assertEqual('unknown',c['phases']['release']['status'])
    def test_retained_cover(self):
        self.case['assembly']['links']=[dict(id='bolted',kind='thread',bolt='base',parts=['base','cover'])]
        c=self.replay()
        self.assertEqual('blocked',c['phases']['release']['status'])
        self.assertEqual('unknown',c['phases']['withdraw']['status'])
    def test_stop_midway_obstruction(self):
        stop=self.spec['stop']=dict(part='cover',moving_mm=[0,0,1],fixed_mm=[0,0,2.5],min_mm=1.,max_mm=1.6)
        s=self.replay()['phases']['seat']['stop']
        self.assertEqual('pass',s['status'],s)
        stop['max_mm']=1.4
        self.assertEqual('blocked',self.replay()['phases']['seat']['stop']['status'])
        stop['max_mm']=1.6
        stop['fixed_mm']=[0,1,2.5]
        self.assertEqual('unknown',self.replay()['phases']['seat']['stop']['status'])
        stop['fixed_mm']=[0,0,2.5]
        self.shape('shoulder',bd.Pos(.8,0,1.8)*bd.Box(.1,1,.2))
        self.case['assembly']['moves'].append(move('shoulder',[8,0,0]))
        r=self.replay()['phases']['seat']['stop']
        self.assertEqual('blocked',r['status'])
        self.assertEqual('shoulder',r['hits'][0]['parts'][1])
    def test_no_working_pair_exemption(self):
        km=dict(id='stroke',parts=['pin'])
        pairs=[dict(parts=['pin',k],members=['pin',k],classification=v,residual_mm=-.01)
               for k,v in [('base','bounded'),('cover','nominal_intersection')]]
        m=dict(id='stroke',input_sha256=digest(km),parts=['pin'],pairs=pairs)
        meshes={k:{'sha256':p['sha256']}for k,p in self.ctx['parts'].items()}
        self.ctx['results']=dict(travel=dict(motions=[m],meshes=meshes),kinematics=dict(motions=[km]))
        r=states._motion(self.case,self.ctx,'pin','stroke',dict(pair=['pin','base']),dict(id='F'),None)
        self.assertEqual('blocked',r['status'])
        self.assertTrue(r['functional_pair_bound'])
    def test_physical_first_contacts(self):
        def profile(d,t,h):
            return bd.Cylinder(d/2,h)&bd.Box(t,12,h)
        self.shape('hub',bd.Cylinder(6,4)-profile(6.6,4.4,6))
        self.shape('shaft',profile(6,4,8))
        link=dict(hub='hub',shaft='shaft::pin',motion='roll',diameter_fit='D',flat_fit='F')
        case=dict(fits=[dict(id=k,values_mm=v)for k,v in [('D',[6.6,6]),('F',[4.4,4])]])
        section=dict(status='pass',method='double_flat_prismatic_band',origin_mm=[0,0,4],
                     axis=[0,0,1],flat_normal=[1,0,0],shaft_span_mm=[-8,0],hub_span_mm=[-6,-2],
                     worst_overlap_mm=4,sources={k:self.ctx['parts'][k]['sha256']for k in ('hub','shaft')})
        row=dict(link=link,section=section,nominal=transmission.double_flat(6,4,4.4))
        proof=contacts.working_flats(case,self.ctx,row)
        self.assertEqual(4,len(proof['first_contacts']))
        self.assertFalse(proof['whole_pair_exempt'])
        section['flat_normal']=[0,1,0]
        with self.assertRaises(ValueError):contacts.working_flats(case,self.ctx,row)


if __name__=='__main__':unittest.main()
