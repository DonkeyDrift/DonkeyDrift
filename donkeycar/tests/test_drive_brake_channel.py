"""刹车通道端到端行为校验（不只是字符串存在性）。

背景（AGENTS.md 教训）：Vehicle 主循环按位置解包 `run_threaded(*inputs)`
并用 Memory 按位置配对 outputs，`validate_input_arity` 只查个数、查不出
语义错位——曾因少接一个通道把 reset_car 送进 reconnect。本文件对刹车
通道做真实行为验证，而非只断言键名存在：

1. bridge 层：真实 DriveApiBridge 收到 brake 后，run_threaded 第 3 位返回
   该值（其余位不受影响）。
2. 模板层：把模板里 DriveMode 的真实源码 exec 出来，按 V.add 登记的
   inputs/outputs 位置解包调用，断言 user / local_angle / local_pilot
   三种模式下 brake 都流向正确的输出位。
3. 接线层：每个模板 / mycar 的 ctr outputs 与 bridge 返回元组长度一致，
   且 DriveMode 的 inputs 数量与 run 签名参数数量一致。
"""
import ast
import inspect
import os
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from donkeycar.parts.drive_api_bridge import DriveApiBridge

REPO = Path(__file__).resolve().parents[2]
TEMPLATES = REPO / "donkeycar" / "templates"

EXPECTED_CTR_OUTPUTS = [
    "user/throttle",
    "user/brake",
    "user/mode",
    "recording",
    "web/buttons",
    "reconnect_simulator",
    "car/mode_cmd",
    "reset_car",
    "restart_race",
]

# 判定 ctr outputs 时用的锚点键（各模板首个驾驶通道键名不同：angle / steering）
BRIDGE_ANCHOR = "reconnect_simulator"


def _parse(path: Path):
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    adds = []
    assigns = {}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "V"
            and node.func.attr == "add"
        ):
            adds.append(node)
        elif (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, (ast.List, ast.Tuple))
        ):
            try:
                assigns.setdefault(node.targets[0].id, []).append(
                    (node.lineno, ast.literal_eval(node.value)))
            except Exception:
                continue
    return source, tree, adds, assigns


def _first_arg_name(call):
    arg = call.args[0]
    if isinstance(arg, ast.Name):
        return arg.id
    if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name):
        return arg.func.id
    return None


def _kw(call, name, assigns):
    for kw in call.keywords:
        if kw.arg != name:
            continue
        value = kw.value
        if isinstance(value, (ast.List, ast.Tuple)):
            return ast.literal_eval(value)
        if isinstance(value, ast.Name):
            prior = [v for ln, v in assigns.get(value.id, []) if ln < value.lineno]
            if prior:
                return prior[-1]
    return None


def _bridge_outputs(adds, assigns):
    for c in adds:
        if _first_arg_name(c) != "ctr":
            continue
        outputs = _kw(c, "outputs", assigns)
        if outputs and BRIDGE_ANCHOR in outputs:
            return outputs
    raise AssertionError("未找到 DriveApiBridge 的 V.add(ctr, ...)")


def _drivemode_wiring(adds, assigns):
    for c in adds:
        if _first_arg_name(c) != "DriveMode":
            continue
        return _kw(c, "inputs", assigns), _kw(c, "outputs", assigns)
    raise AssertionError("未找到 V.add(DriveMode(...), ...)")


def _load_drive_mode(source, tree):
    """exec 模板里 DriveMode 类的真实源码；simulator.py 的 run 引用外层 cfg。"""
    node = next(
        (n for n in ast.walk(tree)
         if isinstance(n, ast.ClassDef) and n.name == "DriveMode"),
        None,
    )
    assert node is not None, "模板中找不到 DriveMode 类"
    snippet = textwrap.dedent(ast.get_source_segment(source, node))
    ns = {"cfg": SimpleNamespace(AI_THROTTLE_MULT=2.0)}
    exec(compile(snippet, "<template DriveMode>", "exec"), ns)
    return ns["DriveMode"]


def _instantiate(cls):
    try:
        return cls(2.0)          # complete.py / manage.py：__init__(ai_throttle_mult)
    except TypeError:
        return cls()             # simulator.py：无 __init__，run 读外层 cfg


def _resolve_channel(name, outputs):
    """按 DriveMode outputs 顺序把某个输出键解析成 run 的返回下标。"""
    return outputs.index(name)


TEMPLATE_FILES = {
    "simulator": TEMPLATES / "simulator.py",
    "complete": TEMPLATES / "complete.py",
}

# 仓库外由模板生成的 mycar/manage.py 不会随模板更新，若存在也一并校验（CI 下跳过）
_mycar = Path(os.environ.get("DONKEY_CAR_DIR") or "~/mycar").expanduser() / "manage.py"
if _mycar.exists():
    TEMPLATE_FILES["mycar"] = _mycar


@pytest.fixture(params=sorted(TEMPLATE_FILES))
def template(request):
    path = TEMPLATE_FILES[request.param]
    source, tree, adds, assigns = _parse(path)
    inputs, outputs = _drivemode_wiring(adds, assigns)
    return SimpleNamespace(
        name=request.param, path=path, source=source,
        inputs=inputs, outputs=outputs,
        instance=_instantiate(_load_drive_mode(source, tree)),
        bridge_outputs=_bridge_outputs(adds, assigns),
    )


def test_bridge_returns_brake_at_third_position():
    """真实 DriveApiBridge：brake 必须落在 run_threaded 返回元组第 3 位。"""
    bridge = DriveApiBridge(auto_start=False, video_transport="mjpeg")
    bridge.connected = False
    bridge.last_car_state = time.time()  # 抑制周期性 car_state 上报（与既有测试同法）

    bridge._handle_message({"angle": 0.1, "throttle": 0.2, "brake": 0.7})
    outputs = bridge.run_threaded(img_arr=None, num_records=0, mode="user", recording=False)

    assert len(outputs) == 10, f"run_threaded 应为 10 元组，实际 {len(outputs)}: {outputs}"
    assert outputs[0] == 0.1 and outputs[1] == 0.2, f"angle/throttle 位错: {outputs}"
    assert outputs[2] == pytest.approx(0.7), f"brake 未落在第 3 位: {outputs}"


def test_drivemode_brake_routing_all_modes(template):
    """按模板 inputs 位置解包调用真实 DriveMode.run，断言 brake 流向正确。"""
    inputs = template.inputs
    assert inputs, f"{template.name}: DriveMode 缺少 inputs"

    # 通道 -> 哨兵值（angle/steering 两种命名都给，取 inputs 里实际出现的）
    sentinel = {
        "user/mode": "user",
        "user/angle": 0.11, "user/steering": 0.11,
        "user/throttle": 0.22,
        "user/brake": 0.33,
        "pilot/angle": 0.44, "pilot/steering": 0.44,
        "pilot/throttle": 0.55,
        "pilot/brake": 0.66,
    }
    # run 签名参数数量必须与 inputs 数量一致（否则位置解包会静默错位）
    params = [
        p for p in inspect.signature(template.instance.run).parameters
        if p != "self"
    ]
    assert len(params) == len(inputs), (
        f"{template.name}: inputs({len(inputs)}) 与 run 参数({len(params)}) 数量不一致"
        f"；inputs={inputs} params={params}"
    )

    run = template.instance.run
    out_steer = _resolve_channel(
        "steering" if "steering" in template.outputs else "angle", template.outputs)
    out_thr = _resolve_channel("throttle", template.outputs)
    out_brk = _resolve_channel("brake", template.outputs)
    assert template.outputs[out_brk] == "brake" and out_brk == 2, (
        f"{template.name}: DriveMode 的 brake 必须是第 3 个输出，实际 outputs={template.outputs}"
    )

    # user 模式：三者全用用户输入
    sentinel["user/mode"] = "user"
    out = run(*(sentinel[ch] for ch in inputs))
    assert out[out_steer] == 0.11 and out[out_thr] == 0.22 and out[out_brk] == 0.33, (
        f"{template.name}: user 模式 brake 未透传，out={out}"
    )

    # local_angle 模式：pilot 转向 + 用户油门/刹车（刹车必须仍来自用户）
    sentinel["user/mode"] = "local_angle"
    out = run(*(sentinel[ch] for ch in inputs))
    assert out[out_steer] == 0.44 and out[out_thr] == 0.22 and out[out_brk] == 0.33, (
        f"{template.name}: local_angle 模式 brake 应取用户值，out={out}"
    )

    # local_pilot 模式：pilot 转向/油门（×mult）/刹车
    sentinel["user/mode"] = "local_pilot"
    out = run(*(sentinel[ch] for ch in inputs))
    assert out[out_steer] == 0.44, f"{template.name}: local_pilot 转向错，out={out}"
    assert out[out_thr] == pytest.approx(0.55 * 2.0), f"{template.name}: 油门未乘 mult，out={out}"
    assert out[out_brk] == 0.66, f"{template.name}: local_pilot brake 应取 pilot 值，out={out}"


def test_drivemode_inputs_are_exact(template):
    """DriveMode inputs 必须精确包含两路 brake（user/brake、pilot/brake）。"""
    assert template.inputs == [
        "user/mode", "user/angle", "user/throttle", "user/brake",
        "pilot/angle", "pilot/throttle", "pilot/brake",
    ], f"{template.name}: DriveMode inputs 错位: {template.inputs}"


def test_ctr_outputs_align_for_template(template):
    """ctr outputs 必须与 bridge 返回元组长度一致且含 user/brake。"""
    outputs = template.bridge_outputs
    assert "user/brake" in outputs, f"{template.name}: ctr outputs 缺 user/brake: {outputs}"
    arity = _bridge_return_arity()
    assert len(outputs) == arity, (
        f"{template.name}: ctr outputs({len(outputs)}) 与 bridge 返回元组({arity}) 长度不一致"
    )
    assert outputs.index("user/brake") == 2, (
        f"{template.name}: user/brake 必须对应第 3 个返回值，实际 index={outputs.index('user/brake')}"
    )
    # 除首个驾驶通道键名（angle/steering）外，其余 8 位必须与规范一致
    assert outputs[1:] == EXPECTED_CTR_OUTPUTS, f"{template.name}: ctr outputs 后半段错位: {outputs}"


def _bridge_return_arity():
    bridge_src = (REPO / "donkeycar" / "parts" / "drive_api_bridge.py").read_text(encoding="utf-8")
    tree = ast.parse(bridge_src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "run_threaded":
            returns = [n for n in ast.walk(node) if isinstance(n, ast.Return)
                       and isinstance(n.value, ast.Tuple)]
            assert returns, "run_threaded 没有返回元组"
            return len(returns[-1].value.elts)
    raise AssertionError("drive_api_bridge.py 中找不到 run_threaded")
