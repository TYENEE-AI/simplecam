"""Install SimpleCAM for a single user. The host Python remains unchanged."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent / "skills/simplecam"
MARKER = ".simplecam-install.json"
OWNER = "simplecam.install/1"


def linked(path):
    return path.is_symlink() or (
        path.exists() and getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def inventory(root, *, installed=False):
    result = {}
    for file in root.iterdir():
        if linked(file):
            raise ValueError(f"发现链接或重解析点，请先检查 {file.name}。")
        if installed and file.name in (MARKER, ".venv"):
            continue
        if file.name in (MARKER, ".venv", ".git"):
            raise ValueError("请用干净的 SimpleCAM 源码包安装。")
        if file.is_dir():
            if file.name == "__pycache__" and not installed:
                continue
            for name, digest in inventory(file).items():
                result[file.name + "/" + name] = digest
        elif not file.is_file():
            raise ValueError(f"遇到特殊文件 {file.name}，操作已停止。")
        elif file.suffix != ".pyc":
            result[file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
    return result


def require_owned(dest):
    marker = dest / MARKER
    if linked(marker) or not marker.is_file():
        raise ValueError("该目录未经 SimpleCAM 安装器管理。请保留原目录并改用其他 --target。")
    data = json.loads(marker.read_text(encoding="utf8"))
    if (not isinstance(data, dict) or data.get("owner") != OWNER
            or data.get("profile") not in ("geometry", "lite")
            or not (dest / "SKILL.md").is_file() or data.get("files") != inventory(dest, installed=True)):
        raise ValueError("现有文件与安装记录不同，请先备份改动，再安装到空目录。")
    env = dest / ".venv"
    if env.exists() and (data["profile"] != "geometry" or not (env / "pyvenv.cfg").is_file()):
        raise ValueError("无法确认 .venv 归属，请先备份并改用空目录。")


def run(args, stage):
    env = dict(os.environ, PIP_CONFIG_FILE=os.devnull)
    try:
        proc = subprocess.run(args, capture_output=True, encoding="utf8", errors="replace",
                              timeout=1200, env=env)
    except subprocess.TimeoutExpired as error:
        raise ValueError(f"{stage}超时，请检查环境后重试。") from error
    if proc.returncode:
        lines = (proc.stderr or proc.stdout).strip().splitlines()
        detail = " ".join(lines[-2:])[-360:]
        raise ValueError(f"{stage}失败。{detail}")
    return proc.stdout.strip()


def install_runtime(dest, wheels):
    env = dest / ".venv"
    run([sys.executable, "-I", "-B", "-m", "venv", str(env)], "创建虚拟环境（需要 venv 和 ensurepip）")
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    base = [str(python), "-I", "-B", "-X", "utf8"]
    pip = [*base, "-m", "pip", "--isolated", "--disable-pip-version-check", "--no-input"]
    source = ["--no-index", "--find-links", str(wheels)] if wheels else []
    run([*pip, "install", "--no-cache-dir", "--only-binary=:all:", *source,
         "-r", str(dest / "requirements.txt")],
        "安装几何依赖（推荐 Python 3.11 x64，可用 --wheelhouse 指定离线包或 --lite 先试用）")
    run([*pip, "check"], "依赖完整性检查")
    run([*base, "-c", "import sys,numpy,scipy,build123d,OCP,manifold3d; "
         "assert sys.prefix != sys.base_prefix and abs(build123d.Box(1,1,1).volume-1)<1e-7"],
        "几何内核自检")


def install(args):
    if sys.version_info < (3, 11):
        raise ValueError("请使用 Python 3.11 或更新的版本运行。")
    root = args.target.expanduser().absolute()
    if linked(root) or (root / "SKILL.md").exists():
        raise ValueError("--target 应指向真实的 skills 根目录，请勿选择现有技能或链接。")
    dest = root.resolve() / "simplecam"
    if linked(dest) or dest in SOURCE.parents or dest == SOURCE or SOURCE in dest.parents:
        raise ValueError("目标指向源码或链接，请选择独立的 skills 根目录。")
    prior = dest.exists()
    if prior:
        if not (args.upgrade or args.uninstall):
            raise ValueError("SimpleCAM 目录已存在。如由此安装器创建，可添加 --upgrade。")
        require_owned(dest)
    elif args.uninstall:
        raise ValueError("该目录未安装 SimpleCAM。请核对 --target。")
    if args.uninstall:
        shutil.rmtree(dest)
        return {"status": "uninstalled", "path": str(dest)}
    wheels = args.wheelhouse.expanduser().resolve() if args.wheelhouse else None
    if wheels and (not wheels.is_dir() or dest in wheels.parents or wheels == dest):
        raise ValueError("--wheelhouse 需要独立的依赖轮子目录。")
    files = inventory(SOURCE)
    if not {"SKILL.md", "scripts/run.py", "requirements.txt"}.issubset(files):
        raise ValueError("缺少安装文件，请重新解压完整源码包。")
    profile = "lite" if args.lite else "geometry"
    dest.parent.mkdir(parents=True, exist_ok=True)
    # A venv must be created at its final path. Keep the previous copy until smoke tests pass.
    backup = None
    if prior:
        backup = Path(tempfile.mkdtemp(prefix=".simplecam-", dir=dest.parent)) / "previous"
        dest.rename(backup)
    created = False
    try:
        dest.mkdir()
        created = True
        skill = (SOURCE / "SKILL.md").read_bytes()
        for name in sorted(files.keys() - {"SKILL.md"}):
            (dest / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SOURCE / name, dest / name)
        if not args.lite:
            if not args.json:
                print("正在创建独立几何环境，首次安装可能需要几分钟。", flush=True)
            install_runtime(dest, wheels)
        record = {"owner": OWNER, "profile": profile, "files": files}
        (dest / MARKER).write_text(json.dumps(record, sort_keys=True), encoding="utf8")
        runner = dest / "scripts/run.py"
        version = run([sys.executable, "-I", "-B", str(runner), "--version"], "命令自检")
        (dest / "SKILL.md").write_bytes(skill)
        require_owned(dest)
    except BaseException:
        if created:
            shutil.rmtree(dest)
        if backup:
            backup.rename(dest)
            backup.parent.rmdir()
        raise
    if backup:
        shutil.rmtree(backup)
        backup.parent.rmdir()
    return {"status": "upgraded" if prior else "installed", "profile": profile,
            "version": version, "path": str(dest), "runner": str(runner)}


def main():
    # Agents often capture these instructions and the user's path through a pipe.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="安装 SimpleCAM，默认创建独立几何环境。")
    parser.add_argument("--target", type=Path, default=Path.home() / ".agents/skills",
                        help="技能根目录，默认 ~/.agents/skills")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--lite", action="store_true", help="仅安装纯 Python 入口，跳过几何库")
    mode.add_argument("--wheelhouse", type=Path, help="从本地 wheel 目录离线安装")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--upgrade", action="store_true", help="升级或修复已管理的安装")
    action.add_argument("--uninstall", action="store_true", help="仅卸载已管理的 SimpleCAM")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args()
    try:
        result = install(args)
    except (ValueError, OSError, shutil.Error) as exc:
        result = {"status": "error", "message": str(exc)}
    if args.json:
        print(json.dumps(result))
    elif result["status"] == "error":
        print("SimpleCAM · " + result["message"], file=sys.stderr)
    elif result["status"] == "uninstalled":
        print("已卸载 SimpleCAM。")
    else:
        label = "几何版" if result["profile"] == "geometry" else "轻量版"
        print(f"已安装 SimpleCAM {result['version']}（{label}）。新开一个会话，或运行自检")
        print(f'python -I -B "{result["runner"]}" doctor')
    return 1 if result["status"] == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
