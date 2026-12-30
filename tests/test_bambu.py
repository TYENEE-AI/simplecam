"""Small fabricated Bambu-style data exercises the reader, never sent to a printer."""
import unittest,sys,math,io
from pathlib import Path
from zipfile import ZipFile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import bambu_components,gcode_readback

DATA="""; HEADER_BLOCK_START
; BambuStudio 0.0
; model printing time: 8m 0s; total estimated time: 12m 22s
; total layer number: 3
; total filament weight [g] : 2.30
; CONFIG_BLOCK_START
; layer_height = 0.2
; printer_model = Bambu Lab Fake
; nozzle_diameter = 0.4
; filament_type = PETG
; curr_bed_type = SomeTestPlate
; nozzle_temperature = 190
; bed_temperature = 50
; CONFIG_BLOCK_END
; EXECUTABLE_BLOCK_START
G1 X-500 Y-200 E1
M140 S50
M109 S190
; MACHINE_START_GCODE_END
G90
G21
M83
; CHANGE_LAYER
; Z_HEIGHT: 0.2
; OBJECT_ID: 1
G1 X5 Y5 Z.2
; FEATURE: Outer wall
G1 X6 Y5 E1
; CHANGE_LAYER
; Z_HEIGHT: 0.3
; FEATURE: Support
G1 X8 Y5 Z.3
G3 X4 Y5 I-2 J0 E.5
; CHANGE_LAYER
; Z_HEIGHT: 0.4
; FEATURE: Top surface
G1 Z.4
G1 X6 Y5 E1
; FEATURE: Custom
; filament end gcode
G1 X-100 E1
; EXECUTABLE_BLOCK_END
"""

def run(code=DATA,build=(10,10,10)):
    return gcode_readback.paths(code.encode(),dict(model='Fake',nozzle_mm=.4,layer_mm=.2,build_mm=list(build)),
                   ['PETG'],dict(generator='BambuStudio 0.0',bed_type='SomeTestPlate',bed_c=50,nozzle_c=190,initial_layer_mm=.2))

class Native(unittest.TestCase):
    def test_print_regions_only(self):
        q=run()
        self.assertEqual(q['first_targets'],{'bed_c':50,'nozzle_c':190})
        self.assertEqual([q['layers'],q['model_layers'],q['support_layers']],[3,2,1])
        self.assertEqual(q['first_layer']['segments'],1)
        self.assertEqual(q['bounds_mm'],[[4.,5.,.2],[8.,7.,.4]])
        self.assertEqual(q['objects']['1']['segments'],2)
        self.assertFalse(q['unverified'] or q['out_of_bed'] or any(q['issues'].values()))
        self.assertEqual(q['seconds'],742)

    def test_interior_of_arc_outside(self):
        q=run(build=(10,6,10))
        self.assertTrue(q['out_of_bed'])
        q=run(DATA.replace('G3','G2'))
        self.assertEqual(q['bounds_mm'][0][1],3)
        with self.assertRaises(ValueError):run(DATA.replace('I-2','I-2.3'))

    def test_drift(self):
        self.assertIn('target bed_c',run(DATA.replace('M140 S50','M140 S40'))['issues']['mismatch'])
        self.assertIn('printer_model',run(DATA.replace('Bambu Lab Fake','Bambu Lab Unknown'))['issues']['mismatch'])
        self.assertIn('variable model layer height',run(DATA.replace('FEATURE: Support','FEATURE: Bridge'))['unverified'])
        self.assertIn('unsupported command T1',run(DATA.replace('G90','T1\nG90'))['unverified'])

    def test_partial_headers_and_conditions(self):
        with self.assertRaises(ValueError):run(DATA.replace('; MACHINE_START_GCODE_END',''))
        with self.assertRaises(ValueError):run(DATA.replace('; FEATURE: Custom',''))
        self.assertIn('conditional motion',run(DATA.replace('G1 X6 Y5 E1','M622 J1\nG1 X6 Y5 E1\nM623'))['unverified'])

    def test_component_movement(self):
        body='<object id="1"><mesh><vertices>'+''.join('<vertex x="%s" y="%s" z="%s"/>'%q
             for q in [(0,0,0),(1,0,0),(0,1,0),(0,0,1)])+'</vertices><triangles>'+''.join(
             '<triangle v1="%s" v2="%s" v3="%s"/>'%q for q in [(0,1,2),(1,2,3),(0,2,3),(0,1,3)])+'</triangles></mesh></object>'
        def doc(b,tx=0):
            return ('<model xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06">'
                    '<resources>'+b+'</resources><build><item objectid="1" transform="1 0 0 0 1 0 0 0 1 %d 0 0"/></build></model>'%tx).encode()
        def test(delta):
            a=io.BytesIO()
            with ZipFile(a,'w')as z:
                z.writestr('3D/3dmodel.model',doc('<object id="1"><components><component p:path="/3D/Objects/v.model" objectid="1"/></components></object>',delta))
                z.writestr('3D/Objects/v.model',doc(body))
            return bambu_components.check(doc(body),a.getvalue())['max_vertex_error_mm']
        self.assertEqual(test(0),0)
        self.assertEqual(test(1),1)

    def test_inset_recovery(self):
        src=[dict(code='a',bounds_mm=[[3,3,0],[8,10,1]]),dict(code='b',bounds_mm=[[3,17,0],[8,20,1]])]
        b=[dict(name='One',bbox=[3,0,8,10]),dict(name='Two',bbox=[3,17,8,20])]
        shifts=bambu_components.suggest_shifts(src,b,dict(a='One',b='Two'),[30,30,30],2)
        self.assertEqual(shifts['a'],[0.,2.5])
        self.assertEqual(shifts['b'],[0.,1.5])
        with self.assertRaises(ValueError):
            bambu_components.suggest_shifts(src,b,dict(a='One',b='Two'),[30,21,30],2)
