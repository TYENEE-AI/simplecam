"""Regression cases for repeated parts, near-rigid imports and wrong assembly order."""
import importlib.util
from pathlib import Path
import sys, tempfile, unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"skills/simplecam/scripts"))
from simplecam.common import save, sha
from simplecam.geometry import axial, step_shape, sweep
from simplecam.delivery import prepare
from simplecam.sections import probe
from simplecam.manufacture import inspect

I=[[1,0,0],[0,1,0],[0,0,1]]
M=[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]


class Transfer(unittest.TestCase):
    def test_shared_definition_requires_binding_and_equal_process(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            (root/"a.step").write_text("sample",encoding="utf-8")
            p=dict(id="a",file="a.step",sha256=sha(root/"a.step"),material="PETG",rotation=I,stock=False)
            cfg=dict(nozzle_mm=.4,layer_mm=.2,build_mm=[256]*3)
            binding=dict(cfg,source_sha256=p["sha256"],material="PETG",rotation=I)
            raw=dict(path="a",status="ok",summary="fixture",ok=True,findings=[],measurements=dict(
                process="printing",technology="fdm",build_volume=dict(bbox_mm=[3]*3,volume_mm=[256]*3),
                rules=dict(context=dict(nozzle=.4,material="PETG",layer_height=.2))))
            path=root/"result.json"
            save(path,dict(binding=binding,raw=raw))
            q=dict(p,id="b",dfm=dict(binding,file=path.name,definition_id="a",sha256=sha(path)))
            ctx=dict(root=root,profile=dict(cfg,process="fdm"),parts={"a":p,"b":q})
            def status():
                return inspect(q,ctx)[0][0]["status"]
            self.assertEqual(status(),"pass")
            p["rotation"]=[[1,0,0],[0,-1,0],[0,0,-1]]
            self.assertEqual(status(),"unknown")
            p["rotation"]=I
            save(path,dict(raw=raw))
            q["dfm"]["sha256"]=sha(path)
            self.assertEqual(status(),"unknown")

    def test_stock_block_does_not_authorize_system(self):
        parts={"frame":dict(stock=False,dfm={"ok":True}),"pack":dict(stock=True)}
        case=dict(assembly=dict(moves=[dict(ids=[p],method="rigid") for p in ("frame","pack")]))
        report=dict(parts=parts,questions=dict(insert=dict(status="blocked")),feedback=[],changes={},
            findings=[dict(question="insert",target="@step.2",code="path.collision",status="blocked")])
        result=prepare(case,report,Path.cwd())
        self.assertFalse(result["hold"])
        self.assertEqual(result["stage"],"redesign")
        self.assertTrue(result["assembly_preview_only"])
        self.assertTrue(result["steps"][1]["preview_only"])
        self.assertFalse(result["print_authorized"])


@unittest.skipUnless(importlib.util.find_spec("build123d"),"optional STEP runtime")
class Steps(unittest.TestCase):
    def setUp(self):
        import build123d as bd
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.parts={}
        for id,s in {"pin":bd.Cylinder(1,10),"base":bd.Box(20,20,2)-bd.Cylinder(2,4)}.items():
            fn=self.root/(id+".step")
            bd.export_step(s,fn)
            self.parts[id]=dict(id=id,file=fn.name,sha256=sha(fn),matrix_mm=M,stock=False)

    def test_rounded_frame_but_no_scale_or_mirror(self):
        p=self.parts["pin"]
        p["matrix_mm"]=[[1+3e-10,0,0,0],*M[1:]]
        self.assertAlmostEqual(step_shape(p,self.root).volume,31.415926536,places=5)
        for s in [1.001,-1]:
            p["matrix_mm"]=[[s,0,0,0],*M[1:]]
            with self.assertRaises(ValueError):
                step_shape(p,self.root)

    def test_open_channel_and_midway_block(self):
        a,b=(step_shape(self.parts[i],self.root) for i in ("pin","base"))
        self.assertEqual(axial(a,b,[0,0,-20],[0,0,20])[0],"pass")
        self.assertEqual(axial(a,b,[4,0,-20],[4,0,20])[0],"blocked")
        self.assertEqual(sweep(self.parts,{"pin":[[0,0,-20],[0,0,20]]},["base"],self.root),[])

    def test_section_remains_bound_to_id_and_geometry(self):
        f=[dict(part=p,axis="Z",span="X",center=[0,0,0],hole=p=="base",mm=d) for p,d in [("base",4),("pin",2)]]
        op=dict(id="F",parts=["base","pin"],features=f,model="pair",values_mm=[4,2])
        def status():
            return next(probe(dict(fits=[op]),dict(parts=self.parts,root=self.root)))["status"]
        self.assertEqual(status(),"pass")
        f[0]["center"]=[.2,0,0]
        self.assertEqual(status(),"blocked")
        f[0]["part"]="pin"
        self.assertEqual(status(),"unknown")

if __name__=="__main__":
    unittest.main()
