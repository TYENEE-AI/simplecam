"""CAD-owner adapters. Only the local owner can opt into executing a source file."""
import json
import math
import os
from pathlib import Path
import re
from string import Template
import subprocess
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from .common import require, save, sha
from .intent import reference

_PROGRAMS = {"simplecad": "sca", "solidcraft": "solidcraft-cli", "text-to-cad": "cad"}
ENGINES = tuple(_PROGRAMS)
_ASSETS = Path(__file__).resolve().parents[2] / "assets" / "cad"
_ID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"


def executable(provider):
    """Look only for native launchers on absolute PATH entries, never in the case."""
    require(provider in ENGINES, "请选择 simplecad、solidcraft 或 text-to-cad。")
    name = _PROGRAMS[provider] + (".exe" if os.name == "nt" else "")
    for directory in os.get_exec_path():
        path = Path(directory.strip('"')) / name
        if path.is_absolute() and path.is_file() and os.access(path, os.X_OK):
            return str(path)
    raise ValueError(f"未找到 {name}。请安装所选 CAD 并在终端确认 {_PROGRAMS[provider]} --version。")


def _run(provider, folder, *args):
    program = executable(provider)
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    env["PYTHONUTF8"] = "1"
    try:
        proc = subprocess.run([program, *args], cwd=folder, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=360, env=env, shell=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"{provider} 无法启动或超时。请在终端检查 CAD 安装、权限和依赖。") from exc
    # cad run may print a private preview URL. Do not include subprocess output in errors.
    if proc.returncode:
        hint = {"simplecad": "用 sca run 检查笔记本和 sca export 的输入包。",
                "solidcraft": "用 solidcraft-cli run 检查命令或项目的特征树。",
                "text-to-cad": "运行 cad server status 检查权限、服务及版本，必要时执行 cad server start。"}
        raise ValueError(f"{provider} {args[0]} 失败（{proc.returncode}）。" + hint[provider])
    return proc.stdout.decode("utf-8", errors="replace")


def _new_folder(folder):
    path = Path(folder).absolute()
    try:
        path.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise ValueError(f"输出位置已存在，请为新版本选择新目录。{path.name}") from None
    return path.resolve()


def _check_container(path, member):
    # In particular, a JSON recipe renamed to .sc must not reach "run".
    try:
        with ZipFile(path) as archive:
            require(member in archive.namelist(), f"请提供包含 {member} 的原生 CAD 工程。")
    except BadZipFile:
        raise ValueError("需要已保存的 CAD 工程包，不能传入脚本或命令文件。") from None


def export_step(provider, folder, *, product):
    """Export one trusted, already-built CAD product into a new directory.

    product is a SimpleCAD package, SolidCraft project, or text-to-cad document
    UUID. Never accepts Python source, command recipes, or program paths.
    """
    require(provider in ENGINES, "未知 CAD 接口。")
    if provider == "text-to-cad":
        require(isinstance(product, str) and re.fullmatch(_ID, product),
                "请使用 cad run 返回的文档 UUID。")
        args = ["model", "export", product, "model.step", "--json"]
    else:
        suffix = ".scadpkg" if provider == "simplecad" else ".sc"
        source = Path(product).resolve()
        require(source.suffix.lower() == suffix and source.is_file(), f"请提供已建模的 {suffix} 文件。")
        before = sha(source)
        if provider == "simplecad":
            _check_container(source, "package.json")
            args = ["export", str(source), "--format", "step", "--output-dir", ".",
                    "--output", "step=model.step"]
        else:
            _check_container(source, "document.json")
            args = ["run", str(source), "--out", "model.step", "--validation", "each_feature"]
    path = _new_folder(folder)
    _run(provider, path, *args)
    if provider != "text-to-cad":
        require(before == sha(source), "CAD 源文件在导出期间发生变化，请重新导出。")
    step = path / "model.step"
    require(step.is_file() and not step.is_symlink() and step.stat().st_size > 0,
            "CAD 未生成新的 STEP 文件。")
    with step.open("rb") as stream:
        require(b"ISO-10303-21;" in stream.read(256), "CAD 输出缺少 STEP 文件头。")
    return reference(step)


def _render(name, **params):
    return Template((_ASSETS / name).read_text(encoding="utf-8")).substitute(params)


def build_owned(provider, folder, *, source):
    """Execute one TRUSTED standalone CAD source, called directly by its owner.

    This is equivalent to running code locally, NOT a sandbox. Never bind source
    to a work order, case, or an unsigned recommendation. Snapshot it per revision.
    """
    require(provider in ENGINES, "未知 CAD 接口。")
    original = Path(source).resolve()
    name = "recipe.json" if provider == "solidcraft" else "model.py"
    require(original.is_file() and original.suffix.lower() == Path(name).suffix,
            f"请明确指定受信的单文件 CAD 源文件（{Path(name).suffix}）。")
    before = sha(original)
    folder = _new_folder(folder)
    snapshot = folder / name
    snapshot.write_bytes(original.read_bytes())
    require(sha(snapshot) == before, "CAD 源在复制时发生变化，请重新构建。")
    if provider == "simplecad":
        product = folder / "model.scadpkg"
        _run(provider, folder, "run", name, "--no-cache", "--out", product.name)
        refs = dict(native=reference(snapshot), package=reference(product))
    elif provider == "solidcraft":
        product = folder / "model.sc"
        _run(provider, folder, "run", name, "--param-check", "strict", "--save", product.name)
        refs = dict(native=reference(product), recipe=reference(snapshot))
    else:
        raw = _run(provider, folder, "run", "--no-project", "--no-config", name)
        ids = re.findall(rf"(?m)^[ \t]*id:[ \t]*({_ID})[ \t\r]*$", raw)
        require(len(ids) == 1, "cad run 未返回唯一文档 ID，请检查 CAD 版本。")
        product = ids[0]
        refs = dict(native=reference(snapshot))
    refs["step"] = export_step(provider, folder / "exchange", product=product)
    require(sha(snapshot) == sha(original) == before, "CAD 源在构建期间发生变化，请重新构建。")
    return refs


def _demo_source(provider, folder, dims):
    """The demo is just one trusted CAD source generator."""
    source = folder / "model.py"
    if provider == "simplecad":
        source.write_text(_render("simplecad.py.in", **dims), encoding="utf-8")
    elif provider == "solidcraft":
        recipe = json.loads(_render("solidcraft.json.in", cut_base=dims["base"]-1, **dims))
        if not dims["bore"]:
            # A solid pin has neither a bore parameter nor a subtractive feature.
            recipe["commands"] = [cmd for cmd in recipe["commands"]
                                  if cmd["params"].get("name") not in ("Bore_mm", "Bore")]
        source = folder / "recipe.json"
        save(source, recipe)
    else:
        bore = dims["bore"]
        expr = f'model.param("bore_mm", {bore}, unit="mm")' if bore else "0.0"
        source.write_text(_render("text-to-cad.py.in", bore_expr=expr, **dims), encoding="utf-8")
    return source


def _verify_demo(step, outer, height, base, bore):
    """Read the exported solid, including the actual cylindrical interfaces."""
    import build123d as bd
    shape = bd.import_step(step)
    expected = math.pi * height * (outer**2 - bore**2) / 4
    require(len(shape.solids()) == 1 and shape.is_valid and
            math.isclose(shape.volume, expected, rel_tol=1e-6), "STEP 实体数量、有效性或体积不符。")
    box = shape.bounding_box()
    require(abs(box.min.Z - base) < 1e-5 and abs(box.max.Z - base - height) < 1e-5,
            "STEP 轴向位置不符。")
    diameters = set()
    for face in shape.faces():
        if face.geom_type == bd.GeomType.CYLINDER:
            axis = face.axis_of_rotation
            require(abs(axis.direction.Z) > 1 - 1e-8 and
                    math.hypot(axis.position.X, axis.position.Y) < 1e-5, "STEP 圆柱轴线不符。")
            diameters.add(round(2 * face.radius, 5))
    require(diameters == {round(d, 5) for d in (outer, bore) if d}, "STEP 内外径不符。")


def build_demo(provider, folder, *, part="sleeve", bore_mm=5.0):
    """One component in assembly coordinates. No configurable commands or templates."""
    require(provider in ENGINES, "未知 CAD 接口。")
    require(part in ("pin", "sleeve"), "示例零件只能是 pin 或 sleeve。")
    require(type(bore_mm) in (int, float) and 0 < bore_mm < 14, "孔径应大于 0 且小于外径 14 mm。")
    require(part == "sleeve" or bore_mm == 5.0, "示例标准销尺寸固定。")
    dims = (dict(outer=14.0, height=8.0, base=0.0, bore=float(bore_mm)) if part == "sleeve"
            else dict(outer=5.0, height=16.0, base=-4.0, bore=0.0))
    path = Path(folder)
    path.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path) as temporary:
        source = _demo_source(provider, Path(temporary), dict(part=part, **dims))
        refs = build_owned(provider, path / part, source=source)
    _verify_demo(refs["step"]["file"], **dims)
    return refs
