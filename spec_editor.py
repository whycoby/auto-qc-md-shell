# -*- coding: utf-8 -*-
"""美的 GSC 送货检验 · 物料检验规格编辑器（独立桌面程序，入口/兼容层）

用途:
    按库存组织维护物料的检验行规格（数值范围 lo~hi / 位数 / NA / 固定值），
    可直接修改、新增或删除物料与行规格；可管理库存组织/脚本集、从平台拉取库存组织、
    只读查看平台计量校验项目并写回本地存档。保存时统一校验并重算统计，生成/更新
    midea_inspection.exe 使用的 material_specs.json。

    模块拆分（原单文件拆为 5 个模块，本文件只做统一导出与入口兼容）：
      editor_core.py         常量、纯逻辑校验、配置读写、存档/导出接口、公共小工具
      editor_batch.py        后台调用 midea_inspection.exe、并行批次拉取与进程清理
      editor_dialogs.py      新增物料/组织/脚本集/平台组织等弹窗
      editor_items_panel.py  右栏 ItemsPanel（平台计量校验项目面板与批量拉取调度）
      editor_app.py          SpecEditorApp 主界面、open_embedded 与 main
      spec_editor.py         统一导出/入口兼容层（旧代码 `import spec_editor as se` 不变）

运行:
    python spec_editor.py [配置文件路径]
    spec_editor.exe [配置文件路径]      （默认打开同目录 material_specs.json）
"""
import sys
import types
from pathlib import Path

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

import editor_core as _editor_core            # noqa: E402
import editor_core_validate as _editor_core_validate  # noqa: E402
import editor_core_config as _editor_core_config  # noqa: E402
import editor_batch as _editor_batch          # noqa: E402
import editor_dialogs as _editor_dialogs      # noqa: E402
import editor_dialogs_base as _editor_dialogs_base  # noqa: E402
import editor_dialogs_material as _editor_dialogs_material  # noqa: E402
import editor_dialogs_org as _editor_dialogs_org  # noqa: E402
import editor_dialogs_set as _editor_dialogs_set  # noqa: E402
import editor_items_panel as _editor_items_panel  # noqa: E402
import editor_items_panel_ui as _editor_items_panel_ui  # noqa: E402
import editor_items_panel_fetch as _editor_items_panel_fetch  # noqa: E402
import editor_items_panel_batch as _editor_items_panel_batch  # noqa: E402
import editor_items_panel_tools as _editor_items_panel_tools  # noqa: E402
import editor_app as _editor_app              # noqa: E402

_SUBMODULES = (_editor_core, _editor_core_validate, _editor_core_config, _editor_batch, _editor_dialogs,
               _editor_dialogs_base, _editor_dialogs_material,
               _editor_dialogs_org, _editor_dialogs_set, _editor_items_panel,
               _editor_items_panel_ui, _editor_items_panel_fetch,
               _editor_items_panel_batch, _editor_items_panel_tools, _editor_app)


class _CompatModule(types.ModuleType):
    """旧代码/自检会通过 `se.X = ...` 替换本模块里的函数或全局变量（如 BackgroundJob、
    CREDENTIALS_PATH），这里同步写回实际定义所在子模块，保持原有 monkeypatch 行为不变。"""

    def __setattr__(self, name, value):
        super().__setattr__(name, value)
        for _m in _SUBMODULES:
            if name in vars(_m):
                setattr(_m, name, value)


sys.modules[__name__].__class__ = _CompatModule


def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    for mod in _SUBMODULES:
        if name in vars(mod):
            return vars(mod)[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    names = set(globals())
    for mod in _SUBMODULES:
        names.update(k for k in vars(mod) if not k.startswith("__"))
    return sorted(names)


if __name__ == "__main__":
    sys.exit(_editor_app.main())
