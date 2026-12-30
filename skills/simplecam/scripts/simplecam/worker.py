"""Single, isolated Text-to-CAD invocation. No server startup, installation or print dispatch."""
import json
import sys
from importlib.metadata import version
from dataclasses import asdict


def run(request):
    import build123d as bd
    import cad.build123d as cad
    from OCP.gp import gp_Trsf
    s=bd.import_step(request["file"])
    t=gp_Trsf()
    t.SetValues(*(v for row in request["rotation"] for v in [*row,0.0]))
    shape=s.moved(bd.Location(t))
    shape.label=request["id"]
    result=cad.dfm(shape, process="printing", technology="fdm",
                   material=request["material"].lower(), layer_height=request["layer_mm"],
                   build_volume=request["build_mm"], nozzle=request["nozzle_mm"],
                   **({"candidates": True} if request.get("rank_orientations") is True else {}))
    return {"engine":"cad.build123d.dfm "+version("cad"),"raw":asdict(result)}


if __name__ == "__main__":
    payload=json.loads(sys.stdin.buffer.read().decode("utf8"))
    print(json.dumps(run(payload),ensure_ascii=True,allow_nan=False,default=str))
