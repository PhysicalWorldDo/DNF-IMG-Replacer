"""
app.py - 主应用窗口

功能：跨IMG替换(A→B)：打开两个NPK，各选一个IMG，将源A勾选的帧替换到目标B勾选的帧中
"""

import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

from dnflib_py import DnfLib, DnfError
from frame_ops import FrameOps, FrameData, fmt_name
from ui_panels import NpkPanel, FrameListPanel, PreviewPanel

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# 打包后 exe 所在目录，开发时用项目相对路径
if getattr(sys, 'frozen', False):
    _BASE_DIR = os.path.dirname(sys.executable)
else:
    _BASE_DIR = _SCRIPT_DIR

_DLL_PATH = os.path.join(_BASE_DIR, "dnflib.dll")
if not os.path.isfile(_DLL_PATH):
    _DLL_PATH = os.path.join(_SCRIPT_DIR, "..", "DNFlibrary", "dnflib", "build", "dnflib.dll")


class ImgReplacerApp(tk.Tk):

    def __init__(self):
        super().__init__()
        self.title("DNF IMG 帧替换工具")
        self.geometry("1200x750")
        self.minsize(900, 600)

        dll_path = os.path.normpath(_DLL_PATH)
        try:
            self._lib = DnfLib(dll_path)
        except FileNotFoundError:
            self._lib = None

        self._ops = FrameOps(self._lib) if self._lib else None

        self._npk_a_ptr = None
        self._npk_b_ptr = None
        self._img_a_ptr = None
        self._img_b_ptr = None
        self._frames_a = []
        self._frames_b = []
        self._img_b_entry_idx = -1
        self._modified_img_bytes = None

        self._build_ui()

        if self._lib is None:
            self.after(200, self._ask_dll)

    def _build_ui(self):
        menubar = tk.Menu(self)
        filemenu = tk.Menu(menubar, tearoff=0)
        filemenu.add_command(label="退出", command=self.destroy)
        menubar.add_cascade(label="文件", menu=filemenu)
        helpmenu = tk.Menu(menubar, tearoff=0)
        helpmenu.add_command(label="关于", command=lambda: messagebox.showinfo(
            "关于", "DNF IMG 帧替换工具 v2.0\n\n基于 dnflib 库"))
        menubar.add_cascade(label="帮助", menu=helpmenu)
        self.config(menu=menubar)

        # 底部栏（先打包，固定位置）
        self._status_var = tk.StringVar(value="就绪 — 请打开 NPK 文件")
        tk.Label(self, textvariable=self._status_var, anchor="w",
                 relief="sunken", bd=1, font=("", 8)).pack(side="bottom", fill="x")

        action_frame = tk.Frame(self, relief="raised", bd=1)
        action_frame.pack(side="bottom", fill="x", padx=4, pady=4)
        self._match_var = tk.StringVar(value="")
        tk.Label(action_frame, textvariable=self._match_var, font=("", 9)).pack(side="left", padx=8)
        self._btn_save = tk.Button(action_frame, text="💾 保存结果",
                                   font=("", 10), state="disabled", command=self._save_result)
        self._btn_save.pack(side="right", padx=4, pady=4)
        self._btn_execute = tk.Button(action_frame, text="▶ 执行替换",
                                      font=("", 10, "bold"), fg="white", bg="#28a745",
                                      command=self._execute_replace, state="disabled")
        self._btn_execute.pack(side="right", padx=8, pady=4)

        # 主内容区（左右分栏）
        paned = tk.PanedWindow(self, orient="horizontal",
                               sashwidth=5, sashrelief="raised", bg="#ccc")
        paned.pack(fill="both", expand=True, padx=4, pady=4)

        # 左侧：源 A
        left = tk.Frame(paned)
        paned.add(left, minsize=350)
        self._npk_panel_a = NpkPanel(left, title="源 A（提供帧数据）",
                                     on_img_selected=self._on_img_a_selected)
        self._npk_panel_a.set_load_npk_callback(self._load_npk_a)
        self._npk_panel_a.pack(fill="x")
        self._frame_list_a = FrameListPanel(left, on_select=self._on_select_a,
                                            on_check_changed=self._update_match)
        self._frame_list_a.pack(fill="both", expand=True)
        self._preview_a = PreviewPanel(left, title="源 A 预览")
        self._preview_a.pack(fill="x")

        # 右侧：目标 B
        right = tk.Frame(paned)
        paned.add(right, minsize=350)
        self._npk_panel_b = NpkPanel(right, title="目标 B（接收帧数据）",
                                     on_img_selected=self._on_img_b_selected)
        self._npk_panel_b.set_load_npk_callback(self._load_npk_b)
        self._npk_panel_b.pack(fill="x")
        self._frame_list_b = FrameListPanel(right, on_select=self._on_select_b,
                                            on_check_changed=self._update_match)
        self._frame_list_b.pack(fill="both", expand=True)
        self._preview_b = PreviewPanel(right, title="目标 B 预览")
        self._preview_b.pack(fill="x")

    # -----------------------------------------------------------------------
    # DLL / NPK
    # -----------------------------------------------------------------------
    def _ask_dll(self):
        path = filedialog.askopenfilename(
            title="找不到 dnflib.dll，请手动选择",
            filetypes=[("DLL", "*.dll"), ("All", "*.*")],
            initialdir=os.path.dirname(_DLL_PATH),
        )
        if path:
            try:
                self._lib = DnfLib(path)
                self._ops = FrameOps(self._lib)
            except Exception as e:
                messagebox.showerror("错误", str(e))

    def _load_npk_a(self, path):
        self._load_npk(path, "a")

    def _load_npk_b(self, path):
        self._load_npk(path, "b")

    def _load_npk(self, path, side):
        if not self._lib:
            messagebox.showerror("错误", "dnflib.dll 未加载")
            return
        self._status_var.set(f"正在加载: {os.path.basename(path)} ...")
        self.update_idletasks()
        try:
            npk_ptr = self._lib.npk_open_file(path)
        except DnfError as e:
            messagebox.showerror("打开失败", str(e))
            return
        entries = self._lib.npk_entries(npk_ptr)
        if side == "a":
            self._free_npk_a()
            self._npk_a_ptr = npk_ptr
            self._npk_panel_a.set_npk(npk_ptr, entries, path)
        else:
            self._free_npk_b()
            self._npk_b_ptr = npk_ptr
            self._npk_panel_b.set_npk(npk_ptr, entries, path)
        self._status_var.set(f"已加载: {os.path.basename(path)}  ({len(entries)} 个 IMG)")

    # -----------------------------------------------------------------------
    # IMG 选择
    # -----------------------------------------------------------------------
    def _on_img_a_selected(self, npk_ptr, img_index):
        self._free_img_a()
        try:
            self._img_a_ptr = self._lib.npk_read_img(npk_ptr, img_index)
        except DnfError as e:
            messagebox.showerror("读取失败", str(e))
            return
        img = self._img_a_ptr.contents
        self._npk_panel_a.set_img_info(f"版本 {img.version}  |  {img.frame_count} 帧")
        self._frames_a = self._ops.load_all_frames(self._img_a_ptr)
        self._frame_list_a.load_frames_from_data(self._frames_a, img.version)
        self._preview_a.clear()
        self._update_match()

    def _on_img_b_selected(self, npk_ptr, img_index):
        self._free_img_b()
        try:
            self._img_b_ptr = self._lib.npk_read_img(npk_ptr, img_index)
        except DnfError as e:
            messagebox.showerror("读取失败", str(e))
            return
        self._img_b_entry_idx = img_index
        img = self._img_b_ptr.contents
        self._npk_panel_b.set_img_info(f"版本 {img.version}  |  {img.frame_count} 帧")
        self._frames_b = self._ops.load_all_frames(self._img_b_ptr)
        self._frame_list_b.load_frames_from_data(self._frames_b, img.version)
        self._preview_b.clear()
        self._modified_img_bytes = None
        self._btn_save.config(state="disabled")
        self._update_match()

    # -----------------------------------------------------------------------
    # 帧预览
    # -----------------------------------------------------------------------
    def _show_frame_preview(self, fd, panel, idx):
        if fd.rgba is None:
            panel.clear()
            return
        try:
            info = f"{fmt_name(fd.format)}  偏移({fd.x},{fd.y})  画布{fd.mw}×{fd.mh}"
            panel.show_rgba(fd.rgba, fd.w, fd.h, idx, info)
        except Exception:
            panel.clear()

    def _on_select_a(self, idx):
        if 0 <= idx < len(self._frames_a):
            self._show_frame_preview(self._frames_a[idx], self._preview_a, idx)

    def _on_select_b(self, idx):
        if 0 <= idx < len(self._frames_b):
            self._show_frame_preview(self._frames_b[idx], self._preview_b, idx)

    # -----------------------------------------------------------------------
    # 匹配
    # -----------------------------------------------------------------------
    def _update_match(self):
        a = self._frame_list_a.get_checked_indices()
        b = self._frame_list_b.get_checked_indices()
        n = min(len(a), len(b))
        if n > 0:
            self._match_var.set(f"源A: {len(a)}帧  |  目标B: {len(b)}帧  |  配对: {n}对")
            self._btn_execute.config(state="normal")
        else:
            self._match_var.set("请在源 A 和目标 B 中各勾选需要操作的帧")
            self._btn_execute.config(state="disabled")

    # -----------------------------------------------------------------------
    # 执行替换
    # -----------------------------------------------------------------------
    def _execute_replace(self):
        if not self._frames_a or not self._frames_b:
            messagebox.showwarning("提示", "请先在源 A 和目标 B 中各选择一个 IMG")
            return
        a_checked = self._frame_list_a.get_checked_indices()
        b_checked = self._frame_list_b.get_checked_indices()
        n = min(len(a_checked), len(b_checked))
        if n == 0:
            messagebox.showwarning("提示", "请各勾选至少一个帧")
            return
        if len(a_checked) != len(b_checked):
            if not messagebox.askyesno("帧数不一致", f"A选了{len(a_checked)}帧，B选了{len(b_checked)}帧，配对{n}对。继续？"):
                return

        pairs = list(zip(a_checked[:n], b_checked[:n]))
        self._btn_execute.config(state="disabled")
        self._status_var.set("正在替换...")

        def do():
            try:
                result = self._ops.replace_frames(
                    self._frames_a, self._frames_b, pairs,
                    progress_cb=lambda msg: self.after(0, self._status_var.set, msg),
                )
                self.after(0, self._on_done, result, None)
            except Exception as e:
                self.after(0, self._on_done, None, str(e))

        threading.Thread(target=do, daemon=True).start()

    def _on_done(self, new_frames, error):
        if error:
            messagebox.showerror("替换失败", error)
            self._status_var.set(f"替换失败: {error}")
        else:
            self._frames_b = new_frames
            self._modified_img_bytes = self._ops.serialize_frames(self._frames_b)
            self._frame_list_b.load_frames_from_data(self._frames_b, 2)
            for i, fd in enumerate(self._frames_b):
                if fd.rgba is not None:
                    self._show_frame_preview(fd, self._preview_b, i)
                    break
            self._status_var.set("替换完成。请点击「保存结果」导出 NPK。")
            self._btn_save.config(state="normal")
        self._btn_execute.config(state="normal")

    # -----------------------------------------------------------------------
    # 保存
    # -----------------------------------------------------------------------
    def _save_result(self):
        if not self._modified_img_bytes:
            messagebox.showwarning("提示", "没有可保存的数据")
            return
        default_name = os.path.basename(self._npk_panel_b.get_npk_path())
        save_path = filedialog.asksaveasfilename(
            title="保存为新 NPK 文件",
            defaultextension=".npk",
            initialfile=default_name,
            filetypes=[("NPK 文件", "*.npk"), ("所有文件", "*.*")],
        )
        if not save_path:
            return
        self._status_var.set("正在重建 NPK ...")
        try:
            self._ops.rebuild_npk(self._npk_panel_b.get_npk_path(), save_path,
                                  self._img_b_entry_idx, self._modified_img_bytes)
            self._modified_img_bytes = None
            self._status_var.set(f"已保存: {save_path}")
            messagebox.showinfo("保存成功", f"新 NPK 已保存到:\n{save_path}")
        except Exception as e:
            messagebox.showerror("保存失败", str(e))

    # -----------------------------------------------------------------------
    # 资源释放
    # -----------------------------------------------------------------------
    def _free_img_a(self):
        if self._img_a_ptr and self._lib:
            self._lib.img_free(self._img_a_ptr)
            self._img_a_ptr = None
        self._frames_a = []
        self._frame_list_a.clear()
        self._preview_a.clear()

    def _free_img_b(self):
        if self._img_b_ptr and self._lib:
            self._lib.img_free(self._img_b_ptr)
            self._img_b_ptr = None
        self._frames_b = []
        self._frame_list_b.clear()
        self._preview_b.clear()

    def _free_npk_a(self):
        self._free_img_a()
        if self._npk_a_ptr and self._lib:
            self._lib.npk_free(self._npk_a_ptr)
            self._npk_a_ptr = None

    def _free_npk_b(self):
        self._free_img_b()
        if self._npk_b_ptr and self._lib:
            self._lib.npk_free(self._npk_b_ptr)
            self._npk_b_ptr = None

    def destroy(self):
        self._free_npk_a()
        self._free_npk_b()
        super().destroy()
