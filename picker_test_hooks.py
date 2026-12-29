# -*- coding: utf-8 -*-
"""启动界面自动化测试钩子（仅在设置 MIDEA_PICK_AUTO 环境变量时由主程序延迟导入）。

从 midea_inspection.py 拆出，避免测试分支长期留在生产界面函数 _org_picker 里。
不设置环境变量时不会加载本模块，正常使用无影响。
"""
import os


def install(root, auto, ctx):
    """按 MIDEA_PICK_AUTO 的取值在 root 上安排一次自动操作。
    auto: "ok:INV_X07,INV_X05" / "ok:INV_X07|mode=fill|item=...|max=0" /
          "ok:INV_X07|mode=live|loop=1"（挂机模式） /
          "cancel" / "edit|orgs=INV_X01[|mode=..|max=..|item=..|loop=..]"；
    ctx: 主程序传入的界面变量与回调字典。"""
    tokens = [t.strip() for t in auto.split("|") if t.strip()]
    action = tokens[0] if tokens else ""
    opts = {}
    for t in tokens[1:]:
        k, _, v = t.partition("=")
        opts[k.strip().lower()] = v.strip()
    act, _, arg = action.partition(":")
    act = act.strip().lower()
    interactive = ctx["interactive"]
    mode_var = ctx["mode_var"]
    max_var = ctx["max_var"]
    item_var = ctx["item_var"]
    loop_var = ctx.get("loop_var")
    parallel_var = ctx.get("parallel_var")
    on_mode_change = ctx["on_mode_change"]
    cb_widgets = ctx["cb_widgets"]
    refresh = ctx["refresh"]
    on_run = ctx["on_run"]
    on_edit_spec = ctx["on_edit_spec"]
    on_cancel = ctx["on_cancel"]
    run_btn = ctx["run_btn"]
    parse_org_list = ctx["parse_org_list"]
    MODE_STYLES = ctx["MODE_STYLES"]

    def _set_launch_opts():
        if not interactive:
            return
        if opts.get("mode") in MODE_STYLES:
            mode_var.set(opts["mode"])
        if "max" in opts:
            try:
                max_var.set(int(opts["max"]))
            except ValueError:
                pass
        if "item" in opts:
            item_var.set(opts["item"])
        if "loop" in opts and loop_var is not None:
            loop_var.set(str(opts["loop"]).strip().lower() in ("1", "true", "yes", "on"))
        if "parallel" in opts and parallel_var is not None:
            parallel_var.set(opts["parallel"])
        on_mode_change()

    def _auto_click():
        if act == "cancel":
            on_cancel()
            return
        if act == "edit":
            # 先按 orgs= 勾选，再点「编辑规格表」；编辑器自动关闭返回后取消退出
            _set_launch_opts()
            for o in parse_org_list(opts.get("orgs") or arg):
                if o in cb_widgets:
                    cb_widgets[o].invoke()
            refresh()
            on_edit_spec()
            on_cancel()
            return
        if act in ("ok", "run"):
            _set_launch_opts()
            for o in parse_org_list(opts.get("orgs") or arg):
                if o in cb_widgets:
                    cb_widgets[o].invoke()
            refresh()
            try:
                hold = max(0, int(os.environ.get("MIDEA_PICK_AUTO_HOLD_MS") or 0))
            except ValueError:
                hold = 0

            def _auto_run():
                if str(run_btn["state"]) == "disabled":
                    on_cancel()
                else:
                    run_btn.invoke()

            root.after(hold, _auto_run)

    try:
        delay = max(0, int(os.environ.get("MIDEA_PICK_AUTO_DELAY_MS") or 350))
    except ValueError:
        delay = 350
    root.after(delay, _auto_click)
