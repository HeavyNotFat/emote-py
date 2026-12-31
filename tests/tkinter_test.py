from __future__ import annotations

import argparse
import os
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MODELS_DIR = Path(os.environ.get("EMOTE_MODELS_DIR", ROOT / "examples"))

from pyopengltk import OpenGLFrame

from emote import EmoteModelError, Model


def _format_stats(stats: tuple[int, int, int, float] | None) -> str:
    """把 Model 返回的数值统计信息格式化为状态栏文本。"""
    if stats is None:
        return "未加载模型"

    atlases, layers, vertices, evaluation = stats
    return f"图集 {atlases}  ·  图层 {layers}  ·  顶点 {vertices:,}  ·  求值 {evaluation:.1f} ms"


class TkEmoteView(OpenGLFrame):
    def __init__(
        self,
        master,
        *,
        model_path: str | Path | None = None,
        mesh_segments: int | None = None,
        **kwargs,
    ):
        super().__init__(master, **kwargs)
        self.gl = Model(mesh_segments=mesh_segments)
        self.animate = 1
        self._drag_origin: tuple[int, int] | None = None
        self._last_time = time.perf_counter()
        self.bind("<ButtonPress-1>", self._mouse_down)
        self.bind("<B1-Motion>", self._mouse_drag)
        self.bind("<ButtonRelease-1>", self._mouse_up)
        self.bind("<Double-Button-1>", lambda _event: self.gl.FitView())
        self.bind("<MouseWheel>", self._mouse_wheel)
        self.bind("<Configure>", self._resized, add="+")
        if model_path is not None:
            self.load_model(model_path)

    def initgl(self) -> None:
        if not self.gl.is_initialized:
            self.gl.Initialize()
        self.gl.Resize(max(1, self.winfo_width()), max(1, self.winfo_height()), 1.0)

    def redraw(self) -> None:
        now = time.perf_counter()
        dt = min(max(now - self._last_time, 0.0), 0.1)
        self._last_time = now
        self.gl.Resize(max(1, self.winfo_width()), max(1, self.winfo_height()), 1.0)
        self.gl.Update(dt)
        self.gl.Draw()

    def load_model(self, path: str | Path):
        model = self.gl.LoadModelJson(path)
        self._last_time = time.perf_counter()
        return model

    def _resized(self, _event) -> None:
        self.gl.Resize(max(1, self.winfo_width()), max(1, self.winfo_height()), 1.0)
        self._last_time = time.perf_counter()

    def reset_clock(self) -> None:
        self._last_time = time.perf_counter()

    def _mouse_down(self, event) -> None:
        if self.gl.model is not None:
            self._drag_origin = (event.x, event.y)

    def _mouse_drag(self, event) -> None:
        if self._drag_origin is None:
            return
        dx = event.x - self._drag_origin[0]
        dy = event.y - self._drag_origin[1]
        self._drag_origin = (event.x, event.y)
        self.gl.PanBy(dx, dy)

    def _mouse_up(self, _event) -> None:
        self._drag_origin = None

    def _mouse_wheel(self, event) -> None:
        if self.gl.model is not None:
            self.gl.ZoomBy(1.12 ** (event.delta / 120.0))


class TkEmoteApp:
    DEFAULT_TIMELINE = "默认姿态（不选时间轴）"

    def __init__(self, root: tk.Tk, *, model_path: str | None = None, timeline: str | None = None):
        self.root = root
        root.title("emote-py · Tkinter OpenGL")
        self._initial_timeline = timeline
        toolbar = ttk.Frame(root)
        toolbar.pack(fill="x", padx=6, pady=4)
        ttk.Button(toolbar, text="打开模型…", command=self._open_dialog).pack(side="left")
        ttk.Label(toolbar, text="  时间轴 ").pack(side="left")
        self.timeline_var = tk.StringVar(value=self.DEFAULT_TIMELINE)
        self.timeline_box = ttk.Combobox(toolbar, textvariable=self.timeline_var, state="readonly", width=30)
        self.timeline_box.pack(side="left")
        self.timeline_box.bind("<<ComboboxSelected>>", self._timeline_changed)
        self.play_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(toolbar, text="播放", variable=self.play_var, command=self._play_toggled).pack(
            side="left", padx=8
        )
        ttk.Button(toolbar, text="复位视图", command=self._reset_view).pack(side="left")
        self.stats_var = tk.StringVar(value="未加载模型")
        ttk.Label(toolbar, textvariable=self.stats_var).pack(side="right")

        if model_path is None:
            candidate = MODELS_DIR / "chara.psb"
            model_path = str(candidate) if candidate.is_file() else None
        self.view = TkEmoteView(root)
        self.view.pack(fill="both", expand=True)
        if model_path is not None:
            self.load_model(model_path, initial_timeline=timeline)
        root.after(200, self._poll)

    def _open_dialog(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root,
            initialdir=str(MODELS_DIR if MODELS_DIR.is_dir() else ROOT),
            filetypes=[("PSB 模型", "*.psb"), ("所有文件", "*.*")],
        )
        if path:
            self.load_model(path)

    def load_model(self, path: str, *, initial_timeline: str | None = None) -> None:
        self._initial_timeline = initial_timeline
        self.play_var.set(True)
        self.view.gl.SetPlaying(True)
        try:
            self.view.load_model(path)
        except (EmoteModelError, OSError, ValueError) as exc:
            self.view.gl.SetPlaying(False)
            self.play_var.set(False)
            messagebox.showerror("模型加载失败", str(exc), parent=self.root)
            return
        self._model_changed()

    def _model_changed(self) -> None:
        model = self.view.gl.model
        if model is None:
            return
        values = [self.DEFAULT_TIMELINE, *[item.label for item in model.timelines]]
        self.timeline_box.configure(values=values)
        selected = self.DEFAULT_TIMELINE
        if self._initial_timeline is not None and self._initial_timeline in values:
            selected = self._initial_timeline
        self.timeline_var.set(selected)
        self._initial_timeline = None
        self._timeline_changed()
        self.view.gl.SetPlaying(self.play_var.get())

    def _timeline_changed(self, _event=None) -> None:
        label = self.timeline_var.get()
        try:
            if label == self.DEFAULT_TIMELINE:
                self.view.gl.ResetPose()
            else:
                self.view.gl.StartMotion(label, 0)
        except (EmoteModelError, OSError, ValueError) as exc:
            messagebox.showerror("时间轴错误", str(exc), parent=self.root)
        self.view.reset_clock()

    def _play_toggled(self) -> None:
        self.view.gl.SetPlaying(self.play_var.get())
        self.view.reset_clock()

    def _reset_view(self) -> None:
        self.view.gl.FitView()

    def _poll(self) -> None:
        self.stats_var.set(_format_stats(self.view.gl.Stats()))
        if not self.view.gl.is_playing and self.play_var.get():
            self.play_var.set(False)
        self.root.after(200, self._poll)


def tkinter_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="emote-py 的 Tkinter OpenGL 示例")
    parser.add_argument("model", nargs="?", help="要加载的 .psb 文件（默认 examples/chara.psb）")
    parser.add_argument("--timeline", help="启动时选择的时间轴名称")
    parser.add_argument("--width", type=int, default=880)
    parser.add_argument("--height", type=int, default=960)
    parser.add_argument("--smoke", action="store_true", help="渲染约 1.5 秒后检查并退出")
    args = parser.parse_args(argv)
    root = tk.Tk()
    root.geometry(f"{args.width}x{args.height}")
    app = TkEmoteApp(root, model_path=args.model, timeline=args.timeline)
    smoke = {"code": 1}

    def finish_smoke() -> None:
        gl = app.view.gl
        ok = gl.is_initialized and gl.model is not None and gl.draw_calls > 0 and gl.vertex_count > 0
        if args.timeline and gl.timeline is not None:
            ok = ok and gl.timeline_position > 0.0
        smoke["code"] = 0 if ok else 1
        print(
            "tkinter smoke",
            "OK" if ok else "FAILED",
            f"initialized={gl.is_initialized} draws={gl.draw_calls} vertices={gl.vertex_count}",
            f"timeline={'none' if gl.timeline is None else gl.timeline.label}",
            f"pos={gl.timeline_position:.1f}",
        )
        root.destroy()

    if args.smoke:
        root.after(1500, finish_smoke)
    root.mainloop()
    return smoke["code"] if args.smoke else 0


if __name__ == "__main__":
    raise SystemExit(tkinter_main())
