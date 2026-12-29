"""Test helper: type text (and Enter) into the focused window of the X display (XTest) – answers a system file dialog."""
import ctypes, sys, time
X = ctypes.cdll.LoadLibrary("libX11.so.6"); T = ctypes.cdll.LoadLibrary("libXtst.so.6")
X.XOpenDisplay.restype = ctypes.c_void_p
d = X.XOpenDisplay(None)
X.XStringToKeysym.restype = ctypes.c_ulong
X.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
def key(name, shift=False):
    kc = X.XKeysymToKeycode(ctypes.c_void_p(d), X.XStringToKeysym(name.encode()))
    sh = X.XKeysymToKeycode(ctypes.c_void_p(d), X.XStringToKeysym(b"Shift_L"))
    if shift: T.XTestFakeKeyEvent(ctypes.c_void_p(d), sh, True, 0)
    T.XTestFakeKeyEvent(ctypes.c_void_p(d), kc, True, 0); T.XTestFakeKeyEvent(ctypes.c_void_p(d), kc, False, 0)
    if shift: T.XTestFakeKeyEvent(ctypes.c_void_p(d), sh, False, 0)
    X.XFlush(ctypes.c_void_p(d)); time.sleep(0.02)
NAMES = {"/": "slash", ".": "period", "_": ("underscore", True), "-": "minus", " ": "space"}
def typ(s):
    for ch in s:
        n = NAMES.get(ch, ch)
        if isinstance(n, tuple): key(*n)
        elif ch.isupper(): key(ch, True)
        else: key(n)
if sys.argv[1] == "--select-all":
    ctrl = X.XKeysymToKeycode(ctypes.c_void_p(d), X.XStringToKeysym(b"Control_L"))
    T.XTestFakeKeyEvent(ctypes.c_void_p(d), ctrl, True, 0); key("a"); T.XTestFakeKeyEvent(ctypes.c_void_p(d), ctrl, False, 0)
    sys.argv.pop(1)
typ(sys.argv[1]); key("Return")
