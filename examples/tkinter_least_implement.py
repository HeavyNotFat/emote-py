import tkinter as tk
from pyopengltk import OpenGLFrame
import emote


class LeaseImplement(OpenGLFrame):
    def __init__(self, master=None, **kwargs):
        super().__init__(master, **kwargs)
        self.model = emote.LAppModel()
        self.model.SetMouseFollow(True)
        self.bind("<Motion>", self.on_motion)
        self.bind("<Configure>", self.on_resize)

        self.animate = 1

    def initgl(self):
        self.model.LoadModel("chara.psb")

    def redraw(self):
        self.model.Update()
        self.model.Draw()

    def on_resize(self, event):
        self.model.Resize(event.width, event.height)

        root_x = self.winfo_rootx()
        root_y = self.winfo_rooty()
        self.model.SetViewportOrigin(root_x, root_y)

    def on_motion(self, event):
        self.model.Drag(event.x, event.y)


if __name__ == "__main__":
    root = tk.Tk()
    root.geometry("800x600")
    app = LeaseImplement(root, width=800, height=600)
    app.pack(fill=tk.BOTH, expand=tk.YES)
    root.mainloop()