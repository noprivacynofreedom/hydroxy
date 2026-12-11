import sys
import tkinter

ROOT_INIT = tkinter.Tk.__init__


def root_at_96_dpi(self, *args, **kwargs):
    ROOT_INIT(self, *args, **kwargs)
    self.tk.call("tk", "scaling", 96 / 72)


if sys.platform != "win32":
    tkinter.Tk.__init__ = root_at_96_dpi
