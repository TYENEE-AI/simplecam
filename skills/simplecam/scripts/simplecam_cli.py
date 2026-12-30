"""SimpleCAM file/CLI interface. Exit 0 means a report exists, never permission to manufacture."""
import argparse
import json
import sys
from pathlib import Path
from simplecam import __version__
from simplecam.capability import library
from simplecam.review import evaluate


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version",action="version",version=__version__)
    cmds=parser.add_subparsers(dest="command",required=True,metavar="COMMAND")
    from simplecam import commands
    commands.register(cmds)
    from simplecam import rulebase,process_tests
    from simplecam import dfam
    dfam.register(cmds)
    for name in ('study','adapt','trial-scope','drive-scope','drive-series'):
        p=cmds.add_parser(name)
        p.add_argument('input',type=Path)
        p.add_argument('--out',required=True,type=Path)
        if name=='study':
            p.add_argument('--review',required=True,type=Path)
            p.add_argument('--settings',required=True,type=Path)
        if name=='adapt':p.add_argument('--source',required=True,choices=('transmissions','learning'))
        if name=='drive-scope':p.add_argument('--drive',required=True)
        if name=='trial-scope':p.add_argument('--fit',required=True)
    for name in ('bind-features','auto-plan','case-index'):
        p=cmds.add_parser(name)
        p.add_argument('--out',required=True,type=Path)
        if name=='case-index':
            p.add_argument('runs',nargs='+',type=Path)
            p.add_argument('--scope')
            p.add_argument('--exclude-project')
            p.add_argument('--observations',type=Path)
        else:
            p.add_argument('input',type=Path)
            if name=='bind-features':p.add_argument('--drivers',required=True,type=Path)
    process_tests.register(cmds)
    cmds.add_parser('rules',help='list executable manufacturing and assembly rules')
    change=cmds.add_parser('rule-change',help='record a scoped rule proposal, trial, review or retirement')
    change.add_argument('state',choices=('candidate','trial','active','retired'))
    change.add_argument('input',type=Path)
    change.add_argument('--out',type=Path,required=True)
    change.add_argument('--actor',required=True)
    change.add_argument('--reason',required=True)
    change.add_argument('--reports',type=Path,nargs='+')
    change.add_argument('--controls',type=Path)
    change.add_argument('--reviewed')
    change.add_argument('--accept-changes',action='store_true')
    cmds.add_parser('hardware',help='reference hardware catalogue with provenance')
    cat=cmds.add_parser("catalog")
    cat.add_argument("model",nargs="?")
    calibrate=cmds.add_parser('calibrate',help='verify a measured print and add one immutable process record')
    calibrate.add_argument('kit',type=Path)
    calibrate.add_argument('observations',type=Path)
    calibrate.add_argument('--library',type=Path,required=True)
    archive=cmds.add_parser('gauge-library',help='read back observed runs by process and lot')
    archive.add_argument('--library',type=Path,required=True)
    kit=cmds.add_parser('gauge-kit',help='bind axial coupon layout to verified local project files')
    kit.add_argument('layout',type=Path)
    kit.add_argument('profiles',type=Path)
    kit.add_argument('--out',type=Path,required=True,help='folder containing print files')
    kit.add_argument('--hole',type=int,help='1-based measured ladder hole counted from the fiducial')
    kit.add_argument('--id',default='axial-pairs-01')
    form=cmds.add_parser('gauge-form',help='generate a portable measurement page from a sealed gauge kit')
    form.add_argument('kit',type=Path)
    form.add_argument('--html',type=Path,required=True)
    verify=cmds.add_parser('verify-intent',help='check owner work order, native records and geometry')
    verify.add_argument('case',type=Path)
    locate=cmds.add_parser("locate")
    locate.add_argument("case",type=Path)
    locate.add_argument("--review",type=Path,required=True)
    locate.add_argument("--html",type=Path,required=True)
    for command in ("plan","check","codesign"):
        cmd=cmds.add_parser(command)
        cmd.add_argument("case",type=Path)
        cmd.add_argument("--out",type=Path,required=True)
        cmd.add_argument("--previous",type=Path,metavar="REPORT")
        if command!="plan":
            cmd.add_argument("--run",action="append",default=[],metavar="PART_ID")
    parser.epilog="更多工程命令  " + ", ".join(k for k in cmds.choices if k not in commands.PUBLIC)
    args=parser.parse_args()
    if args.command in commands.PUBLIC:
        return commands.dispatch(args)
    if args.command in ('study','adapt','trial-scope','drive-scope','drive-series'):
        from simplecam import adapt,learning
        from simplecam.common import read as load_json,save as emit_json
        if args.command=='study':result=adapt.study(args.input,args.review,load_json(args.settings))
        elif args.command=='drive-series':
            from simplecam import drive_plan
            result=drive_plan.campaign(args.input)
        elif args.command=='drive-scope':
            from simplecam import drive_plan
            result=drive_plan.trial_scope(load_json(args.input),args.drive)
        elif args.command=='trial-scope':result=learning.trial_scope(load_json(args.input),args.fit)
        else:result=adapt.prepare(load_json(args.input),args.input.resolve().parent,source=args.source)
        args.out.mkdir(parents=True,exist_ok=False)
        if result.get('candidate'):
            from simplecam import intent
            from copy import deepcopy
            detached=deepcopy(result['candidate'])
            intent._relocate(detached,args.input.resolve().parent)
            emit_json(args.out/'candidate.json',detached)
        emit_json(args.out/(args.command+'.json'),result)
        return dict(out=str(args.out),status=result.get('status'),physical_release=False)
    if args.command in ('bind-features','auto-plan','case-index'):
        from simplecam import coordination,loop,intent
        from simplecam.common import read as read_json,save as write_json
        if args.command=='case-index':
            value=loop.search(args.runs,scope_sha256=args.scope,exclude_project=args.exclude_project,
                              observations=read_json(args.observations) if args.observations else None)
        else:
            case=read_json(args.input)
            intent._relocate(case,args.input.resolve().parent)
            value=(coordination.bind(case,read_json(args.drivers)) if args.command=='bind-features'
                   else loop.plan(case,args.input.resolve().parent))
        args.out.mkdir(parents=True,exist_ok=False)
        write_json(args.out/(args.command+'.json'),value)
        return dict(out=str(args.out),action=value.get('action'),physical_release=False)
    if hasattr(args,'process_handler'):return process_tests.dispatch(args)
    if args.command in ('concept','decide','rethink','patterns'):return dfam.dispatch(args)
    if args.command=='rules':return rulebase.catalog()
    if args.command=='rule-change':return rulebase.transition(args)
    if args.command=='hardware':
        from simplecam.joining import catalogue
        return catalogue()
    if args.command=='gauge-kit':
        from simplecam.gauge_form import prepare
        return prepare(args.layout,args.profiles,args.out,args.hole,args.id)
    if args.command in ('calibrate','gauge-form','gauge-library'):
        from simplecam import gauges
        if args.command=='gauge-library':return gauges.inventory(args.library)
        if args.command=='calibrate':return gauges.publish(args.kit,args.observations,args.library)
        return gauges.render(gauges.clean_read(args.kit),args.html)
    if args.command=='verify-intent':
        from simplecam import intent
        from simplecam.common import read
        plan,rec=intent.verify(read(args.case),args.case.resolve().parent)
        return dict(design_sha256=plan['design_sha256'],mode=rec['mode'],instances=len(rec['steps']),
                    open_items=plan['open_items'],physical_release=False)
    if args.command=="catalog":
        models=library()
        return models[args.model] if args.model else sorted(models)
    if args.command=="locate":
        from simplecam.closure import locate
        return locate(args.case,args.review,args.html)
    full=args.command=="codesign"
    r=evaluate(args.case,args.out,"check" if full else args.command,getattr(args,"run",[]),
               getattr(args,"previous",None),codesign=full)
    return dict(report=str(args.out/"report.json"),questions={k:v["status"] for k,v in r["questions"].items()},
                codesign={k:v["status"]for k,v in r.get("codesign",{}).get("stages",{}).items()},
                physical_release=False)


if __name__=="__main__":
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf8")
    try:
        print(json.dumps(main(),ensure_ascii=False))
    except (KeyError,ValueError,TypeError,OSError,IndexError,AttributeError,RuntimeError) as e:
        print(json.dumps(dict(error=str(e),reason=type(e).__name__,physical_release=False,
                              next_step="检查输入文件、CAD 工具和输出目录，运行 doctor 查看环境。"),ensure_ascii=False))
        raise SystemExit(2)
