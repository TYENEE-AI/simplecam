"""Independent metrology tests. Files exist only in temporary directories."""
import json,tempfile,unittest,sys
from pathlib import Path
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import gauges
from simplecam.common import save,read,digest,sha

class Coupons(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        dims=[dict(id=str(i)+a,index=i,part='g',kind='pin',axis='Z',direction=a,nominal_mm=d,review_mm=.6)
              for i,d in enumerate([6,8])for a in 'XY']
        dims.append(dict(id='span',part='g',kind='pin_pitch',axis='X',direction='X',
                         ends=['0X','1X'],nominal_mm=23.,review_mm=.8))
        prof=dict(model='example',plate='plate',nozzle_mm=.6,layer_mm=.24,process='fdm',
                  material='resin-test',preset_sha256=digest('preset'),slice_sha256=digest('slice'))
        self.k=gauges.seal(dict(schema='simplecam.gauges/1',units='mm',id='pin-set',
            specimens=['1','2','3'],profiles={'test':prof},measures=dims,tests=[
             dict(id='small',series='test',clearance_mm=.15),dict(id='large',series='test',clearance_mm=.35)]))
        self.f=dict(schema='simplecam.measurements/1',kit_sha256=self.k['kit_sha256'],state='complete',
            origin='observed',profile='test',device_id='test-only',lot='A',conditioning='indoor',
            resolution_mm=.01,instrument_uncertainty_mm=.03,run_id='record1',instrument='gauge',
            cooled=True,zeroed=True,as_printed=True,same_process=True,inside_checked=True,
            slice_sha256=prof['slice_sha256'],samples=[
               dict(id=k,mm={'0X':6.04,'0Y':5.98,'1X':8.02,'1Y':8.02,'span':30.14},
                    fits={'small':'tight','large':'smooth'}) for k in self.k['specimens']])
    def add(self):
        save(self.root/'kit.json',self.k);save(self.root/'form.json',self.f)
        return gauges.publish(self.root/'kit.json',self.root/'form.json',self.root)
    def test_dimension_pitch_uncertainty(self):
        values=gauges.analyze(self.k,self.f)
        self.assertFalse(values['physical_release'])
        self.assertEqual(values['bands'][0]['observed_bound_mm'],.07)
        pitch=values['bands'][-1]
        self.assertEqual(pitch['bias_mm'],.11)
        self.assertEqual(pitch['observed_bound_mm'],.17)
        self.assertEqual(values['warnings'],[])
    def test_no_smooth_or_order(self):
        self.f['samples'][1]['fits']={'small':'loose','large':'blocked'}
        flags=gauges.analyze(self.k,self.f)['warnings']
        self.assertTrue({'fit_order','no_smooth_fit','no_common_smooth_fit'}<={z['code']for z in flags})
        for s in self.f['samples']:s['fits']={'small':'blocked','large':'blocked'}
        result=gauges.analyze(self.k,self.f)
        self.assertTrue(all(x['review']and not x['all_smooth']for x in result['fit_results']))
    def test_specimen_identity_and_dimensions(self):
        for values in [self.f['samples'][:2],self.f['samples'][:2]+self.f['samples'][:1]]:
            with self.assertRaises(ValueError):gauges.analyze(self.k,dict(self.f,samples=values))
        for v in [None,True,'6.0',0,-1.,6.123,5.,float('nan')]:
            self.f['samples'][0]['mm']['0X']=v
            with self.assertRaises(ValueError):gauges.analyze(self.k,self.f)
    def test_wrong_process_or_tool(self):
        for patch in [dict(instrument_uncertainty_mm=.001),dict(resolution_mm=0),dict(cooled=False),
                    dict(same_process=1),dict(lot='  '),dict(state='draft'),dict(slice_sha256='d'*64)]:
            with self.assertRaises(ValueError):gauges.analyze(self.k,dict(self.f,**patch))
        self.k['measures'][0]['nominal_mm']=6.01
        with self.assertRaises(ValueError):gauges.analyze(self.k,self.f)
    def test_no_simulation_import(self):
        self.f['origin']='simulation'
        with self.assertRaisesRegex(ValueError,'simulations'):self.add()
        self.assertEqual(gauges.inventory(self.root)['groups'],[])
    def test_immutable_dedup_and_recompute(self):
        a=self.add()
        self.assertEqual(a,self.add())
        self.f['samples'][0]['mm']['0X']=6.16
        with self.assertRaisesRegex(ValueError,'run id'):self.add()
        self.f['run_id']='record2';self.add()
        i=gauges.inventory(self.root)['groups']
        self.assertEqual(len(i),1)
        self.assertEqual(i[0]['specimens'],6)
        self.assertEqual(i[0]['observed_bounds_mm']['0X'],.19)
        self.f.update(run_id='record3',lot='B')
        self.add()
        self.assertEqual(len(gauges.inventory(self.root)['groups']),2)
        p=Path(a['record']['file'])
        doc=read(p);doc['result']['bands'][0]['observed_bound_mm']=0;save(p,doc)
        with self.assertRaises(ValueError):gauges.inventory(self.root)
    def test_duplicate_fields(self):
        src=self.root/'malformed.json';src.write_text('{"id":1,"id":2}',encoding='utf8')
        with self.assertRaises(ValueError):gauges.clean_read(src)
    def test_immutable_layout(self):
        c=deepcopy(self.k)
        c['measures'][-1]['ends']=['1X','1X']
        with self.assertRaises(ValueError):gauges.seal(c)
        del self.f['samples'][2]['mm']['span']
        with self.assertRaises(ValueError):gauges.analyze(self.k,self.f)
