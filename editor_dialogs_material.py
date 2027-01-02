# -*- coding: utf-8 -*-
"""规格编辑器对话框：新增/编辑物料弹窗 AddMaterialDialog。"""
import copy, re
from collections import OrderedDict
import tkinter as tk
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from editor_core import (
    AMBER, BG, BLUE, BLUE_HOVER,
    BORDER, BTN_HOVER_BG, CARD, CARD_ALT,
    CODE_RE, DANGER, DELIVERY_STATUS_LABELS, GREEN,
    HINT, INK, LINE, MODES,
    MODE_LABELS, MUTED, ORG_CODE_RE, ORG_DEFAULT_SKIP,
    ORG_PULL_SKIP_REASON, RED_BG, SET_DEFAULT_SOURCE, SET_NAME_MAX,
    SOFT_BG, TEXT2, WHITE, _apply_window_icon,
    _wrapped_label, classify_platform_orgs, config_orgs_missing_on_platform, make_org_info,
    make_set_obj, validate_org_fields, validate_set_fields,
)
from editor_batch import (
    BackgroundJob, fetch_platform_orgs_via_inspection, resolve_inspection_command,
)

# ---------------------------------------------------------------- 新增 / 编辑物料对话框
from editor_dialogs_base import (
    BaseDialog, _dialog_buttons, _form_entry, _form_label, _ghost_btn, _primary_btn, _measure_px, _wrap_text_px,
)


class AddMaterialDialog(BaseDialog):
    def __init__(self, parent, fam, mono, materials, current_mat, current_code, edit_code=None):
        self._materials = materials
        self._current_mat = current_mat
        self._current_code = current_code
        self._edit_code = edit_code
        self._editing = edit_code is not None and edit_code in materials
        if edit_code is not None and not self._editing:
            self._edit_code = None
        super().__init__(parent, "编辑物料" if self._editing else "新增物料",
                         min_w=430, resizable=False)
        existing = materials.get(self._edit_code) if self._editing else None

        desc = (
            "修改物料编码或模式；点「保存」后仅修改内存，保存配置后才写入文件。"
            if self._editing else
            "填写物料编码、模式并勾选是否从平台摘取，点「添加」一次完成；草稿仅写入内存，保存配置后才写入文件。"
        )
        body, form = self._build_dialog_body(
            fam, "编辑物料" if self._editing else "新增物料", desc, wrap=430, grid_weight=False)
        self._init_vars(existing)
        self._build_code_field(form, fam)
        self._build_mode_field(form, fam)
        self._build_copy_fields(form, fam)

        self.err_lbl = _wrapped_label(body, text="", bg=CARD, fg=DANGER, font=(fam, 10), justify="left",
                                      anchor="w", wraplength=372)
        self.err_lbl.pack(fill="x", pady=(6, 8))
        self.ok_btn = _dialog_buttons(body, fam, "保存" if self._editing else "添加", self._submit, self._cancel)

        self.mode_var.trace_add("write", self._on_mode_change)
        self._on_mode_change()
        self._finish_dialog(on_enter=self._submit)

    def _init_vars(self, existing):
        """按新增/编辑初始化输入变量：编辑时回填原编码与模式；新增默认正常填表并勾选摘取。"""
        if self._editing:
            self.code_var = tk.StringVar(master=self, value=self._edit_code)
            self.mode_var = tk.StringVar(
                master=self, value=MODE_LABELS.get(existing.get("mode"), MODE_LABELS["fill"]))
        else:
            self.code_var = tk.StringVar(master=self, value="")
            self.mode_var = tk.StringVar(master=self, value=MODE_LABELS["fill"])
        self.copy_var = tk.BooleanVar(master=self, value=False)
        self.fetch_var = tk.BooleanVar(master=self, value=True)

    def _build_code_field(self, form, fam):
        """物料编码输入行（第 0–2 行）：标签、输入框与位数提示。"""
        _form_label(form, 0, "物料编码 *", fam)
        wrapf, self.code_entry = _form_entry(form, self.code_var, fam, width=30)
        wrapf.grid(row=1, column=0, sticky="ew")
        code_hint = ("6–24 位数字（现有物料均为 14 位）；改名后原行规格保留在新编码下"
                     if self._editing else "6–24 位数字（现有物料均为 14 位）")
        tk.Label(form, text=code_hint, bg=CARD, fg=MUTED, font=(fam, 10)).grid(
            row=2, column=0, sticky="w", pady=(2, 8))

    def _build_mode_field(self, form, fam):
        """模式下拉框（第 3–5 行）：只读，选项为 MODE_LABELS 的中文名。"""
        _form_label(form, 3, "模式", fam)
        self.mode_combo = ttk.Combobox(
            form, textvariable=self.mode_var, state="readonly", values=[MODE_LABELS[m] for m in MODES],
            font=(fam, 11), style="Spec.TCombobox", width=28,
        )
        self.mode_combo.grid(row=4, column=0, sticky="ew")
        tk.Label(
            form, bg=CARD, fg=MUTED, font=(fam, 10), justify="left",
            text="正常填表=按行规格填写；纯提交=无测量项；空操作=不填不提交",
        ).grid(row=5, column=0, sticky="w", pady=(2, 8))

    def _build_copy_fields(self, form, fam):
        """第 6–7 行：编辑时显示改名说明；新增时显示「复制当前物料行规格」与「同时从平台摘取」勾选框。"""
        self.copy_cb = None
        if self._editing:
            tk.Label(
                form, bg=CARD, fg=MUTED, font=(fam, 10), justify="left", anchor="w",
                text="改名仅替换物料编码；同一脚本集内编码不能重复。",
            ).grid(row=6, column=0, sticky="w", pady=(0, 4))
            return
        copy_text = "复制当前物料的行规格（独立副本）"
        if self._current_mat is not None:
            n_rows = len(self._current_mat.get("rows") or [])
            copy_text = f"复制物料 {self._current_code} 的全部行规格（{n_rows} 行，独立副本）"
        self.copy_cb = tk.Checkbutton(
            form, text=copy_text, variable=self.copy_var, bg=CARD, fg=TEXT2,
            activebackground=CARD, activeforeground=INK, selectcolor=CARD, font=(fam, 11),
            anchor="w", bd=0, highlightthickness=0, cursor="hand2",
        )
        self.copy_cb.grid(row=6, column=0, sticky="w", pady=(0, 4))
        if self._current_mat is None:
            self.copy_cb.config(state="disabled", fg=HINT)
        self.fetch_cb = tk.Checkbutton(
            form,
            text="同时从平台摘取计量校验项目生成行规格草稿（优先读本地存档，未存档才拉取；草稿需核对后保存）",
            variable=self.fetch_var, bg=CARD, fg=TEXT2,
            activebackground=CARD, activeforeground=INK, selectcolor=CARD, font=(fam, 10),
            anchor="w", justify="left", bd=0, highlightthickness=0, cursor="hand2",
        )
        self.fetch_cb.grid(row=7, column=0, sticky="w", pady=(0, 4))

    def _initial_focus(self):
        if self._editing:
            self.code_entry.select_range(0, "end")
            self.code_entry.icursor("end")
        return self.code_entry

    def _on_mode_change(self, *_):
        if self._editing:
            return
        is_fill = self.mode_var.get() == MODE_LABELS["fill"]
        if self.copy_cb is not None and self._current_mat is not None:
            if is_fill:
                self.copy_cb.config(state="normal", fg=TEXT2)
            else:
                self.copy_var.set(False)
                self.copy_cb.config(state="disabled", fg=HINT)
        fetch_cb = getattr(self, "fetch_cb", None)
        if fetch_cb is not None:
            if is_fill:
                fetch_cb.config(state="normal", fg=TEXT2)
            else:
                self.fetch_var.set(False)
                fetch_cb.config(state="disabled", fg=HINT)

    def _submit(self):
        code = self.code_var.get().strip()
        mode = next((m for m, lab in MODE_LABELS.items() if lab == self.mode_var.get()), None)
        if not CODE_RE.match(code):
            self._err("物料编码必须为 6–24 位数字。")
            self.code_entry.focus_set()
            return
        keep_self = self._editing and code == self._edit_code
        if code in self._materials and not keep_self:
            self._err(f"物料编码 {code} 已存在于当前脚本集，不能重复。")
            self.code_entry.focus_set()
            self.code_entry.select_range(0, "end")
            return
        if mode is None:
            self._err("请选择模式。")
            return
        if self._editing:
            clear_rows = False
            rows = (self._materials.get(self._edit_code) or {}).get("rows") or []
            if mode != "fill" and rows:
                if not messagebox.askyesno(
                    "切换模式",
                    f"物料 {self._edit_code} 现有 {len(rows)} 行规格。\n"
                    f"改为「{MODE_LABELS[mode]}」需要清空行规格（确定后仅改内存，"
                    "主界面保存配置才写入文件）。\n\n继续？",
                    parent=self,
                ):
                    return
                clear_rows = True
            self.result = (code, mode, None, clear_rows, False)
            self.destroy()
            return
        copy_rows = []
        if self.copy_var.get() and mode == "fill" and self._current_mat is not None:
            copy_rows = copy.deepcopy(self._current_mat.get("rows") or [])
        want_fetch = bool(self.fetch_var.get()) and mode == "fill"
        self.result = (code, mode, copy_rows, False, want_fetch)
        self.destroy()

    def _err(self, msg):
        self.err_lbl.config(text=msg)

    def _cancel(self):
        self.result = None
        self.destroy()

