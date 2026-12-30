"""Launch SimpleCAM in its own interpreter without changing the project directory."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# -I omits the script directory. Expose only the trusted CLI's own modules.
BOOT = """
import json, os, sys, runpy
from pathlib import Path
# Keep the Python CLI's output separate from native CAD diagnostics on fd 1.
# Only change the isolated worker's file descriptors, never the host's.
if sys.stdout is not None and sys.stderr is not None:
    sys.stdout = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
cli = Path(sys.argv.pop(1))
sys.path.insert(0, str(cli.parent))
sys.argv[0] = str(cli)
try:
    runpy.run_path(str(cli), run_name='__main__')
except ModuleNotFoundError as exc:
    print(json.dumps(dict(error=f"SimpleCAM 缺少 {exc.name}。", reason="missing_dependency",
                          next_step="请使用 Python 3.11 重跑 install.py --upgrade 安装几何环境。",
                          physical_release=False), ensure_ascii=False))
    sys.exit(2)
"""


def fail(reason, error, action):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf8")
    print(json.dumps(dict(error=error, reason=reason, next_step=action, physical_release=False),
                     ensure_ascii=False))
    return 2


def main():
    marker = ROOT / ".simplecam-install.json"
    python = Path(sys.executable)
    flags = ["-I", "-B", "-X", "utf8"]
    if marker.exists():
        try:
            profile = json.loads(marker.read_text(encoding="utf8"))["profile"]
            if profile not in ("geometry", "lite"):
                raise ValueError
        except (OSError, ValueError, TypeError, KeyError):
            return fail("invalid_install", "安装记录已损坏。", "请保留原目录并重新安装到空目录。")
        if profile == "geometry":
            python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            if not python.is_file() or not (ROOT / ".venv/pyvenv.cfg").is_file():
                return fail("missing_venv", "找不到独立环境。", "请重新运行 install.py --upgrade。")
        else:
            command = sys.argv[1] if len(sys.argv) > 1 else ""
            help_only = {"-h", "--help"}.intersection(sys.argv[2:])
            if command in ("demo", "inspect", "receive") and not help_only:
                return fail("geometry_required", "此操作需要几何环境。",
                            "请用原安装包运行 install.py --upgrade，或先用 setup 填写制造条件。")
            flags.append("-S")
    return subprocess.call([str(python), *flags, "-c", BOOT,
                            str(ROOT / "scripts/simplecam_cli.py"), *sys.argv[1:]])


if __name__ == "__main__":
    sys.exit(main())
