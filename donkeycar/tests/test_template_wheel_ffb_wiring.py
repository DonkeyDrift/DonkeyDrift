"""complete.py 模板给 WheelFfb 注册的守护断言（MEMORY 教训 5：静默失败靠断言兜底）。

锁三件事：

1. **注册位置只在 add_simulator（gym 分支）**——真车分支没有 gym 遥测；
   后续若给真车分支加力反馈，需另接 MUS4 遥测适配器并同步更新本测试。
2. **不带 inputs/outputs**——WheelFfb 不参与 Memory 元组契约（8→9 元组
   静默截断教训：一旦有人给它加 outputs，必须同步所有存量 manage.py）。
3. **threaded part 契约**——run_threaded 零参数（无位置错位空间）+ update/shutdown 存在。
"""
import ast
import inspect
from pathlib import Path

from donkeydrifter.parts.wheel_ffb import WheelFfb

TEMPLATE = Path(__file__).resolve().parents[2] / "donkeycar" / "templates" / "complete.py"


def _wheel_ffb_add_nodes(tree):
    """所有 V.add(WheelFfb(...), ...) 调用节点。"""
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'add'):
            continue
        if not node.args:
            continue
        arg0 = node.args[0]
        if isinstance(arg0, ast.Call) and getattr(arg0.func, 'id', None) == 'WheelFfb':
            found.append(node)
    return found


def test_wheel_ffb_registered_only_inside_add_simulator():
    source = TEMPLATE.read_text(encoding='utf-8')
    tree = ast.parse(source)
    all_adds = _wheel_ffb_add_nodes(tree)
    assert all_adds, 'complete.py 中找不到 V.add(WheelFfb(...))'

    in_simulator = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == 'add_simulator':
            in_simulator = _wheel_ffb_add_nodes(node)
            break
    assert in_simulator, 'V.add(WheelFfb(...)) 必须注册在 add_simulator（gym 分支）内'
    assert len(all_adds) == len(in_simulator), (
        'V.add(WheelFfb(...)) 只允许出现在 add_simulator 内（真车分支需先接遥测适配器）'
    )


def test_wheel_ffb_add_has_no_memory_io():
    """无 inputs/outputs：不给 Memory 元组契约加压力（位置错位=静默截断）。"""
    tree = ast.parse(TEMPLATE.read_text(encoding='utf-8'))
    for node in _wheel_ffb_add_nodes(tree):
        kw_args = {kw.arg for kw in node.keywords}
        assert 'outputs' not in kw_args, (
            'WheelFfb 不得注册 outputs：加输出必须同步所有存量 manage.py 的元组契约'
        )
        assert 'inputs' not in kw_args
        assert kw_args == {'threaded'}, f'仅允许 threaded 关键字，实际: {kw_args}'
        threaded = next(kw for kw in node.keywords if kw.arg == 'threaded')
        assert threaded.value.value is True


def test_wheel_ffb_threaded_part_contract():
    """threaded part 契约：run_threaded 零参数（无位置错位空间）、update/shutdown 就位。"""
    params = [p.name for p in inspect.signature(WheelFfb.run_threaded).parameters.values()
              if p.name != 'self']
    assert params == [], f'run_threaded 必须零参数（无 inputs 通道），实际: {params}'
    assert callable(getattr(WheelFfb, 'update', None))
    assert callable(getattr(WheelFfb, 'shutdown', None))
