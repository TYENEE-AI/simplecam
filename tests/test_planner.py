"""Mechanism-independent route cases. All dimensions in mm."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"skills/simplecam/scripts"))
from simplecam.planner import plan
from simplecam.assembly import sequence, layout_digest, report_digest
from simplecam.common import sha, key_by_id
from simplecam.geometry import sweep

I=[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]
Z=[0,0,0]


def block(i,x=0,y=0,z=0,d=(1,1,1),stock=False):
    return dict(id=i,stock=stock,geometry="box",
                aabb_mm=[[x,y,z],[x+d[0],y+d[1],z+d[2]]])


def op(i,method="rigid",**more):
    return dict(ids=[i],method=method,**more)


def search(parts,asm=None,root=None,**cfg):
    items=key_by_id(parts)
    spec={"parts":parts,"assembly":asm or {},"codesign":{"planning":cfg}}
    original=deepcopy(spec)
    out=plan(spec,dict(root=root or Path.cwd(),parts=items))
    assert original==spec
    json.dumps(out,allow_nan=False)
    if out["moves"]:
        steps=list(sequence(out["moves"],items))
        if out["verified_geometry"]:
            for n,k,m,prior in steps:
                assert not sweep(items,m["waypoints_mm"],prior,root,inserting=True,
                                 subassembly=bool(m.get("prep")))
    return out


class Planning(unittest.TestCase):
    def setUp(self):
        self.parts=[block("fixture",0,0,-2,stock=True),block("bar",0,0,3),block("slug")]
        self.limit={"base":"fixture","allowed":{"slug":["+Z"]}}

    def test_discovered_order_and_reindexed_precedence(self):
        r=search(self.parts,detours=False,**self.limit)
        self.assertEqual([v["ids"][0]for v in r["moves"]],["fixture","slug","bar"])
        self.assertTrue(r["stats"]["reordered"])
        self.assertEqual(r["blockers"][0]["parts"],["slug","bar"])
        self.assertEqual(r["status"],"pass")
        asm=dict(moves=[op("fixture","base"),op("bar"),op("slug")],precedes=[[3,2]])
        r=search(self.parts,asm,**self.limit)
        self.assertEqual(r["precedes"],[[2,3]])
        self.assertTrue(r["verified_geometry"])

    def test_turn_after_constrained_order(self):
        r=search(self.parts,before=[["bar","slug"]],**self.limit)
        self.assertEqual(r["stats"]["detours"],1)
        self.assertEqual(len(r["moves"][-1]["waypoints_mm"]["slug"]),3)
        self.assertEqual(r["status"],"pass")

    def test_order_cycle_and_incomplete_search(self):
        r=search(self.parts,before=[["bar","slug"],["slug","bar"]],**self.limit)
        self.assertEqual(r["status"],"blocked")
        self.assertFalse(r["moves"])
        r=search(self.parts,max_states=1,**self.limit)
        self.assertEqual(r["status"],"unknown")
        self.assertFalse(r["moves"])
        self.assertEqual(r["findings"][0]["code"],"planner.budget")

    def test_choose_different_direction_for_wrong_waypoints(self):
        asm=dict(moves=[op("fixture","base"),op("bar"),op("slug",waypoints_mm={"slug":[[0,0,8],Z]})],
                 precedes=[[2,3]])
        r=search(self.parts,asm)
        self.assertEqual(r["status"],"pass")
        self.assertEqual(r["stats"]["detours"],0)
        self.assertNotEqual(r["moves"][-1]["waypoints_mm"]["slug"][0][:2],[0,0])

    def test_captive_and_unverified_clearance(self):
        cage=[block("slider")]
        for i,axis in enumerate("xyz"):
            for direction in (-1,1):
                v=[-3,-3,-3]
                v[i]=2 if direction>0 else -2
                size=[7,7,7]
                size[i]=1
                cage.append(block(str(direction)+axis,*v,d=size))
        c=search(cage,before=[[v["id"],"slider"]for v in cage[1:]],detours=True)
        self.assertFalse(c["moves"])
        self.assertTrue(c["blockers"])
        self.assertFalse(c["physical_release"])
        del self.parts[1]["geometry"]
        r=search(self.parts,before=[["bar","slug"]],detours=False,**self.limit)
        self.assertEqual(r["status"],"unknown")
        self.assertFalse(r["moves"])

    def test_synchronized_crossing_and_preassembly(self):
        p=[block("frame",0,0,-4),block("upper",0,0,2),block("lower")]
        asm=dict(moves=[op("frame","base"),dict(ids=["upper","lower"],method="rigid",
             waypoints_mm={"upper":[[0,0,-10],Z],"lower":[[0,0,10],Z]})])
        r=search(p,asm)
        self.assertTrue(r["moves"])
        self.assertTrue(r["blockers"])
        asm["moves"][1].update(prep=[op("lower","base"),op("upper")])
        del asm["moves"][1]["waypoints_mm"]
        r=search(p,asm)
        self.assertEqual(r["stats"]["actions"],4)
        self.assertEqual(r["moves"][1]["waypoints_mm"]["upper"],r["moves"][1]["waypoints_mm"]["lower"])

    def test_terminal_overlap_and_changed_id(self):
        r=search([block("base",stock=True),block("bracket",x=.25)],base="base")
        self.assertEqual(r["status"],"blocked")
        self.assertEqual(r["findings"][0]["code"],"planner.final")
        self.assertFalse(r["moves"])
        self.assertTrue(all(h["editable"]==["bracket"] for h in r["blockers"]))
        renamed=[dict(p,id="unit"+str(i)) for i,p in enumerate(self.parts)]
        r=search(renamed,base="unit0",allowed={"unit2":["+Z"]},detours=False)
        self.assertEqual([x["ids"][0]for x in r["moves"]],["unit0","unit2","unit1"])

    def test_snap_and_misdeclared_stock(self):
        for mode in ("snap","stock"):
            asm=dict(moves=[op("fixture","base"),op("bar",mode),op("slug")])
            r=search(self.parts,asm)
            self.assertFalse(r["moves"])
            self.assertEqual(r["status"],"unknown")
        self.parts[1]["stock"]=True
        r=search(self.parts,asm)
        self.assertTrue(r["moves"])
        self.assertEqual(r["status"],"unknown")

    @unittest.skipUnless(importlib.util.find_spec("build123d"),"optional STEP runtime")
    def test_real_step_tunnel_and_stale_evidence(self):
        import build123d as bd
        with tempfile.TemporaryDirectory() as td:
            p=[]
            for key,shape in [("wall",bd.Box(10,10,1)-bd.Cylinder(1,3)),("pin",bd.Cylinder(.8,4))]:
                fn=Path(td)/(key+".step")
                bd.export_step(shape,fn)
                p.append(dict(id=key,file=fn.name,stock=False,sha256=sha(fn),matrix_mm=I))
            cfg={"base":"wall","directions":["+Z"]}
            r=search(p,root=td,**cfg)
            self.assertEqual(r["status"],"pass")
            proof=dict(moves=r["moves"],sha256={v["id"]:v["sha256"]for v in p},
                layout_sha256=layout_digest(p),checks=1,contacts=[],issues=[],driver_checks=[],
                group_checks=[dict(step=i,fixture_step=None,moving=1,installed=i-1,
                 rigid_equal_velocity_pairs=0,opposed_velocity_sweeps=0,tool_envelopes=[],
                 untested_internal_stock_assembly=False)for i in (1,2)])
            proof["report_sha256"]=report_digest(proof)
            spec=dict(moves=r["moves"],evidence=proof)
            fresh=search(p,spec,root=td,policy="certified",clearance_mm=5,**cfg)
            self.assertEqual(fresh["stats"]["generated"],1)
            p[1]["matrix_mm"]=[[1,0,0,1],*I[1:]]
            self.assertFalse(search(p,spec,root=td,policy="certified",**cfg)["moves"])


if __name__=="__main__":
    unittest.main()
