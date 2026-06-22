"""
ui_panels.py - 可复用的 UI 组件

包含：
- NpkPanel: NPK加载 + IMG选择面板
- FrameListPanel: 带勾选框的帧列表面板
- PreviewPanel: 图像预览面板
- SwapFrameSelector: 对换模式的帧选择器
"""

import os
import tkinter as tk
from tkinter import ttk, filedialog

try:
    from PIL import Image, ImageTk
    _HAS_PIL = True
except ImportError:
    _HAS_PIL = False

from dnflib_py import FMT_NAMES, FMT_LINK, COMPRESS_DDS_ZLIB
from frame_ops import fmt_name, compress_name

# ---------------------------------------------------------------------------
# 棋盘格背景（透明图像）
# ---------------------------------------------------------------------------
_CHECKER_SIZE = 8

def _make_checker(w: int, h: int) -> "Image.Image":
    img = Image.new("RGB", (w, h))
    for y in range(h):
        for x in range(w):
            c = (200, 200, 200) if ((x // _CHECKER_SIZE + y // _CHECKER_SIZE) % 2 == 0) else (255, 255, 255)
            img.putpixel((x, y), c)
    return img


def rgba_to_photoimage(rgba_bytes: bytes, w: int, h: int) -> "ImageTk.PhotoImage":
    """将 RGBA 字节转为 PhotoImage（棋盘格背景）"""
    if not _HAS_PIL:
        raise RuntimeError("需要安装 Pillow: pip install Pillow")
    fg = Image.frombytes("RGBA", (w, h), rgba_bytes)
    bg = _make_checker(w, h)
    bg.paste(fg, mask=fg.split()[3])
    return ImageTk.PhotoImage(bg)


# ---------------------------------------------------------------------------
# NpkPanel - NPK 加载 + IMG 选择面板
# ---------------------------------------------------------------------------
class NpkPanel(tk.Frame):
    """NPK 文件加载 + 内部 IMG 选择面板"""

    def __init__(self, master, title: str = "NPK 文件",
                 on_img_selected=None, **kw):
        """
        参数:
            on_img_selected: 回调 fn(npk_ptr, img_index) 当用户选择一个IMG时
        """
        super().__init__(master, **kw)
        self._on_img_selected = on_img_selected
        self._npk_ptr = None       # NpkFile 指针
        self._npk_path = None
        self._entries = []         # NpkEntry 列表

        # 标题行
        header = tk.Frame(self)
        header.pack(fill="x", padx=2, pady=2)
        tk.Label(header, text=title, font=("", 10, "bold")).pack(side="left")
        self._btn_open = tk.Button(header, text="打开NPK...", command=self._do_open)
        self._btn_open.pack(side="right")

        # NPK 信息
        self._npk_info_var = tk.StringVar(value="未加载NPK文件")
        tk.Label(self, textvariable=self._npk_info_var, anchor="w",
                 justify="left", font=("", 9), fg="#555").pack(fill="x", padx=4)

        # IMG 选择下拉框
        img_row = tk.Frame(self)
        img_row.pack(fill="x", padx=4, pady=2)
        tk.Label(img_row, text="选择IMG:", font=("", 9)).pack(side="left")
        self._img_var = tk.StringVar()
        self._img_combo = ttk.Combobox(img_row, textvariable=self._img_var,
                                       state="disabled", width=50)
        self._img_combo.pack(side="left", fill="x", expand=True, padx=4)
        self._img_combo.bind("<<ComboboxSelected>>", self._on_combo_select)

        # IMG 信息
        self._img_info_var = tk.StringVar(value="")
        tk.Label(self, textvariable=self._img_info_var, anchor="w",
                 justify="left", font=("", 9), fg="#333").pack(fill="x", padx=4)

    def _do_open(self):
        """打开NPK文件"""
        path = filedialog.askopenfilename(
            title="打开 NPK 文件",
            filetypes=[("NPK 文件", "*.npk"), ("所有文件", "*.*")],
        )
        if not path:
            return
        self._npk_path = path
        # 通知外部加载NPK（由 app 层调用 set_npk）
        if hasattr(self, '_load_npk_callback') and self._load_npk_callback:
            self._load_npk_callback(path)

    def set_load_npk_callback(self, callback):
        """设置加载NPK的回调 fn(path)"""
        self._load_npk_callback = callback

    def set_npk(self, npk_ptr, entries, npk_path: str):
        """
        设置NPK数据（由 app 层调用）。
        npk_ptr: NpkFile 指针
        entries: NpkEntry 列表
        npk_path: NPK 文件路径
        """
        self._npk_ptr = npk_ptr
        self._entries = entries
        self._npk_path = npk_path

        # 更新NPK信息
        size_kb = os.path.getsize(npk_path) / 1024
        self._npk_info_var.set(
            f"{os.path.basename(npk_path)}  |  {len(entries)} 个 IMG  |  {size_kb:.1f} KB"
        )

        # 填充IMG下拉框
        names = [f"[{i}] {e.name_str}" for i, e in enumerate(entries)]
        self._img_combo["values"] = names
        self._img_combo.config(state="readonly")
        self._img_combo.set("")
        self._img_info_var.set("")

    def get_npk_ptr(self):
        return self._npk_ptr

    def get_npk_path(self):
        return self._npk_path

    def get_entries(self):
        return self._entries

    def clear(self):
        """清除NPK数据"""
        self._npk_ptr = None
        self._npk_path = None
        self._entries = []
        self._npk_info_var.set("未加载NPK文件")
        self._img_combo["values"] = []
        self._img_combo.config(state="disabled")
        self._img_combo.set("")
        self._img_info_var.set("")

    def set_img_info(self, text: str):
        """更新IMG信息文本"""
        self._img_info_var.set(text)

    def _on_combo_select(self, _event=None):
        """用户从下拉框选择了一个IMG"""
        sel = self._img_combo.current()
        if sel < 0 or not self._on_img_selected:
            return
        self._on_img_selected(self._npk_ptr, sel)


# ---------------------------------------------------------------------------
# FrameListPanel - 带勾选的帧列表
# ---------------------------------------------------------------------------
class FrameListPanel(tk.Frame):
    """带勾选框的帧列表面板"""

    def __init__(self, master, on_select=None, on_check_changed=None, **kw):
        super().__init__(master, **kw)
        self._on_select = on_select
        self._on_check_changed = on_check_changed
        self._frames_data = []   # 缓存的帧元数据
        self._checked = set()    # 已勾选的帧索引
        self._select_idx = -1    # 当前选中（高亮）的帧索引
        self._last_click_idx = -1  # 上次点击的帧索引（用于shift批量选中）

        # 工具栏
        toolbar = tk.Frame(self)
        toolbar.pack(fill="x", padx=2, pady=2)
        self._btn_all = tk.Button(toolbar, text="全选", width=6,
                                  command=self._check_all)
        self._btn_all.pack(side="left", padx=1)
        self._btn_none = tk.Button(toolbar, text="清空", width=6,
                                   command=self._check_none)
        self._btn_none.pack(side="left", padx=1)
        self._count_var = tk.StringVar(value="已选: 0")
        tk.Label(toolbar, textvariable=self._count_var,
                 font=("", 9)).pack(side="right", padx=4)

        # 帧列表（使用 Treeview 实现勾选）
        list_frame = tk.Frame(self)
        list_frame.pack(fill="both", expand=True, padx=2, pady=2)

        vsb = ttk.Scrollbar(list_frame, orient="vertical")
        vsb.pack(side="right", fill="y")

        cols = ("check", "idx", "format", "compress", "offset", "size", "canvas", "data_size")
        col_names = ("☑", "帧", "格式", "压缩", "偏移(x,y)", "宽×高", "帧域", "数据大小")
        col_widths = (30, 35, 75, 50, 70, 65, 65, 65)

        self._tree = ttk.Treeview(
            list_frame, columns=cols, show="headings",
            yscrollcommand=vsb.set, selectmode="extended",
        )
        vsb.config(command=self._tree.yview)

        for col, name, w in zip(cols, col_names, col_widths):
            self._tree.heading(col, text=name)
            self._tree.column(col, width=w, minwidth=w, anchor="center")

        self._tree.pack(fill="both", expand=True)

        # 选中变化时（鼠标点击行/键盘上下）→ 更新预览，不切换勾选
        self._tree.bind("<<TreeviewSelect>>", self._on_select_changed)
        # 鼠标点击 → 仅点击☑列时切换勾选
        self._tree.bind("<Button-1>", self._on_click, add="+")

        # 使用 tag 颜色区分勾选状态
        self._tree.tag_configure("checked", background="#d4edda")
        self._tree.tag_configure("unchecked", background="")

    def load_frames(self, frames, img_version: int = 2):
        """
        加载帧列表数据。
        frames: ImageFrame 数组（ctypes）
        img_version: IMG 版本号
        """
        self._tree.delete(*self._tree.get_children())
        self._frames_data = []
        self._checked.clear()
        self._select_idx = -1

        is_indexed = img_version >= 4
        compress_names = {5: "无", 6: "ZLIB", 7: "DDS+ZLIB"}

        for i, f in enumerate(frames):
            if f.format == FMT_LINK:
                fmt_str = "LINK"
                comp_str = ""
                offset_str = ""
                size_str = f"→{f.link_index}"
                canvas_str = ""
                data_str = ""
            else:
                if is_indexed and f.format == 0x0e:
                    fmt_str = "索引色"
                else:
                    fmt_str = fmt_name(f.format)
                comp_str = compress_name(f.compress)
                offset_str = f"({f.x},{f.y})"
                size_str = f"{f.w}×{f.h}"
                canvas_str = f"{f.mw}×{f.mh}"
                if f.compress == COMPRESS_DDS_ZLIB and f.data_size == 0:
                    data_str = "sprite"
                else:
                    data_str = str(f.data_size)

            self._frames_data.append({
                "idx": i, "format": f.format, "compress": f.compress,
                "fmt_str": fmt_str, "comp_str": comp_str,
                "offset_str": offset_str, "size_str": size_str,
                "canvas_str": canvas_str, "data_str": data_str,
            })

            self._tree.insert("", "end", iid=str(i), values=(
                "☐", i, fmt_str, comp_str, offset_str, size_str, canvas_str, data_str,
            ))

        self._update_count()

    def load_frames_from_data(self, frames_data, img_version: int = 2):
        """
        从 FrameData 列表加载帧数据。
        frames_data: list[FrameData]
        """
        self._tree.delete(*self._tree.get_children())
        self._frames_data = []
        self._checked.clear()
        self._select_idx = -1

        is_indexed = img_version >= 4

        for i, fd in enumerate(frames_data):
            if fd.format == FMT_LINK:
                fmt_str = "LINK"
                comp_str = ""
                offset_str = ""
                size_str = f"→{fd.link_index}" if fd.link_index >= 0 else "LINK"
                canvas_str = ""
                data_str = ""
            else:
                if is_indexed and fd.format == 0x0e:
                    fmt_str = "索引色"
                else:
                    fmt_str = fmt_name(fd.format)
                comp_str = compress_name(fd.compress)
                offset_str = f"({fd.x},{fd.y})"
                size_str = f"{fd.w}×{fd.h}"
                canvas_str = f"{fd.mw}×{fd.mh}"
                data_str = str(len(fd.rgba)) if fd.rgba else "0"

            self._frames_data.append({
                "idx": i, "format": fd.format, "compress": fd.compress,
                "fmt_str": fmt_str, "comp_str": comp_str,
                "offset_str": offset_str, "size_str": size_str,
                "canvas_str": canvas_str, "data_str": data_str,
            })
            self._tree.insert("", "end", iid=str(i), values=(
                "☐", i, fmt_str, comp_str, offset_str, size_str, canvas_str, data_str,
            ))
        self._update_count()

    def clear(self):
        """清空帧列表"""
        self._tree.delete(*self._tree.get_children())
        self._frames_data = []
        self._checked.clear()
        self._select_idx = -1
        self._update_count()

    def get_checked_indices(self) -> list:
        """返回已勾选的帧索引列表（有序）"""
        return sorted(self._checked)

    def get_selected_index(self) -> int:
        """返回当前高亮选中的帧索引"""
        return self._select_idx

    def _on_select_changed(self, _event=None):
        """选中行变化（鼠标点击行/键盘上下）→ 更新预览，不切换勾选"""
        sel = self._tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        self._select_idx = idx
        if self._on_select:
            self._on_select(idx)

    def _on_click(self, event):
        """鼠标点击 → 仅点击☑列时切换勾选，支持shift批量"""
        # 获取点击的行和列
        item = self._tree.identify_row(event.y)
        col = self._tree.identify_column(event.x)
        if not item:
            return
        idx = int(item)

        # 只有点击第一列（#0 或 #1，即☑列）才切换勾选
        # identify_column 返回 "#1", "#2", ... 其中 "#1" 是第一列
        if col != "#1":
            return  # 非☑列，只做选中（由 <<TreeviewSelect>> 处理）

        shift_held = bool(event.state & 0x0001)

        if shift_held and self._last_click_idx >= 0:
            # Shift+Click: 批量切换范围内的勾选
            start = min(self._last_click_idx, idx)
            end = max(self._last_click_idx, idx)
            target_checked = idx not in self._checked
            for i in range(start, end + 1):
                if target_checked:
                    self._checked.add(i)
                else:
                    self._checked.discard(i)
                self._refresh_item(i)
        else:
            # 普通点击☑列：切换单个勾选
            if idx in self._checked:
                self._checked.discard(idx)
            else:
                self._checked.add(idx)
            self._refresh_item(idx)
            self._last_click_idx = idx

        self._update_count()
        if self._on_check_changed:
            self._on_check_changed()

    def _refresh_item(self, idx: int):
        """刷新单个条目的显示"""
        iid = str(idx)
        if not self._tree.exists(iid):
            return
        checked = idx in self._checked
        d = self._frames_data[idx]
        check_mark = "☑" if checked else "☐"
        tag = "checked" if checked else "unchecked"
        self._tree.item(iid, values=(
            check_mark, d["idx"], d["fmt_str"], d["comp_str"],
            d["offset_str"], d["size_str"], d["canvas_str"], d["data_str"],
        ), tags=(tag,))

    def _check_all(self):
        """全选"""
        for i in range(len(self._frames_data)):
            self._checked.add(i)
            self._refresh_item(i)
        self._update_count()
        if self._on_check_changed:
            self._on_check_changed()

    def _check_none(self):
        """清空选择"""
        indices = list(self._checked)
        self._checked.clear()
        for i in indices:
            self._refresh_item(i)
        self._update_count()
        if self._on_check_changed:
            self._on_check_changed()

    def _update_count(self):
        self._count_var.set(f"已选: {len(self._checked)}")


# ---------------------------------------------------------------------------
# PreviewPanel - 图像预览面板
# ---------------------------------------------------------------------------
class PreviewPanel(tk.Frame):
    """图像预览面板"""

    def __init__(self, master, title: str = "预览", **kw):
        super().__init__(master, **kw)
        self._photo = None  # 保持引用防止 GC

        # 标题
        self._title_var = tk.StringVar(value=title)
        tk.Label(self, textvariable=self._title_var, font=("", 9, "bold"),
                 anchor="w").pack(fill="x", padx=2, pady=(2, 0))

        # 预览画布
        self._canvas = tk.Canvas(self, bg="#888888", cursor="crosshair",
                                 highlightthickness=0)
        self._canvas.pack(fill="both", expand=True, padx=2, pady=2)

        # 坐标标签
        self._coord_var = tk.StringVar(value="")
        tk.Label(self, textvariable=self._coord_var, font=("Consolas", 8),
                 fg="#333").pack(anchor="w", padx=4)
        self._canvas.bind("<Motion>", self._on_motion)

    def show_rgba(self, rgba_bytes: bytes, w: int, h: int,
                  frame_idx: int = -1, extra_info: str = ""):
        """显示 RGBA 图像"""
        if not _HAS_PIL:
            self._title_var.set(f"帧 {frame_idx}: {w}×{h} (需安装 Pillow)")
            return

        try:
            photo = rgba_to_photoimage(rgba_bytes, w, h)
        except Exception as e:
            self._title_var.set(f"预览失败: {e}")
            return

        self._photo = photo
        canvas = self._canvas
        canvas.delete("all")

        cw = canvas.winfo_width() or 300
        ch = canvas.winfo_height() or 300
        cx = max(0, (cw - w) // 2)
        cy = max(0, (ch - h) // 2)
        canvas.create_image(cx, cy, anchor="nw", image=photo)
        canvas.config(scrollregion=(0, 0, max(cw, w + cx), max(ch, h + cy)))

        title = f"帧 {frame_idx}" if frame_idx >= 0 else "预览"
        title += f"  {w}×{h}"
        if extra_info:
            title += f"  {extra_info}"
        self._title_var.set(title)

    def clear(self):
        """清空预览"""
        self._canvas.delete("all")
        self._photo = None
        self._title_var.set("预览")
        self._coord_var.set("")

    def _on_motion(self, event):
        self._coord_var.set(f"x:{event.x}  y:{event.y}")


# ---------------------------------------------------------------------------
# SwapFrameSelector - 对换模式的帧选择器
# ---------------------------------------------------------------------------
class SwapFrameSelector(tk.Frame):
    """对换模式下的帧选择器（选择帧A和帧B）"""

    def __init__(self, master, on_selection_changed=None, **kw):
        super().__init__(master, **kw)
        self._on_selection_changed = on_selection_changed
        self._frame_a = -1
        self._frame_b = -1

        # 帧A选择
        row_a = tk.Frame(self)
        row_a.pack(fill="x", padx=4, pady=2)
        tk.Label(row_a, text="帧 A:", width=6, anchor="w").pack(side="left")
        self._var_a = tk.StringVar(value="未选择")
        tk.Label(row_a, textvariable=self._var_a, font=("", 9, "bold"),
                 fg="#0066cc").pack(side="left", padx=4)
        self._btn_a = tk.Button(row_a, text="设为帧A", width=8,
                                command=self._set_as_a)
        self._btn_a.pack(side="right")

        # 帧B选择
        row_b = tk.Frame(self)
        row_b.pack(fill="x", padx=4, pady=2)
        tk.Label(row_b, text="帧 B:", width=6, anchor="w").pack(side="left")
        self._var_b = tk.StringVar(value="未选择")
        tk.Label(row_b, textvariable=self._var_b, font=("", 9, "bold"),
                 fg="#cc6600").pack(side="left", padx=4)
        self._btn_b = tk.Button(row_b, text="设为帧B", width=8,
                                command=self._set_as_b)
        self._btn_b.pack(side="right")

    def set_current_highlight(self, idx: int):
        """设置当前高亮的帧索引（由外部调用）"""
        self._highlight_idx = idx

    def get_highlight_idx(self) -> int:
        return getattr(self, '_highlight_idx', -1)

    def _set_as_a(self):
        idx = self.get_highlight_idx()
        if idx >= 0:
            self._frame_a = idx
            self._var_a.set(f"帧 {idx}")
            if self._on_selection_changed:
                self._on_selection_changed()

    def _set_as_b(self):
        idx = self.get_highlight_idx()
        if idx >= 0:
            self._frame_b = idx
            self._var_b.set(f"帧 {idx}")
            if self._on_selection_changed:
                self._on_selection_changed()

    def get_frame_a(self) -> int:
        return self._frame_a

    def get_frame_b(self) -> int:
        return self._frame_b

    def reset(self):
        self._frame_a = -1
        self._frame_b = -1
        self._var_a.set("未选择")
        self._var_b.set("未选择")
