"""Probe the local kernel and discover optional tools without launching them."""
import importlib
import json
import os
import shutil
import sys
from pathlib import Path
from . import __version__
from .cad_providers import ENGINES, executable
from .manufacture import interpreter


def _geometry():
    missing = []
    for name in ("numpy", "scipy", "manifold3d", "OCP", "build123d"):
        try:
            importlib.import_module(name)
        except Exception as error:
            missing.append({"module": name, "error": type(error).__name__})
    if not missing:
        try:
            import build123d
            if abs(build123d.Box(1, 1, 1).volume - 1) > 1e-7:
                raise ValueError("unexpected test volume")
        except Exception as error:
            missing.append({"module": "build123d.Box", "error": type(error).__name__})
    return {"available": not missing, "failures": missing}


def _tools():
    paths = {}
    for provider in ENGINES:
        try:
            paths[provider] = bool(executable(provider))
        except (ValueError, OSError):
            paths[provider] = False
    try:
        py = interpreter()
        dfm = bool(shutil.which(py))
    except (ValueError, ImportError, OSError):
        dfm = False
    home = Path(os.getenv("SIMPLECAE_HOME", Path.home() / ".codex/skills/simplecae"))
    default_py = home / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    cae = ((home / "scripts/simplecae_cli.py").is_file()
           and Path(os.getenv("SIMPLECAE_PY") or default_py).is_file())
    slicers = [name for name in ("bambu-studio", "orca-slicer", "prusa-slicer", "BambuStudio")
               if shutil.which(name)]
    return {**paths, "dfm_python": dfm, "simplecae": cae, "slicers": slicers}


def inspect():
    """Return a path-free JSON record. External tools are only discovered, never run."""
    marker = Path(__file__).resolve().parents[2] / ".simplecam-install.json"
    profile = json.loads(marker.read_text(encoding="utf8"))["profile"] if marker.exists() else "source"
    # A deliberate lite install skips the geometry libraries.
    geometry = {"available": False, "failures": []} if profile == "lite" else _geometry()
    if geometry["available"]:
        state = "geometry"
        action = "几何内核可用。请提供零件和制造条件。"
    elif profile == "geometry":
        state = "repair"
        action = "几何环境异常，请用原安装包重新运行 install.py --upgrade。"
    else:
        state = "lite"
        action = "可先整理制造需求。几何检查需要用原安装包运行 install.py --upgrade。"
    return {"version": __version__, "status": state, "profile": profile,
            "python": ".".join(map(str, sys.version_info[:3])),
            "isolated": bool(sys.flags.isolated),
            "geometry": geometry, "tools": _tools(), "external_tools_tested": False,
            "next_step": action, "physical_release": False}
