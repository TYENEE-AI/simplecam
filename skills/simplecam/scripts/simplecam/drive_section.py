"""Full-depth STEP witnesses for a co-rotating, straight double-flat socket."""
import math
from pathlib import Path

from .common import key_by_id, number, require
from .geometry import step_shape, sub, sweep, vec, volume
from .joint_features import axis, cross, dot, ports_for, radial

BAND = .008       # radial STEP modelling envelope, mm, not a process tolerance
EPS = 1e-6
VMIN = 1e-6       # unresolved Boolean volume, mm³


class Mismatch(ValueError):
    pass


def check(condition, reason):
    if not condition:
        raise Mismatch(reason)


def _dimensions(case, parts, link, p, o, u, n):
    table = key_by_id(case["fits"])
    dims = []
    for key, span, size in (("diameter_fit", cross(u, n), p["diameter_mm"]),
                            ("flat_fit", n, p["across_flats_mm"])):
        f = table[link[key]]
        ids = [link["hub"], p["part"]]
        require(f.get("model") == "pair" and f["parts"] == ids and len(f["features"]) == 2,
                "expected opening/pin pair")
        values = f["values_mm"]
        require(len(values) == 2 and all(number(x) and x > 0 for x in values),
                "invalid section dimensions")
        for feature, pid, size_mm, hole in zip(f["features"], ids, values, [True, False]):
            require(feature["part"] == pid and feature["hole"] is hole and
                    feature["mm"] == size_mm and vec(feature["center"]), "feature binding")
            if "source_hashes" in f:
                require(f["source_hashes"][pid] == parts[pid]["sha256"], "stale section source")
            check(math.hypot(*cross(u, axis(feature["axis"]))) < EPS and
                  math.hypot(*cross(span, axis(feature["span"]))) < EPS, "axis or flat phase mismatch")
            check(radial(feature["center"], o, u) < EPS, "off-axis section")
        check(abs(values[1]-size) < EPS, "shaft/port dimensions disagree")
        dims.append(values)
    return list(zip(*dims))


def _span(shape, o, u, n, flat):
    """Locate both named opening faces. Their span is only a hypothesis until volume checks."""
    import build123d as bd
    sides = {1: [], -1: []}
    for face in shape.faces():
        if face.geom_type != bd.GeomType.PLANE:
            continue
        pos = sub(tuple(face.center()), o)
        k = dot(pos, n)
        if abs(abs(k)-flat/2) > BAND or abs(dot(pos, cross(u, n))) > BAND:
            continue
        side = 1 if k > 0 else -1
        if side * dot(tuple(face.normal_at()), n) < -.999999:
            sides[side].extend(dot(sub(tuple(v.center()), o), u) for v in face.vertices())
    check(all(sides.values()), "opposed opening flats not found in STEP at declared size and phase")
    lo, hi = min(map(min, sides.values())), max(map(max, sides.values()))
    require(hi-lo > EPS, "empty socket interval")
    return lo, hi


def _probes(shape, origin, u, normal, span, size, opening, bore=0):
    import build123d as bd
    lo, hi = span
    d, f = size
    require(0 <= bore < f-4*BAND and f < d, "invalid double-flat dimensions")
    start = bd.Vector(origin) + bd.Vector(u)*lo
    plane = bd.Plane(origin=start, x_dir=normal, z_dir=u)

    def outline(delta):
        a, r = f/2+delta, d/2+delta
        b = math.sqrt(r*r-a*a)
        x, y = bd.Vector(normal), bd.Vector(cross(u, normal))
        p, q, s, t = (start+x*i+y*j for i, j in ((a,b),(-a,b),(-a,-b),(a,-b)))
        return bd.Wire([bd.Edge.make_three_point_arc(p,start+y*r,q), bd.Edge.make_line(q,s),
                        bd.Edge.make_three_point_arc(s,start-y*r,t), bd.Edge.make_line(t,p)])

    def prism(outside, inside=None):
        face = bd.Face(outside, [inside] if inside is not None else [])
        body = bd.Solid.extrude(face, bd.Vector(u)*(hi-lo))
        require(body.is_valid and body.volume > VMIN, "invalid profile prism")
        return body

    inner, outer = outline(-BAND), outline(BAND)
    if opening:
        material = prism(outline(BAND+.08), outer)
        voids = [prism(inner)]
    else:
        material = prism(inner, bd.Wire.make_circle(bore/2+BAND, plane) if bore else None)
        voids = [prism(bd.Wire.make_circle(d/2+.15, plane), outer)]
        # A declared tip inside a longer shaft must not establish a fake end clearance.
        voids.append(bd.Solid.make_cylinder(d/2+.15, .08,
                      bd.Plane(origin=origin, x_dir=normal, z_dir=u)))
        if bore:
            require(bore/2 > BAND, "small pin bore")
            voids.append(prism(bd.Wire.make_circle(bore/2-BAND, plane)))
    missing = abs(material.volume-volume(material, shape))
    extra = sum(volume(probe, shape) for probe in voids)
    return dict(missing_mm3=missing, intrusion_mm3=extra, span_mm=[lo,hi])


def _retreat(case, parts, root, host, hub, u, lo, drift):
    prior = []
    for move in case["assembly"]["moves"]:
        if hub in move["ids"]:
            break
        prior.extend(move["ids"])
    require(host in prior and hub in move["ids"] and move["method"] == "rigid", "rigid insertion missing")
    paths = move["waypoints_mm"]
    route = paths[hub]
    require(set(paths) == set(move["ids"]) and all(v == route for v in paths.values())
            and len(route) >= 2 and all(vec(v) for v in route) and math.hypot(*route[-1]) < EPS,
            "expected rigid group ending at installed position")
    require(all(radial(w, [0,0,0], u) < EPS for w in route), "non-axial withdrawal")
    check(dot(route[0],u) > max(-lo,drift)+EPS and
          all(dot(sub(a,b),u) >= 0 for a,b in zip(route,route[1:])),
          "reverse stroke does not clear shaft")
    # The initial insertion covers outward travel. Include the inward free-play limit.
    travel = route + ([[-drift*x for x in u]] if drift else [])
    issues = sweep(parts, {k: travel for k in paths}, prior, root, inserting=True, subassembly=True)
    return dict(group=list(paths), prior=prior, withdrawal_mm=dot(route[0],u),
                reversed_waypoints_mm=route[::-1], issues=issues)

def _verify(case, ctx, link, out):
    parts, root = ctx["parts"], Path(ctx["root"]).resolve()
    host, pid = link["shaft"].split("::")
    hub, motion = link["hub"], link["motion"]
    cfg = case["codesign"]["kinematics"]
    ref = cfg.get("interfaces", {}).get(host, parts[host].get("interface"))
    if not ref:
        ref = str((root/parts[host]["file"]).with_name("interface.json"))
    p = key_by_id(ports_for(host, parts[host], ref, root))[pid]
    require(p["type"] == "double_flat_output" and
            link.get("profile", {}).get("kind", "double_flat") == "double_flat",
            "unsupported section. Only straight double flats are certified")
    o, u, n = p["origin_mm"], p["axis"], p["flat_normal"]
    require(abs(dot(n,u)) < EPS, "invalid flat normal")
    out.update(axis=u, flat_normal=n, origin_mm=o, sources={k:parts[k]["sha256"] for k in (host,hub)},
               interface_sha256=p["interface_sha256"])
    joints = key_by_id(cfg["motions"])[motion]["joints"]
    active = [j for j in joints if hub in j.get("parts", []) and j["type"] == "revolute"]
    require(len(active) == 1, "expected one hub revolute joint")
    joint = active[0]
    refs = joint.get("ports", [joint.get("port")])
    require(any(r and r["part"] == host and r["id"] == pid for r in refs), "shaft not bound to hub joint")
    check(radial(joint.get("origin_mm",o),o,u) < EPS and
          math.hypot(*cross(axis(joint.get("axis",u)),u)) < EPS, "off-axis rotation")
    frames = key_by_id(ctx["results"]["kinematics"]["motions"])[motion]["frames"]
    require(len(frames) > 1, "motion evidence missing")
    rotated = False
    for frame in frames:
        a, b = frame["port_transforms"][link["shaft"]], frame["transforms"][hub]
        check(all(abs(a[i][j]-b[i][j]) < EPS for i in range(4) for j in range(4)),
              "different hub/shaft frame")
        rotated |= any(abs(a[i][j]-frames[0]["transforms"][hub][i][j]) > EPS
                       for i in range(3) for j in range(3))
    require(rotated, "rotational motion unresolved")
    opening, pin = _dimensions(case, parts, link, p, o, u, n)
    check(all(a-b > 4*BAND for a,b in zip(opening, pin)), "section clearance below STEP bands")
    shaft, socket = (step_shape(parts[k],root) for k in [host,hub])
    require(len(socket.solids()) == 1, "compound socket not certified")
    lo, hi = _span(socket, o, u, n, opening[1])
    base = -p["projection_mm"]+(p.get("collar_projection_mm") or 0.)
    need, drift = link["min_overlap_mm"], link["end_float_mm"]
    require(base < 0 and number(need) and need > 0 and number(drift) and drift >= 0, "invalid engagement")
    def overlap(x):
        return max(0., min(hi+x, 0.)-max(lo+x, base))
    worst = min(overlap(drift), overlap(-drift))
    out.update(overlap_mm=overlap(0), worst_overlap_mm=worst, required_mm=need,
               reserve_mm=worst-need, shaft_span_mm=[base,0.], hub_span_mm=[lo,hi],
               end_float_mm=drift, frames_compared=len(frames))
    check(worst >= need-1e-8, "insufficient axial engagement at end float")
    for key in ("diameter_fit", "flat_fit"):
        for feature in key_by_id(case["fits"])[link[key]]["features"]:
            t = dot(sub(feature["center"], o), u)
            check(max(lo,base)-EPS <= t <= min(hi,0)+EPS, "fit station outside engagement")
    probes = out["evidence"] = {}
    for label, solid, span, dims, hole, bore in (
            ("shaft",shaft,[base,0.],pin,False,p.get("bore_mm") or 0),
            ("hub",socket,[lo,hi],opening,True,0)):
        result = probes[label] = _probes(solid,o,u,n,span,dims,hole,bore)
        check(max(result["missing_mm3"], result["intrusion_mm3"]) <= VMIN,
              label+" STEP violates full-depth profile band")
    withdrawal = out["withdrawal"] = _retreat(case,parts,root,host,hub,u,lo,drift)
    check(not any(x["status"] == "blocked" for x in withdrawal["issues"]),
          "insertion/withdrawal or end-float collision")
    require(not withdrawal["issues"], "withdrawal not certified")
    out.update(status="pass", reason="double-flat depth bands and reverse assembly stroke checked")


def verify(case, ctx, link):
    """STEP-only verdict. Does not certify retention, process capability or torque."""
    out = dict(status="unknown", tolerance_mm=BAND, volume_epsilon_mm3=VMIN,
               method="double_flat_prismatic_band", reference="shaft_tip_outward_positive")
    try:
        _verify(case, ctx, link, out)
    except Mismatch as exc:
        out.update(status="blocked", reason=str(exc))
    except Exception as exc:
        out.update(reason=f"{type(exc).__name__}: {exc}")
    return out
