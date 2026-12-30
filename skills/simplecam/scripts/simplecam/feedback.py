"""Revisions refer to immutable identities. Resolve an observed defect separately from acceptance."""
from .common import digest, item, key_by_id, number, read, require


def neighbors(case):
    # Linear edges suffice for membership and one-hop invalidation.
    parts={p["id"]:set() for p in case["parts"]}
    links=case.get("assembly",{}).get("links",[])
    for rel in [*case.get("fits",[]),*links]:
        for i in rel["parts"]:
            if i in parts:
                parts[i].update(set(rel["parts"])-{i})
    return parts


def affected(row,parts):
    ids=row.get("affected",row.get("parts",[row["target"]]))
    return sorted(i for i in set(ids) if i in parts and not parts[i]["stock"])


def feedback(case,parts,findings):
    adjacent=neighbors(case)
    tasks=[]
    for row in findings:
        if row["status"]=="pass":
            continue
        targets=affected(row,parts)
        touched=set(targets)
        for k in targets:
            touched.update(adjacent[k])
        owner={"make":"CAD","fit":"CAD","insert":"assembly","retain":"CAD","operate":"CAD+CAE"}[row["question"]]
        if row["code"].startswith(("device.","dfm.","source.","evidence.","supply.","calibration.","slicing.","slice.")):
            owner="evidence"
        if row["code"].startswith("design."):
            owner="concept"
        if row['code'].startswith(('deposition.','process_test.')):owner='process'
        if row['code'].startswith('join.'):owner='assembly'
        if row.get('proof'):owner=row.get('owner',owner)
        tasks.append(dict(target=row["target"],code=row["code"],question=row["question"],
                          status=row["status"],parts=targets,owner=owner,action=row["action"],
                          recheck=sorted(touched)))
    return tasks


def propose(case,parts,findings):
    """Only CAD-owner-declared first dimensions can be varied. Intersect all uses."""
    fits=key_by_id(case.get("fits",[]))
    budgets={r["target"]:r["budget_mm"] for r in findings if r.get("budget_mm")}
    specialist={r["target"] for r in findings if r["code"]=="fit.profile"}
    groups={}
    unbound=set()
    for key,f in fits.items():
        v=f.get("parameter")
        if not v:
            continue
        part,name=v["part"],v["name"]
        require(name and v.get("index")==0 and part==f["parts"][0] and
                not parts[part]["stock"], "only an explicitly editable first dimension is allowed")
        if not v.get("limits_mm") or not f.get("values_mm"):
            unbound.add((part,name))
            findings.append(item("fit",key,"unknown","parameter.missing","缺少可编辑边界或参数当前值。",
                                 "保留试算区间，向 CAD 端核对参数允许范围。",parts=[part]))
            continue
        a,b=v["limits_mm"]
        require(number(a) and number(b) and 0<a<=b,"invalid CAD parameter bounds")
        bound=budgets.get(key)
        ready=bound and "min_mm" in f and number(f.get("max_mm")) and not f.get("hold") and key not in specialist
        current=f["values_mm"][0]
        group=groups.setdefault((part,name),dict(part=part,name=name,old_mm=current,low=a,high=b,
                                                  interfaces=[],eligible=True))
        group["interfaces"].append(key)
        if current!=group["old_mm"]:
            findings.append(item("fit",key,"blocked","parameter.inconsistent","同一 CAD 参数存在多个当前值。",
                                 "重新读取源特征。",parts=[part]))
        if not ready or current!=group["old_mm"]:
            group["eligible"]=False
            continue
        group["low"]=max(group["low"],a,bound["first_min_mm"])
        group["high"]=min(group["high"],b,bound["first_max_mm"])
    edits=[]
    for ref,g in groups.items():
        ready=g.pop("eligible") and ref not in unbound and not any(
            m.get("parameter",{}).get("name")==g["name"] for m in parts[g["part"]].get("manufacturing",[]))
        if g["low"]>g["high"]:
            findings.append(item("fit",g["interfaces"][0],"blocked","parameter.empty",
                                 "CAD 可修改范围与各接口的尺寸要求没有交集。","重选连接、分件或工艺。",
                                 parts=[g["part"]],interfaces=g["interfaces"]))
            continue
        if g["low"]<=g["old_mm"]<=g["high"]:
            continue
        findings.append(item("fit",g["interfaces"][0],"blocked","parameter.range",
                             f"当前参数不在共同范围 [{g['low']}, {g['high']}] mm。","在原 CAD 参数边界内重建。",
                             parts=[g["part"]],interfaces=g["interfaces"]))
        if not ready:
            continue
        mid=round((g["low"]+g["high"])/2,9)
        g.update(new_mm=min(g["high"],max(g["low"],mid)),source_sha256=parts[g["part"]].get("sha256"))
        g["mode"]="cad_request" if g["source_sha256"] else "proposal"
        edits.append(g)
    return dict(schema="simplecam.edits/1",case_sha256=digest(case),assignments=edits,
                next="Regenerate in the owning CAD system. Rebind interfaces, neighbors, motion and DFM.")


def same(a,b,keys):
    return all(a.get(k)==b.get(k) for k in keys)


def proven(old,rows):
    """A missing declaration, changed policy or warning is never positive evidence."""
    for f in rows:
        old_id=old.get('issue_id')
        if old_id is None and old['code']in ('design.floor_mm','design.wall_mm'):old_id=old['code'].split('.')[1]
        if not (f['code']==old['code'] and f['status']=='pass' and f.get('issue_id')==old_id):continue
        if any(old.get(k) is not None and old[k]!=f.get(k)for k in ('scope','motion','parts')):continue
        a=old.get('proof');b=f.get('proof')
        if old['code'] in ('design.wall_mm','design.floor_mm') and not b:continue
        if a:
            if not b or b.get('coverage')!='measured' or b.get('method')=='declaration':continue
            if not same(a,b,('id','feature','op','unit','criteria')):continue
            if b['limit']!=a['limit'] and ((b['limit']<a['limit'])==(a['op']=='min')):continue
        elif old.get('feature') and f.get('feature')!=old['feature']:continue
        return True
    return False


def compare(path,case,parts,profile,findings,book=None,extensions=None):
    prev=read(path)
    seal=prev.pop("report_sha256",None)
    require(seal==digest(prev) and prev["schema"]=="simplecam.report/1" and
            prev["project"]==case["project"],"invalid or unrelated previous report")
    old=prev["parts"]
    mapped=case.get("lineage",{})
    fit_ops=key_by_id(case.get("fits",[]))
    revised_fits={k for k,f in fit_ops.items() if prev.get("fit_hashes",{}).get(k)!=digest(f)}
    missing=old.keys()-parts.keys()
    for k,ids in mapped.items():
        require(k in missing and not old[k]["stock"] and ids and len(set(ids))==len(ids) and
                all(j in parts and not parts[j]["stock"] for j in ids),"invalid split/merge mapping")
    stock=[]
    changed=[]
    process=[]
    for i,p in old.items():
        if p["stock"]:
            if i not in parts or not same(p,parts[i],("stock","sku")) or any(
                    p.get(k) is not None and p[k]!=parts[i].get(k) for k in ("sha256","matrix_mm")):
                stock.append(i)
        elif i in parts:
            if parts[i]["stock"] or (not p.get("display_only") and parts[i].get("display_only")):
                findings.append(item("make",i,"blocked","revision.role","功能件的处置方式已改变。","确认功能替代与批准记录。",parts=[i]))
            if not same(p,parts[i],("sha256","matrix_mm")):
                changed.append(i)
            if not same(p,parts[i],("material","rotation")) or prev["profile_sha256"]!=digest(profile):
                process.append(i)
    for i in stock:
        findings.append(item("make",i,"blocked","revision.lock","锁定件型号、实体或安装基准改变。","恢复锁定件并复核相邻件。",parts=[i]))
    for i in sorted(missing-mapped.keys()-set(stock)):
        findings.append(item("make",i,"unknown","revision.trace","定制件缺少拆分或合并去向。","提供零件谱系和功能证据。"))
    if prev.get("motion_hash") and case.get("motion_hash")!=prev["motion_hash"]:
        findings.append(item("operate","@motion","unknown","revision.motion","运动记录已更换。","按原功能行程和工况核对新动作。"))
    if prev["intent"]!=case["intent"]:
        findings.append(item("operate","@intent","blocked","revision.intent","原功能目标有变更。","保留目标或单独建立需求分支。"))
    if prev.get("design",{}).get("preserve",[])!=case.get("preserve",[]):
        findings.append(item("operate","@preserve","blocked","revision.preserve","锁定功能或特征条件有变。","复核原有不可修改项。"))
    pending=[];outstanding={};rechecks=[]
    prior=prev.get('rules',{})
    from . import proof13
    current=dict(extensions or {},case_sha256=digest(case),stage='check',rules=book or {})
    previous_tasks=proof13.task_index(prev);tasks=proof13.task_index(current)
    positives=list(proof13.positives(current))
    basis=dict(rules=(book or {}).get('active_sha256'),profile=digest(profile))
    original=dict(rules=prior.get('active_sha256'),profile=prev['profile_sha256'])
    policy_replayed=bool(book and prior and original['rules']!=basis['rules'] and proof13.same_policy(prev,current))
    changed_rules=bool(book and prior and original['rules']!=basis['rules'] and not policy_replayed)
    if not changed_rules and book and prior and any(f['code']=='revision.rules' for f in prev['findings']):
        findings.append(item('make','@rules','pass','revision.rules','本次对照采用相同规则，工具位移变化须有工作全程复测。',
                            '历史改版的告警保留在原报告。',policy_pair=[original['rules'],basis['rules']]))
    if changed_rules:
        findings.append(item('make','@rules','unknown','revision.rules','生效规则或测量引擎已改变。',
                            '保留原判据，在同一规则集下对新旧版本重新评审。'))
    # Carry unresolved obligations even if the immediately preceding report lost a field.
    seen=set()
    carried=prev.get('changes',{}).get('outstanding',[])
    for f in carried+prev["findings"]:
        if f["status"]!="blocked":
            continue
        identity=digest([f['code'],f['target'],f.get('issue_id'),f.get('scope'),f.get('feature'),
                         f.get('parts'),f.get('motion'),f.get('proof',{}).get('criteria')])
        if identity in seen:continue
        seen.add(identity)
        source=affected(f,old)
        dest=sorted({j for i in source for j in mapped.get(i,[i])})
        rows=[r for r in findings+positives if r["question"]==f["question"] and r["target"]==f["target"]]
        oid=f.get('obligation')
        origin=f.get('origin_basis',original)
        held=any(f is x for x in carried)
        # A cleared defect still has to pass its own recheck. Never close on omission.
        changed_inputs=bool(dest) and all(i in parts and (i in changed or i in process or i not in old) for i in dest)
        remeasured=all(parts.get(i,{}).get("dfm") for i in dest)
        if f["code"]=="path.collision":
            clear=any(r["code"]=="path.sweep" and r["status"]=="pass"
                      and f.get("moving") and set(f["moving"])==set(r.get("parts",[]))
                      and set(f.get("parts",[]))<=set(r.get("checked",[]))
                      for r in rows) and not any(r["status"] in ("blocked","unknown") for r in rows)
        elif f["question"]=="make" and dest:
            clear=changed_inputs and remeasured and proven(f,rows) and not any(
                r["status"] in ("blocked","unknown") and r["question"]=="make" and
                (r["target"] in dest or r["target"]=="@machine") for r in findings)
        elif f["code"]=="fit.section":
            clear=(any(r["code"]=="fit.section" and r["status"]=="pass" for r in rows)
                   and not any(r["status"] in ("unknown","blocked") for r in rows))
        elif f["code"]=="parameter.range":
            clear=bool(f.get('interfaces')) and all(any(r['code']=='fit.budget'and r['target']==k and
                     r['status']=='pass'for r in findings)and any(r['code']=='fit.section'and
                     r['target']==k and r['status']=='pass'for r in findings)for k in f['interfaces']) and not any(
                     r['status'] in ('blocked','unknown') for r in rows)
        elif f["code"] in ("fit.nominal","fit.margin","fit.empty"):
            old_limit=f.get('budget_mm',{})
            def verified_fit(r):
                if not (r['code']=='fit.budget' and r['status']=='pass' and r.get('parts')==f.get('parts')):return False
                current=r['budget_mm']
                return all(number(current.get(name)) and number(old_limit.get(name))
                           and sign*(current[name]-old_limit[name])>=-1e-8
                           for name,sign in [('min_allowed_mm',1),('max_allowed_mm',-1)])
            clear=(changed_inputs and remeasured and any(verified_fit(r)for r in rows)
                   and any(r['code']=='fit.section' and r['status']=='pass'for r in rows)
                   and not any(r['status']in ('blocked','unknown') for r in rows))
        else:
            clear=proven(f,rows) and not any(
                r["status"] in ("blocked","unknown") for r in rows)
        if oid:
            requirement=f.get('origin_criteria',previous_tasks.get(oid,{}).get('criteria_sha256'))
            clear=clear and (not requirement or requirement==tasks.get(oid,{}).get('criteria_sha256')) and (
                not proof13.task_changed(previous_tasks.get(oid),tasks.get(oid))) and any(
                q['issue_id']==oid for q in positives)
        if f['code']=='process.tools':
            clear=clear and proof13.recheck_tool(prev,current,f.get('issue_id'))
        # Preserve the original missing condition across multiple revisions. A new
        # default must not launder a stale result just by being applied twice.
        if held and 'origin_basis' not in f and (oid or f['code']=='process.tools'):
            origin={'missing':True}
        if (changed_rules or origin!=basis and not (policy_replayed and origin==original)):clear=False
        if not clear:
            outstanding[identity]=dict(f,origin_basis=origin)
            if oid:outstanding[identity]['origin_criteria']=requirement
            if not any(x['code']==f['code'] and x['status']=='blocked' and
                       x.get('issue_id')==f.get('issue_id')for x in rows):
                rechecks.append(identity)
                findings.append(item(f['question'],f['target'],'unknown','revision.recheck',
                    '原问题缺少同条件的正向复测 '+f['code'],'恢复原约束并核对同一位置、阈值与实测几何。',
                    issue_id=identity,parts=dest))
        elif any(q.get('issue_id')==identity and q['code']=='revision.recheck' for q in prev['findings']):
            findings.append(item(f['question'],f['target'],'pass','revision.recheck','已按原条件复验 '+f['code'],
                '保留复验记录。',issue_id=identity,parts=dest))
        pending.append(dict(code=f["code"],target=f["target"],before=source,after=dest,issue_id=f.get('issue_id'),
                            disposition="defect_removed" if clear else "review"))
    adj=neighbors(case)
    touched=set(changed+process)|(parts.keys()-old.keys())
    for k in revised_fits:
        touched.update(fit_ops[k]["parts"])
    for k in list(touched):
        touched.update(adj.get(k,()))
    return dict(previous_sha256=seal,changed=sorted(changed),process_changed=sorted(process),fit_changed=sorted(revised_fits),
                missing_rechecks=rechecks,outstanding=list(outstanding.values()),rules_changed=changed_rules,
                tool_basis_reverified=policy_replayed,
                added=sorted(parts.keys()-old.keys()),removed=sorted(missing),lineage=mapped,
                stock_violations=stock,affected=sorted(touched),history=pending)
