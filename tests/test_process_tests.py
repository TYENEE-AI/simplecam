"""Synthetic process observations, isolated in disposable test folders."""
from pathlib import Path
from copy import deepcopy
import argparse,sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam.common import digest,read,save,sha
from simplecam.process_tests import apply,analyze,register,dispatch
from simplecam.process_orders import seal,templates,FAMILIES
from simplecam.process_records import evaluate,verify,inventory,publish

class ProcessTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.d=Path(temp.name)
        self.scope=dict(model='test',process='fdm',device_id='unit',material='test',lot='batch',
            conditioning='dry',plate='PEI',preset_sha256=digest('example'),support=False,
            environment='22 C',nozzle_mm=.4,layer_mm=.2,nozzle_c=230,bed_c=60,flow_ratio=.95,fan_pct=80,speed_mm_s=40)
        self.machine={k:self.scope[k] for k in ('model','device_id','nozzle_mm','layer_mm')}
        self.part=dict(id='beam',stock=False,material='test',lot='batch',conditioning='dry',
            process_scope_sha256=digest(self.scope),planned_plate='PEI',planned_preset_sha256=digest('example'),support=False)
        self.ctx=dict(parts={'beam':self.part},root=self.d,profile=dict(wall_screen_mm=.8))
        self.data={
            'bridge':(16,.2,dict(sag_mm=.16),.18),
            'overhang':(37,.2,dict(deviation_mm=.16),.18),
            'foot':(6,.2,dict(first_x_mm=5.84,middle_x_mm=6.,first_y_mm=5.92,middle_y_mm=6.02),.1),
            'horizontal_bore':(6,.2,dict(across_mm=5.94,vertical_mm=5.88),.14),
            'wall':(1,.8,dict(thinnest_mm=.96),.94),
            'snap_cycle':(500,.2,dict(set_mm=.11,completed_cycles=500),.13)}
        for file in ('example.step','sample.gcode','part.step','mesh.stl','plate.3mf'):
            (self.d/file).write_text('fixture-'+file,encoding='utf8')
        self.inputs=[self.d/name for name in ('order.json','receipt.json','obs.json')]

    def ref(self,file):
        return dict(file=file,sha256=sha(self.d/file))

    def fixture(self,f='bridge'):
        x,limit,values,_=self.data[f]
        request=dict(scope=self.scope,family=f,levels=[x],axis_deg=0,acceptance={FAMILIES[f]['limit']:limit})
        order=seal(request)
        receipt,form=templates(order)
        receipt.update(owner='test',slice=self.ref('sample.gcode'),geometry_verified=True,
                       recipe_verified=True,paths_verified=True)
        for i,r in enumerate(receipt['samples']):
            r.update(step=self.ref('example.step'),object_id=str(i),plate_xy_mm=[50*i,0])
        form.update(origin='simulation',receipt_sha256=digest(receipt),run_id='run-1',instrument='fixture',
                    uncertainty_mm=.02,resolution_mm=.01,same_process=True,as_printed=True,cooled=True,zeroed=True)
        for s in form['samples']:s.update(defect=False,readings=deepcopy(values))
        return order,receipt,form

    def write(self,order,receipt,form):
        for p,doc in zip(self.inputs,(order,receipt,form)):save(p,doc)
        return publish(*self.inputs,self.d)

    def test_family_evaluation_and_failure(self):
        for f in FAMILIES:
            with self.subTest(family=f):
                o,r,h=self.fixture(f)
                result=evaluate(o,r,h)
                self.assertTrue(result['levels'][0]['accepted'])
                self.assertFalse(result['physical_release'])
                self.assertEqual(result['levels'][0]['bound_mm'],self.data[f][-1])
                first=h['samples'][0]
                first.update(defect=True,reason='cracked')
                first['readings']={k:(12 if k=='completed_cycles'else None)for k in first['readings']}
                self.assertFalse(evaluate(o,r,h)['levels'][0]['accepted'])
        o,r,h=self.fixture('snap_cycle')
        h['samples'][1]['readings']['completed_cycles']=40
        self.assertFalse(evaluate(o,r,h)['levels'][0]['accepted'])

    def test_scope_and_binding(self):
        o,r,h=self.fixture()
        with self.assertRaises(ValueError):self.write(o,r,h)
        h['origin']='observed'
        a=self.write(o,r,h)
        self.assertEqual(a,self.write(o,r,h))
        h['samples'][0]['readings']['sag_mm']=.25
        with self.assertRaises(ValueError):self.write(o,r,h)
        h['run_id']='run-2'
        self.write(o,r,h)
        inv=inventory(self.d)
        self.assertEqual(inv['groups'][0]['specimens'],6)
        self.assertEqual(inv['groups'][0]['bound_mm'],.27)
        target=dict(id='job',part='beam',part_sha256=digest(self.part),owner='fixture',feature='roof',request=o['request'])
        case=dict(machine=self.machine,process_tests=dict(library='.',inventory_sha256=inv['inventory_sha256'],targets=[target]))
        result=apply(case,self.ctx)
        self.assertEqual(result['bindings'][0]['status'],'warning')
        self.assertEqual(analyze(case,self.ctx)['findings'],result['findings'])
        target['request']=dict(o['request'],axis_deg=90)
        self.assertEqual(apply(case,self.ctx)['bindings'][0]['status'],'unknown')
        self.assertEqual(len(analyze(case,self.ctx)['requests']),1)
        target['request']=dict(o['request'],levels=[14])
        self.assertEqual(apply(case,self.ctx)['bindings'][0]['status'],'unknown')
        for k,v in [('speed_mm_s',35),('fan_pct',50),('conditioning','wet'),('device_id','other'),('lot','next')]:
            target['request']=dict(o['request'],scope=dict(self.scope,**{k:v}))
            with self.assertRaises(ValueError):apply(case,self.ctx)
        target['request']=o['request']
        self.part['stock']=True;target['part_sha256']=digest(self.part)
        with self.assertRaises(ValueError):apply(case,self.ctx)
        self.part['stock']=False;target['part_sha256']=digest(self.part)
        h['run_id']='run-3';self.write(o,r,h)
        with self.assertRaises(ValueError):apply(case,self.ctx)
        file=Path(a['file']);doc=read(file);doc['result']['origin']='simulation';save(file,doc)
        with self.assertRaises(ValueError):inventory(self.d)

    def test_production_binding_requires_matching_source_and_inputs(self):
        preset=dict(bed_type='PEI',support=False)
        self.scope['preset_sha256']=digest(preset)
        o,r,h=self.fixture('foot')
        h['origin']='observed'
        self.write(o,r,h)
        self.part.update(self.ref('part.step'),rotation=[[1,0,0],[0,1,0],[0,0,1]],process_scope_sha256=digest(self.scope))
        member=dict(id='beam',source_sha256=self.part['sha256'],rotation=self.part['rotation'],stl=self.ref('mesh.stl'))
        plate=dict(id='p',materials=['test'],parts=[member],preset=preset,input=self.ref('plate.3mf'),slice=self.ref('sample.gcode'))
        target=dict(id='job',part='beam',feature='hole',part_sha256=digest(self.part),owner='fixture',
                    request=o['request'],plate_sha256=digest(plate))
        case=dict(machine=self.machine,closure=dict(slicing=dict(plates=[plate])),
                  process_tests=dict(library='.',inventory_sha256=inventory(self.d)['inventory_sha256'],targets=[target]))
        record=apply(case,self.ctx)['bindings'][0]
        self.assertEqual(record['status'],'pass')
        self.assertAlmostEqual(record['screening_bore_mm'],5.8)
        (self.d/'part.step').write_text('changed',encoding='utf8')
        with self.assertRaises(ValueError):apply(case,self.ctx)

    def test_automatic_requests(self):
        part=self.part
        part['wall_mm']=.66
        case=dict(machine=self.machine,assembly=dict(links=[dict(id='clip',kind='snap',parts=['beam'],cycles=200)]))
        self.ctx.update(
            results=dict(localcheck=dict(parts=[dict(id='beam',features=dict(bores=[
                dict(horizontal=True,axis=[1,0,0],diameter_mm=3.,length_mm=4.),
                dict(horizontal=False,bed_entry=True,diameter_mm=4.)]))])),
            findings=[dict(code='printing.overhang_angle',target='beam',feature=dict(value=36,location='f1'))],
            deposition=dict(plates=[dict(id='test',parts=[dict(id='beam',bridges=[
                dict(path=dict(kind='Bridge',line=10,angle_deg=45.,span_mm=13.4,anchor_mm=[2,2],support_overlap=False))])])]))
        result=analyze(case,self.ctx)
        self.assertEqual({s['family']for s in result['requests']},set(FAMILIES))
        for q in result['requests']:
            self.assertTrue(q['missing'])
            with self.assertRaises((ValueError,KeyError)):seal(q['request'])

    def test_cli_and_refusal(self):
        cli=argparse.ArgumentParser()
        register(cli.add_subparsers(required=True))
        def run(*args):
            return dispatch(cli.parse_args([str(t)for t in args]))
        o,r,h=self.fixture('wall')
        save(self.d/'input.json',o['request'])
        p=run('process-plan',self.d/'input.json','--out',self.d/'pack')
        self.assertEqual(p['specimens'],3)
        save(self.inputs[1],r)
        run('process-bind',p['file'],self.inputs[1],'--out',self.d/'form.json')
        self.assertEqual(read(self.d/'form.json')['receipt_sha256'],h['receipt_sha256'])
        h['origin']='observed';save(self.inputs[2],h)
        run('process-record',p['file'],self.inputs[1],self.inputs[2],'--library',self.d)
        self.assertEqual(len(run('process-library','--library',self.d)['groups']),1)
        (self.d/'example.step').write_text('modified',encoding='utf8')
        with self.assertRaises(ValueError):run('process-record',p['file'],self.inputs[1],self.inputs[2],'--library',self.d)

    def test_invalid_claims(self):
        o,r,h=self.fixture()
        for patch in [dict(levels=[0]),dict(repeat=2),dict(scope=dict(self.scope,support=True)),dict(axis_deg=360),
                      dict(acceptance={}),dict(levels=[3,3]),dict(scope=dict(self.scope,fan_pct=130))]:
            with self.assertRaises(ValueError):seal(dict(o['request'],**patch))
        for patch in [dict(zeroed=False),dict(samples=h['samples'][:2]),dict(receipt_sha256='0'*64),
                      dict(resolution_mm=.5)]:
            with self.assertRaises(ValueError):evaluate(o,r,dict(h,**patch))
        h['samples'][0]['readings']['sag_mm']=.123
        with self.assertRaises(ValueError):evaluate(o,r,h)
        r['samples'][0]['plate_xy_mm']=[50,0]
        with self.assertRaises(ValueError):verify(o,r)
        o['tests'][0]['level']=10
        with self.assertRaises(ValueError):verify(o,r)

    def test_review_reports_and_frontloads_the_same_local_warning(self):
        from simplecam.intent import preflight
        from simplecam.review import evaluate as review
        o,r,h=self.fixture('horizontal_bore')
        h['origin']='observed'
        h['samples'][1]['readings']['vertical_mm']=5.64
        self.write(o,r,h)
        inv=inventory(self.d)
        target=dict(id='t1',part='beam',feature='bore/0',part_sha256=digest(self.part),
                    owner='test owner',request=o['request'])
        machine=dict(self.machine,build_mm=[120,100,80])
        case=dict(schema='simplecam.case/1',project='lab',revision='v1',intent='test bore',
                  machine=machine,parts=[self.part],process_tests=dict(library=str(self.d),
                  inventory_sha256=inv['inventory_sha256'],targets=[target]))
        save(self.d/'case.json',case)
        before=preflight(case)
        result=review(self.d/'case.json',self.d/'plan','plan')
        link=result['manufacturing']['process_tests']
        path=self.d/'plan'/link['file']
        self.assertEqual(link['sha256'],sha(path))
        self.assertEqual(read(path),before['process_tests'])
        self.assertEqual(read(path)['bindings'][0]['status'],'warning')
        self.assertAlmostEqual(read(path)['bindings'][0]['screening_bore_mm'],5.62)
        self.assertEqual(sum(t['code']=='process_test.horizontal_bore' for t in result['findings']),1)

    def test_ring_and_legacy(self):
        case=dict(machine=self.machine)
        def bore(face,n=4.):return dict(faces=[face],diameter_mm=n,axis=[1,0,0],length_mm=5.,horizontal=True)
        bores=[bore(1),dict(bore(2),bed_entry=True,horizontal=False,center_solid=True),
               dict(bore(3),center_solid=True)]
        self.ctx['results']=dict(localcheck=dict(parts=[dict(id='beam',features=dict(bores=bores))]))
        self.ctx['deposition']=dict(plates=[dict(parts=[dict(id='beam',
            features=[dict(kind='bore',faces=[1],reason='design_center_solid')])])])
        self.assertFalse(analyze(case,self.ctx)['requests'])
        bores.append(bore(4))
        self.part.pop('material')
        req=analyze(case,self.ctx)['requests'][0]
        self.assertEqual([v['feature']for v in req['sources']],['bore/3'])
        self.assertIn('material',req['missing'])
        self.part.pop('stock')
        self.assertFalse(analyze(case,self.ctx)['requests'])

    def test_same_step_reused_for_different_shapes(self):
        o,r,h=self.fixture()
        order=seal(dict(o['request'],levels=[16,10]))
        r['order_sha256']=order['order_sha256']
        for i,k in enumerate(order['tests'][1]['samples']):
            r['samples'].append(dict(r['samples'][i],id=k,object_id=k,plate_xy_mm=[50*i,45],
                geometry_sha256=order['tests'][1]['geometry_sha256']))
        with self.assertRaisesRegex(ValueError,'different coupon geometry'):verify(order,r)
