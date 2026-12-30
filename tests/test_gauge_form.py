"""A second machine, ladder length and layout, independent of any product history."""
from pathlib import Path
import sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam.gauge_form import pair_kit,prepare
from simplecam.gauges import render,seal
from simplecam.common import read,save,sha,digest

class GaugeForm(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work=Path(tmp.name)
        for s in ['example.3mf','example.gcode']:(self.work/s).write_bytes(s.encode())
        self.profiles={'one':dict(model='Example',material='ABS',plate='PEI',nozzle_mm=.6,layer_mm=.24,
            grams=42,seconds=1200,support=False,process='fdm',preset_sha256=digest('example'),
            project='example.3mf',sliced='example.gcode',project_sha256=sha(self.work/'example.3mf'),
            slice_sha256=sha(self.work/'example.gcode'))}
        parts=[]
        for i in range(1,4):
            for k,ds,x,y in [('A',[6.6]*2,0,0),('B',[6]*2,21,0),('C',[7.2,7.4,7.6],0,60),('D',[7],42,0)]:
                pin=k in 'BD'
                parts.append(dict(group=i,type=k,origin_mm=[x+(i-1)*70,y,0],
                    size_mm=[56,15,4]if k=='C'else[15,54 if k!='D'else 26,12 if pin else 4],
                    pin_height_mm=8 if pin else 0,thickness_mm=4,corner_mm=2,dot_diameter_mm=2,
                    feature='pin'if pin else 'hole',diameters_mm=ds,
                    dots_mm=[[3,4+j*3]if k=='C'else[4+j*3,3]for j in range(i)],
                    centers_mm=[[14+13*j,7]if k=='C'else[7,12+32*j]for j in range(len(ds))]))
        self.layout=dict(units='mm',bed_mm=[230,180],parts=parts)
    def test_kit_and_page(self):
        k=pair_kit(self.layout,self.profiles,hole=1,kit_id='other')
        self.assertEqual([m['nominal_mm'] for m in k['measures']if m['id']=='C1X'],[7.2])
        self.assertEqual([m['nominal_mm'] for m in k['measures']if m.get('ends')],[32,32])
        self.assertEqual(len(k['tests']),4)
        page=self.work/'index.html'
        render(k,page)
        self.assertIn(k['kit_sha256'],page.read_text(encoding='utf8'))
        k['measures'][0]['nominal_mm']=3.
        with self.assertRaises(ValueError):render(seal(k),page)
    def test_wrong_version(self):
        a,b=self.work/'layout.json',self.work/'profiles.json'
        save(a,self.layout);save(b,self.profiles)
        r=prepare(a,b,self.work)
        self.assertEqual(read(r['file']),pair_kit(self.layout,self.profiles))
        (self.work/'example.gcode').write_bytes(b'other')
        with self.assertRaises(ValueError):prepare(a,b,self.work)
    def test_mixed_groups_or_order(self):
        with self.assertRaises(ValueError):pair_kit(self.layout,self.profiles,hole=4)
        self.layout['parts'][1]['diameters_mm'][0]=6.1
        with self.assertRaises(ValueError):pair_kit(self.layout,self.profiles)
        self.layout['parts'][1]['diameters_mm'][0]=6
        for p in self.layout['parts']:
            if p['type']=='C':p['diameters_mm'].reverse()
        with self.assertRaises(ValueError):pair_kit(self.layout,self.profiles)
