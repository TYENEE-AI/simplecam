"""Synthetic unit fixtures, including observed-mode protocol tests. Never publish as measurements."""
import sys,tempfile,unittest
from pathlib import Path
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import gauges,learning,coordination
from simplecam.common import digest,read,save,sha

def fixture(root,mode='matched_lot',auto=True,feel='smooth'):
    preset=digest(dict(bed_type='test-surface'))
    profile=dict(model='bench-only',material='test-polymer',process='fdm',plate='test-surface',
        nozzle_mm=.5,layer_mm=.25,preset_sha256=preset,slice_sha256='a'*64)
    pair=[('plate','bore',7.),('pin','pin',6.5)]
    dims=[dict(id=k+d,part=k,index=0,kind=kind,axis='Z',direction=d,nominal_mm=mm,review_mm=1.)
          for k,kind,mm in pair for d in 'XY']
    kit=gauges.seal(dict(schema='simplecam.gauges/1',units='mm',id='synthetic',profiles={'m':profile},
        specimens=['a','b','c'],measures=dims,tests=[dict(id='fit',series='pair',clearance_mm=.5,
        receiver='plate',probe='pin',index=0),dict(id='alt',series='pair',clearance_mm=.6)]))
    form=dict(schema='simplecam.measurements/1',kit_sha256=kit['kit_sha256'],state='complete',
        origin='simulation' if mode=='simulation' else 'observed',profile='m',slice_sha256=profile['slice_sha256'],
        device_id='synthetic-unit',lot='synthetic-A',conditioning='dry',run_id='test-only',
        resolution_mm=.01,instrument='test-calliper',instrument_uncertainty_mm=.01,cooled=True,zeroed=True,
        as_printed=True,same_process=True,inside_checked=True,
        samples=[dict(id=k,mm=dict(plateX=6.83+i*.01,plateY=6.86+i*.01,pinX=6.45,pinY=6.45),
                 fits=dict(fit=feel,alt='smooth'))for i,k in enumerate(kit['specimens'])])
    data=gauges.record(kit,form)
    save(root/'run.json',data)
    parts=[dict(id=k,stock=False,material=profile['material'],lot=form['lot'],conditioning='dry',
        rotation=[[1,0,0],[0,1,0],[0,0,1]],planned_preset_sha256=preset,planned_plate=profile['plate'])
        for k,_,_ in pair]
    ops=[dict(id=f'f{i}',model='pair',kind='locate',values_mm=[7.,6.5],parts=['plate','pin'],min_mm=.05,max_mm=.95,
          features=[dict(part=k,hole=(kind=='bore'),center=[i*20,0,0],mm=mm,span='X',axis='Z')
          for k,kind,mm in pair])for i in (1,2)]
    links=[dict(fit=f['id'],part=k,kind=kind,nominal_mm=mm,axis='Z',profile='round',eligible=True,
            preset_sha256=preset)for f in ops for k,kind,mm in pair]
    machine={k:profile[k] for k in ('model','plate','preset_sha256','nozzle_mm','layer_mm')}
    machine.update(device_id=form['device_id'],tolerances=dict(printed=.08,stock=.05,offset=.03))
    c=dict(project='synthetic',revision='1',intent='synthetic',parts=parts,fits=ops,machine=machine,
        metrology=dict(owner='fixture',mode=mode,records=[dict(file='run.json',sha256=sha(root/'run.json'))],
                       scope_sha256=data['result']['scope_sha256'],targets=links),
        dfma=dict(learning=dict(targets=[dict(fit='f1',target_mm=.50),dict(fit='f2',target_mm=.54)])))
    return coordination.bind(c,[dict(part='plate',name='D',auto=auto,owner='SolidCraft',complete=True,
        limits_mm=[6.6,7.4],uses=[dict(fit=f['id'],datum='A',feature='face'+f['id'],surface='round')for f in ops])])


class Learning(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.c=fixture(self.root)

    def inspect(self,c=None,**kw):
        return learning.analyze(c or self.c,dict(root=self.root),**kw)

    def test_inverse(self):
        before=deepcopy(self.c)
        r=self.inspect()
        self.assertEqual(self.c,before)
        self.assertEqual(r['status'],'warning',r['findings'])
        p=r['pairs']['f1']
        self.assertEqual(p['receiver']['signed_mm'],[-.18,-.11])
        self.assertEqual(p['receiver']['n'],6)
        self.assertEqual(p['receiver']['bias_mm'],-.145)
        self.assertEqual(p['signed_gap_error_mm'],[-.14,-.05])
        self.assertEqual(p['inverse_mm'],7.095)
        row=r['proposals'][0]
        self.assertEqual(row['mode'],'candidate')
        self.assertEqual(row['new_mm'],7.115)
        self.assertAlmostEqual(row['low'],6.87)
        self.assertAlmostEqual(row['high'],7.19)
        self.assertFalse(r['physical_release'] or r['compensation_applied'])
        self.assertEqual(row['proposal_sha256'],digest({k:v for k,v in row.items() if k!='proposal_sha256'}))

    def test_adapt(self):
        from simplecam import adapt
        prior=deepcopy(self.c)
        job=adapt.prepare(self.c,self.root,source='learning')
        self.assertEqual(job['status'],'rebuild')
        self.assertEqual(self.c,prior)
        candidate=job['candidate']
        self.assertNotIn('metrology',candidate)
        self.assertEqual(candidate['machine']['tolerances'],prior['machine']['tolerances'])
        self.assertEqual(candidate['design']['revision_basis']['parent'],digest(prior))
        self.assertEqual([f['values_mm'] for f in candidate['fits']],[[7.115,6.5]]*2)
        self.assertEqual(self.inspect(candidate)['proposals'],[])
        for mode in ('simulation','process_scenario'):
            refused=adapt.prepare(fixture(self.root,mode),self.root,source='learning')
            self.assertIsNone(refused['candidate'])

    def test_permission_and_simulation(self):
        for mode,auto,expected in [('matched_lot',False,'requires_approval'),('simulation',True,'scenario'),
                                   ('process_scenario',True,'scenario')]:
            row=self.inspect(fixture(self.root,mode,auto))['proposals'][0]
            self.assertEqual(row['mode'],expected)
            self.assertIsNone(row['new_mm'])
        c=fixture(self.root)
        cfg=c['dfma'].pop('learning')
        shadow=self.inspect(c,settings=cfg)
        self.assertEqual(digest(c),shadow['case_sha256'])
        self.assertTrue(shadow['shadow'])
        self.assertIsNone(shadow['proposals'][0]['new_mm'])

    def test_missing_and_shared(self):
        self.c['dfma']['learning']['targets'].pop()
        self.assertEqual(self.inspect()['proposals'][0]['missing'],['f2'])
        self.c.pop('metrology')
        self.assertEqual(self.inspect()['proposals'],[])

    def test_intersection(self):
        self.c['fits'][0]['max_mm']=.68
        p=self.inspect()['proposals'][0]
        self.assertAlmostEqual(p['new_mm'],6.92)
        self.c['fits'][1]['min_mm']=.3
        r=self.inspect()
        self.assertEqual(r['proposals'][0]['mode'],'blocked')
        self.assertIsNone(r['proposals'][0]['new_mm'])

    def test_tamper(self):
        data=read(self.root/'run.json')
        data['result']['bands'][0]['readings'][0]['delta_mm']=0
        save(self.root/'run.json',data)
        self.assertEqual(self.inspect()['status'],'blocked')
        self.c['metrology']['records'][0]['sha256']=sha(self.root/'run.json')
        self.assertEqual(self.inspect()['status'],'blocked')

    def test_stale(self):
        for k,v in [('lot','B'),('material','not-test-polymer'),('planned_preset_sha256','x'),
                    ('rotation',[[1,0,0],[0,0,1],[0,-1,0]])]:
            c=deepcopy(self.c)
            c['parts'][0][k]=v
            self.assertEqual(self.inspect(c)['status'],'blocked',k)
        self.c['metrology']['targets'].pop()
        self.assertEqual(self.inspect()['proposals'][0]['mode'],'incomplete')

    def test_non_smooth_ladder(self):
        r=self.inspect(fixture(self.root,feel='tight'))
        self.assertEqual(r['sources'][0]['warnings'],[])
        self.assertTrue(r['pairs']['f1']['coupon_conflicts'])
        self.assertEqual(r['proposals'][0]['mode'],'requires_approval')

    def trial(self,outcome):
        self.c.pop('metrology')
        for p in self.c['parts']:
            f=self.root/(p['id']+'.step')
            f.write_bytes(p['id'].encode())
            p.update(file=f.name,sha256=sha(f))
        scope=learning.trial_scope(self.c,'f1')['scope_sha256']
        t=dict(schema='simplecam.fit-trial/1',scope_sha256=scope,origin='observed',run_id='test',
               operator='fixture',observed_at='2026-03-03',specimen='T1',fit='f1',outcome=outcome)
        save(self.root/'trial.json',t)
        self.c['learning_trials']=[dict(file='trial.json',sha256=sha(self.root/'trial.json'))]

    def test_trial_binding(self):
        self.trial('smooth')
        self.assertIn('f1',self.inspect()['trials'])
        self.assertEqual(self.inspect()['proposals'],[])
        for path,field,value in [('machine','preset_sha256','f'*64),('fits','min_mm',.1),
                                 ('parts','lot','other')]:
            c=deepcopy(self.c)
            obj=c[path] if path=='machine' else c[path][0]
            obj[field]=value
            self.assertEqual(self.inspect(c)['status'],'blocked')
        (self.root/'pin.step').write_bytes(b'new')
        self.assertEqual(self.inspect()['status'],'blocked')

    def test_trial_disagreement(self):
        self.trial('blocked')
        self.assertEqual(self.inspect()['status'],'blocked')
        self.c['learning_trials']*=2
        self.assertTrue(any(f['code']=='learning.evidence' for f in self.inspect()['findings']))

    def test_built_trial(self):
        # Synthetic reference bytes only. This tests provenance and revocation, not CAD or slicing.
        from simplecam import adapt
        def ref(name):
            path=self.root/name
            path.write_bytes(name.encode())
            return dict(file=name,sha256=sha(path))
        c=self.c
        items=[]
        for p in c['parts']:
            p.update(ref(p['id']+'.step'),matrix_mm=[x+[0] for x in p['rotation']]+[[0,0,0,1]])
            items.append(dict(id=p['id'],source_sha256=p['sha256'],rotation=p['rotation'],stl=ref(p['id']+'.stl')))
        for f in c['fits']:f['source_hashes']={p['id']:p['sha256']for p in c['parts']}
        plate=dict(id='bed',materials=['test-polymer'],parts=items,preset=dict(bed_type='test-surface'),
                   input=ref('plate.3mf'),slice=ref('output.gcode.3mf'))
        c['closure']=dict(slicing=dict(plates=[plate]))
        for t in c['metrology']['targets']:
            member=next(x for x in items if x['id']==t['part'])
            t.update(plate='bed',step_sha256=member['source_sha256'],
                     stl_sha256=member['stl']['sha256'],slice_sha256=plate['slice']['sha256'])
        def bind(outcome):
            scope=learning.trial_scope(c,'f1')['scope_sha256']
            record=dict(schema='simplecam.fit-trial/1',scope_sha256=scope,origin='observed',run_id='test',
                        operator='fixture',observed_at='2026-03-03',specimen='T1',fit='f1',outcome=outcome)
            save(self.root/'trial.json',record)
            c['learning_trials']=[dict(file='trial.json',sha256=sha(self.root/'trial.json'))]
            for t in c['metrology']['targets']:
                t.update(case_sha256=digest({k:v for k,v in c.items() if k!='metrology'}))
        bind('tight')
        self.assertEqual(self.inspect()['proposals'][0]['reasons'],['trial_conflict'])
        bind('smooth')
        r=learning.analyze(c,dict(stage='check',root=self.root))
        self.assertEqual(r['proposals'][0]['mode'],'candidate')
        job=adapt.prepare(c,self.root,source='learning')
        self.assertEqual(job['status'],'rebuild')
        self.assertNotIn('learning_trials',job['candidate'])
        (self.root/'output.gcode.3mf').write_bytes(b'new slice')
        self.assertEqual(self.inspect()['status'],'blocked')

if __name__=='__main__':unittest.main()
