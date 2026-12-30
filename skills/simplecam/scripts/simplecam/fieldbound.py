"""Read-only directional envelopes from reviewed linear-static displacement fields.
Only complete C3D10 exports in CalculiX node order are supported. No solver is run.
"""
import gzip,hashlib,io,json
from pathlib import Path
from zipfile import ZipFile
import numpy as np
from .common import require,key_by_id,number
from .cae_job import request
from .coupling import evidence

# C3D10 midsides are in solver order after meshing, independent of Gmsh input order.
EDGES=((0,1),(1,2),(2,0),(0,3),(1,3),(2,3))
LIMIT=256*1024**2

def _bytes(ref,root):
    p=Path(root)/ref['file']
    require(p.stat().st_size<=LIMIT,'field archive too large')
    data=p.read_bytes()
    require(hashlib.sha256(data).hexdigest()==ref['sha256'],'field file changed')
    return data

def _arrays(ref,root,keys):
    src=io.BytesIO(_bytes(ref,root))
    with ZipFile(src)as z:
        names=z.namelist()
        require(len(set(names))==len(names)<=64 and sum(x.file_size for x in z.infolist())<=LIMIT,
                'invalid field archive')
    src.seek(0)
    with np.load(src,allow_pickle=False)as z:
        return [z[k]for k in keys]

def _solver_data(ref,root,n,net):
    data=_bytes(ref,root)
    if data[:2]==b'\x1f\x8b':
        with gzip.GzipFile(fileobj=io.BytesIO(data))as gz:data=gz.read(LIMIT+1)
    require(len(data)<=LIMIT and hashlib.sha256(data).hexdigest()==net,'solver output differs')
    blocks=data.replace(b'\r\n',b'\n').split(b'displacements (vx,vy,vz) for set NALL')
    require(len(blocks)==2,'need one static displacement step')
    rows=blocks[1].split(b'\n',1)[1].lstrip().split(b'\n\n',1)[0]
    return np.fromstring(rows,sep=' ').reshape(n,4)

def _controls(u,conn):
    """Quadratic Lagrange -> Bernstein; convex hull bounds all reference points."""
    vertices=u[conn[:,:4]]
    a,b=zip(*EDGES)
    edges=2*u[conn[:,4:]]-.5*(vertices[:,a,:]+vertices[:,b,:])
    return np.concatenate([vertices,edges],axis=1)

def _magnitudes(control,axis):
    control=control.reshape(-1,3)
    transverse=np.linalg.norm(np.delete(control,axis,axis=1),axis=1)
    return dict(transverse_mm=float(transverse.max()),axial_mm=float(abs(control[:,axis]).max()),
                resultant_mm=float(np.linalg.norm(control,axis=1).max()))

def _envelope(u,conn,axis,xyz=None,region=None):
    control=_controls(u,conn)
    result=_magnitudes(control,axis)
    if region is not None:
        # Isoparametric C3D10: the hull of the two control nets encloses
        # x + t*u for every point in the tetrahedron and every 0 <= t <= 1.
        position=_controls(xyz,conn)
        guard=max(1e-8,float(abs(position).max())*1e-10)
        lo=np.minimum(position,position+control).min(axis=1)
        hi=np.maximum(position,position+control).max(axis=1)
        mask=((lo<=region[1]+guard)&(hi>=region[0]-guard)).all(axis=1)
        require(mask.any(),'no possible element in selection')
        local=_magnitudes(control[mask],axis)
        result.update(selected_elements=int(mask.sum()),guard_mm=guard,local=local)
    return result

def _level(lv,record,root,rotation,axis,src,tol,region=None,translation=None,*,window=None):
    m=lv['mesh'];s=lv['solver'];r=lv['results']
    require(m['geometry']['geometry_sha256']==src and m['geometry']['units']=='mm'
            and m['element_type']=='C3D10' and m['mesh_size_mm']==lv['mesh_size_mm']
            and m['min_sampled_jacobian']>0 and s['returncode']==0 and s['analysis_type']=='static',
            'invalid structural mesh or solver')
    require(record['input']['sha256']==s['input_sha256']==lv['input_sha256']
            and record['mesh_size_mm']==lv['mesh_size_mm'],'wrong refinement level')
    n,e=m['node_count'],m['element_count']
    require(10<=n<=1000000 and 0<e<=1000000,'unsupported field size')
    nid,xyz,eid,c,jac=_arrays(record['mesh'],root,('node_ids','xyz','element_ids','connectivity','element_min_det_jac'))
    fid,u=_arrays(record['fields'],root,('node_ids','displacements'))
    require(nid.shape==fid.shape==(n,) and xyz.shape==u.shape==(n,3) and
            eid.shape==jac.shape==(e,) and c.shape==(e,10) and all(v.dtype.kind in 'iu'for v in (nid,fid,eid,c))
            and all(v.dtype.kind=='f'and np.isfinite(v).all()for v in (xyz,u,jac)) and
            jac.min()>0 and jac.min()==m['high_order_quality']['minimum_adaptive_jacobian'],
            'invalid arrays or Jacobian')
    # Mesh and field .npz files are convenience exports. Bind all rows to the
    # independent solver input and uncompressed output hashes in result.json.
    inp=_bytes(record['input'],root)
    require(inp.count(b'*NODE,NSET=NALL')==inp.count(b'*ELEMENT,TYPE=C3D10,ELSET=EALL')==1,
            'unsupported CalculiX input layout')
    nodes,cells=inp.split(b'*NODE,NSET=NALL')[1].split(b'*ELEMENT,TYPE=C3D10,ELSET=EALL')
    nodes=np.fromstring(nodes.replace(b',',b' '),sep=' ').reshape(n,4)
    cells=np.fromstring(cells.split(b'*',1)[0].replace(b',',b' '),sep=' ',dtype='int64').reshape(e,11)
    dat=_solver_data(record['dat'],root,n,s['dat_sha256'])
    require(np.array_equal(nodes[:,0],nid)and np.allclose(nodes[:,1:],xyz,atol=1e-10,rtol=6e-12)
            and np.array_equal(cells[:,0],eid)and np.array_equal(cells[:,1:],c)
            and np.array_equal(dat[:,0],fid)and np.array_equal(dat[:,1:],u),'field export differs from solver rows')
    order=np.argsort(fid);index=order[np.searchsorted(fid[order],c)]
    require(len(np.unique(eid))==e and len(np.unique(nid))==n and np.array_equal(np.sort(nid),np.unique(c))
            and np.array_equal(np.sort(fid),np.sort(nid))and np.array_equal(fid[index],c)
            and (np.diff(np.sort(index,axis=1),axis=1)>0).all(),'element or node identity')
    peak=r['max_displacement_node']
    displacement=u[fid==peak]
    require(displacement.shape==(1,3)and np.array_equal(displacement[0],r['max_displacement_vector_mm'])
            and np.allclose(xyz[nid==peak][0],r['max_displacement_location_mm'],rtol=1e-10,atol=1e-10)
            and np.isclose(np.linalg.norm(u,axis=1).max(),r['max_displacement_mm'],rtol=1e-10,atol=1e-12)
            and np.isclose(np.linalg.norm(displacement),r['max_displacement_mm'],rtol=1e-10,atol=1e-12),
            'inconsistent nodal maximum')
    require(all(0<=r[k+'_balance_relative_error']<=tol for k in ('force','moment')),'equilibrium error')
    coords=None
    if region is not None or window is not None:
        # Coordinates are read in mesh order; fields can have a different nodal order.
        seq=nid.argsort()
        coords=xyz[seq[np.searchsorted(nid[seq],fid)]]@rotation.T+translation
    world=u@rotation.T
    envelope=_envelope(world,index,axis,coords,region)
    if window is not None:
        selected,proof=window(_controls(coords,index),_controls(world,index),axis,envelope['transverse_mm'])
        envelope.update(selected_elements=len(selected),local=_magnitudes(selected,axis),coverage=proof)
    return dict(mesh_size_mm=lv['mesh_size_mm'],nodes=n,elements=e,nodal_max_mm=r['max_displacement_mm'],
                **envelope)

def _converged(rows,tolerance):
    require(number(tolerance)and tolerance>0 and len(rows)>=3,'invalid displacement convergence criterion')
    for a,b in zip(rows,rows[1:]):
        require(a['mesh_size_mm']>b['mesh_size_mm']>0,'not a refinement')
        for k in ('nodal_max_mm','transverse_mm','axial_mm','resultant_mm'):
            require(abs(b[k]-a[k])<=b[k]*tolerance,k+' directional convergence not established')
        if 'local'in a or 'local'in b:
            x,y=a['local']['transverse_mm'],b['local']['transverse_mm']
            require(abs(y-x)<=y*tolerance,'local transverse convergence not established')

def _project(case,ctx,key,axis,region_mm,*,window=None):
    require(axis in ('X','Y','Z'),'expected assembly axis')
    root=ctx['root'];part=ctx['parts'][key]
    require(key_by_id(case['parts'])[key]==part,'different part or placement')
    matrix=np.asarray(part['matrix_mm'],float);rot=matrix[:3,:3]
    require(matrix.shape==(4,4)and np.isfinite(matrix).all() and np.array_equal(matrix[3],[0,0,0,1])and
            np.allclose(rot@rot.T,np.eye(3),atol=1e-7,rtol=0) and np.linalg.det(rot)>0,'nonrigid transform')
    region=None
    if region_mm is not None:
        region=np.asarray(region_mm,float)
        require(region.shape==(2,3) and np.isfinite(region).all()and (region[0]<region[1]).all(),
                'invalid assembly selection')
    coupling=ctx['coupling'];records=case['closure']['intent']['fields']
    checks=key_by_id(case['codesign']['coupling']['checks'])
    ids={i for i,q in checks.items()if q['part']==key}
    require(ids and ids=={i for i,q in coupling['checks'].items()if q['part']==key}
            and ids=={i for i,q in records.items()if q['part']==key},'incomplete load coverage')
    out={};all_rows=[]
    for i in sorted(ids):
        check=checks[i];ref=check['evidence'];doc=records[i]
        req=request(part,case,check,root)
        status=evidence(req,ref,root)
        require(dict(status,part=key)==coupling['checks'][i] and status['status'] in ('pass','unknown')
                and (status['status']=='pass'or status['reading_only'])
                and doc['scope_sha256']==req['scope_sha256'] and
                doc['result_sha256']==status['result_sha256'],'changed analysis inputs or result')
        raw=json.loads(_bytes(ref['result'],root))
        require(raw['units']['length']=='mm' and len(doc['levels'])==len(raw['levels'])>=3,'missing refinement')
        mesh=req['inputs']['condition']['model']['mesh']
        rows=[_level(a,b,root,rot,'XYZ'.index(axis),part['sha256'],mesh['balance_relative_tolerance'],
                    region,matrix[:3,3],window=window)
              for a,b in zip(raw['levels'],doc['levels'])]
        _converged(rows,mesh['displacement_relative_tolerance'])
        all_rows.extend(rows)
        out[i]=dict(scope_sha256=req['scope_sha256'],result_sha256=status['result_sha256'],
                    reading_only=status['reading_only'],levels=rows)
    require(coupling['deformation_mm'][key]==max(q['levels'][-1]['nodal_max_mm']for q in out.values()),
            'different original displacement')
    result=dict(axis=axis,part=key,checks=out,method='C3D10 Bernstein control hull',
        frame='assembly at reference pose',physical_release=False,
        original_nodal_mm=coupling['deformation_mm'][key],
        **{k:max(r[k]for r in all_rows)for k in ('transverse_mm','axial_mm','resultant_mm')})
    if region is not None:
        # Only the local transverse bound is used. Unrelated material requires the global guard.
        result.update(region_mm=region.tolist(),global_transverse_mm=result['transverse_mm'],
             transverse_mm=max(r['local']['transverse_mm']for r in all_rows),
             selection='any element whose start/end control hull box meets the declared region')
    if window is not None:
        result.update(global_transverse_mm=result['transverse_mm'],
                      transverse_mm=max(r['local']['transverse_mm']for r in all_rows))
    return result

def projected(case,ctx,key,axis,region_mm=None):
    """Reference-pose component bounds, not a pass or a new load case.
    A caller applying the bound away from home must establish an invariant projection axis.
    region_mm must enclose the entire nominal contact feature in the reference pose.
    An empty or unconverged local field is not usable. Axial and resultant bounds stay global.
    Keep the prior global screening result if evidence or component convergence is incomplete.
    """
    try:return _project(case,ctx,key,axis,region_mm)
    except ValueError:raise
    except Exception as exc:raise ValueError('unusable displacement data: '+str(exc)[:180])from exc
