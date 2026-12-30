"""Generic pre-CAD examples, no product identifiers or CAD engine needed."""
from pathlib import Path
import sys,unittest,tempfile,json,subprocess
from copy import deepcopy
S=Path(__file__).resolve().parents[1]/'skills/simplecam'
sys.path.insert(0,str(S/'scripts'))
from simplecam import dfam,intent,review
from simplecam.common import read,save,key_by_id
from simplecam.manufacture import rotation

class Concepts(unittest.TestCase):
    def setUp(self):
        self.s=read(S/'assets/concept.json')
        self.a,self.b=self.s['functions']
        self.j=self.s['interfaces'][0]
        self.ids=dict(foot='A',guide='B')
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
    def bank(self):return dfam.explore(self.s)
    def bind(self):
        doc=dfam.decide(self.s,self.ids)
        h=dfam.handoff(doc)
        parts=[dict(id=self.ids[o['members'][0]],role='component',material='PETG',rotation=o['rotation'],
                    matrix_mm=[[int(i==j)for i in range(4)]for j in range(4)],stock=False,
                    bounds_mm=o['bounds_mm'],aabb_mm=h['Genovate']['cells_mm'][self.ids[o['members'][0]]])
               for o in doc['selection']['groups']]
        return dict(schema='simplecam.case/1',machine=self.s['machine'],project=self.s['project'],intent=self.s['intent'],
                    preserve=self.s['preserve'],revision='first',parts=parts,design=dict(origin='owner'),dfam=doc,
                    brief=h['brief'],assembly=dict(moves=h['SolidCraft']['moves'],links=[
                    dict(id='joint',parts=['A','B'],kind='seat',engagement_mm=2,min_engagement_mm=1)]))
    def test_directions(self):
        r=self.bank()
        self.assertEqual(r,self.bank())
        self.assertEqual({x['reason']for x in r['eliminated']},{'tool_diameter','service'})
        for o in r['options']:
            self.assertEqual(o['methods'],{'joint':'connector'})
            for g in o['groups']:
                self.assertTrue(rotation(g['rotation']))
                self.assertEqual(g['up'][1],{'foot':'Z','guide':'X'}[g['members'][0]])
    def test_split_conflict_even_if_integrable(self):
        self.j['service']=False
        r=self.bank()
        self.assertTrue(all(o['cost']['pieces']==2 for o in r['options']))
        self.assertIn('critical_axis',r['reasons'])
        self.b['features'][0]['axis']='Z'
        self.assertEqual(self.bank()['options'][0]['cost']['pieces'],1)
        with self.assertRaises(ValueError):dfam.decide(self.s,self.ids)
        self.assertEqual(len(dfam.decide(self.s,dict(foot='A',guide='A'))['selection']['steps']),1)
    def test_stock_motion_immutable(self):
        self.a.pop('features');self.a.update(stock_sha256='0'*64)
        self.j.update(service=False,require='integral')
        self.assertEqual(self.bank()['status'],'no_candidate')
        self.assertIn('locked_stock',[x['reason']for x in self.bank()['eliminated']])
        self.a.pop('stock_sha256');self.j.update(moving=True)
        self.assertIn('relative_motion',[x['reason']for x in self.bank()['eliminated']])
    def test_active_axis_and_relief(self):
        roof=dict(id='rib',axis='Z',down='-Z',kind='roof',functional=False,loaded=False,relief=True,access=False)
        self.a.update(up=['+Z'],features=[roof])
        self.assertEqual(self.bank()['options'][0]['cost']['edits'],1)
        roof['functional']=True
        self.assertEqual(self.bank()['status'],'no_candidate')
        roof.update(access=True,clearance_mm=[[3,0,8],[10,5,16]])
        self.assertEqual(self.bank()['options'][0]['cost']['support_sites'],1)
        self.a['features'].append(dict(id='load',kind='load',axis='Z',max_abs_z=.25))
        self.assertEqual(self.bank()['status'],'no_candidate')
    def test_build_envelope_and_protected_zone(self):
        self.a['box_mm'][1][0]=400
        self.assertIn('envelope',self.bank()['reasons'])
        self.a.update(solid=True,box_mm=[[0,-1,0],[35,22,9]])
        self.assertEqual(self.bank()['status'],'no_candidate')
        self.a['solid']=False
        self.assertIn('foot/reserve/service',self.bank()['options'][0]['pending'])
    def test_search_path_and_recovery(self):
        self.a.update(solid=True);self.b.update(solid=True,entry=['-Z'])
        self.assertIn('insertion_collision',self.bank()['reasons'])
        self.b.update(entry=['-Z','+X'])
        self.assertEqual(self.bank()['options'][0]['steps'][1]['entry'],'+X')
        self.s['before']=[['guide','foot']]
        self.assertEqual(self.bank()['status'],'no_candidate')
    def test_order_search(self):
        self.s['functions'].append(dict(id='cap',role='cover',material='PETG',solid=True,box_mm=[[0,0,28],[35,22,33]],up=['+Z']))
        self.s['interfaces'].append(dict(id='close',pair=['foot','cap'],moving=False,service=True,methods=['connector']))
        self.b.update(solid=True)
        self.assertEqual([t['members'] for t in self.bank()['options'][0]['steps']],[['foot'],['guide'],['cap']])
        self.s['before']=[['cap','guide']]
        self.assertEqual(self.bank()['status'],'no_candidate')
    def test_tool_after_neighbor(self):
        self.test_order_search()
        self.b.update(entry=['+X']);self.j.update(methods=['screw'],access_mm=8,tool_mm=[[3,0,27],[7,5,52]])
        self.assertIn('tool_blocked',self.bank()['reasons'])
        self.s['before']=[]
        self.assertTrue(self.bank()['front'])
    def test_budget_and_reproducibility(self):
        self.j.update(access_mm=8)
        self.s['budget']=2
        r=self.bank()
        self.assertEqual(r['coverage'],'bounded')
        self.assertEqual(len({o['methods']['joint']for o in r['options']}),2)
        self.assertFalse(r['physical_release'])
    def test_reject_stale_input(self):
        good=self.bind()
        self.assertFalse([x for x in intent.preflight(good)['findings']if x['status']=='blocked'])
        for path,value in [(('dfam','spec','intent'),'new'),(('brief','sequence'),'sealed first'),
            (('parts',0,'rotation'),[[0,0,1],[0,1,0],[-1,0,0]]),(('machine','model'),'other'),
            (('assembly','links',0,'kind'),'adhesive'),(('assembly','moves',1,'waypoints_mm','B',0),[0,0,-80])]:
            case=deepcopy(good);p=case
            for k in path[:-1]:p=p[k]
            p[path[-1]]=value
            self.assertTrue(any(x['status']=='blocked' and x['code'].startswith('dfam.') for x in intent.preflight(case)['findings']),path)
    def test_declared_area_is_enforced(self):
        for wrong in [dict(display_only=True),dict(aabb_mm=[[4,-10,10],[11,-2,12]]),dict(bounds_mm=[100]*3)]:
            c=self.bind();c['parts'][1].update(wrong)
            self.assertTrue(any(x['status']=='blocked' for x in dfam.assess(c,dict(parts=key_by_id(c['parts'])))))
        c=self.bind()
        c['assembly']['moves'][1]['waypoints_mm']['B'].insert(1,[0,0,-12])
        self.assertIn('dfam.entry',[r['code']for r in intent.preflight(c)['findings']])
        c=self.bind();p=c['parts'][0];p['matrix_mm'][0][0]=2;p['rotation'][0][0]=2
        self.assertTrue(any(x['status']=='blocked' for x in dfam.assess(c,dict(parts=key_by_id(c['parts'])))))
    def test_contract_and_component_evidence(self):
        import build123d as bd
        from simplecam.common import sha
        c=self.bind()
        links=c['assembly']['links']
        links[0]['serviceable']=False
        links.append(dict(id='extra',kind='adhesive',parts=['A','B']))
        ctx=dict(parts=key_by_id(c['parts']),root=self.root)
        self.assertTrue({'dfam.bond','dfam.function'}<={x['code']for x in dfam.assess(c,ctx)})
        links.pop();links[0]['serviceable']=True
        for p in c['parts']:
            lo,hi=p['aabb_mm']
            body=bd.Box(*(h-l for l,h in zip(lo,hi)),align=(bd.Align.MIN,)*3).moved(bd.Location(tuple(lo)))
            f=self.root/(p['id']+'.step');bd.export_step(body,f);p.update(file=f.name,sha256=sha(f))
        ctx['stage']='check'
        self.assertFalse([r for r in dfam.assess(c,ctx) if r['status']=='blocked'])
        ctx['parts']['A']['matrix_mm'][1][3]=-3
        self.assertIn('dfam.envelope',{x['code']for x in dfam.assess(c,ctx)})
    def test_return_to_topology(self):
        self.j.update(methods=['connector','screw'],access_mm=10)
        self.a['up']=['+Z'];self.b['up']=['+X']
        c=self.bind()
        c['issues']=[dict(question='retain',code='test.hold',status='blocked',target='B',detail='service access',action='change joint')]
        f=self.root/'case.json'
        save(f,c)
        review.evaluate(f,self.root/'review','plan')
        result=dfam.respond(c,self.root/'review')
        self.assertEqual(result['action'],'new_branch')
        self.assertEqual(result['option']['methods']['joint'],'screw')
        self.assertIn('slicing',result['invalidate'])
        revised=dfam.decide(self.s,self.ids,result['option']['id'],history=result['history'],reason='original joint failed')
        self.assertNotEqual(revised['decision_sha256'],c['dfam']['decision_sha256'])
        c['revision']='foreign'
        with self.assertRaises(ValueError):dfam.respond(c,self.root/'review')
    def test_cli(self):
        source=S/'assets/concept.json'
        save(self.root/'ids.json',self.ids)
        for cmd,args in [('concept',[]),('decide',['--bindings',str(self.root/'ids.json')])]:
            proc=subprocess.run([sys.executable,'-B',str(S/'scripts/simplecam_cli.py'),cmd,str(source),'--out',str(self.root/cmd),*args],capture_output=True)
            self.assertEqual(proc.returncode,0,proc.stdout)
        self.assertFalse(read(self.root/'decide'/'handoff.json')['physical_release'])
    def test_unknown_port_rejected(self):
        self.j['pair'][1]='missing'
        with self.assertRaises(ValueError):self.bank()
if __name__=='__main__':unittest.main()
