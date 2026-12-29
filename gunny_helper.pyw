"""Gunny Helper - Windows only, Python 3.9+, no extra packages."""
import ctypes as C, json, os, sys, time, tkinter as tk
from ctypes import wintypes as W
from tkinter import ttk, messagebox

CFG = os.path.join(os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)), "gunny_config.json")

if sys.platform == "win32":
    u, g, dwm = C.windll.user32, C.windll.gdi32, C.windll.dwmapi
    try: C.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: u.SetProcessDPIAware()
    u.GetDC.restype = g.CreateCompatibleDC.restype = g.CreateCompatibleBitmap.restype = W.HANDLE
    g.SelectObject.restype = W.HANDLE
    u.GetAncestor.restype = W.HWND
    u.GetDC.argtypes = [W.HWND]; u.ReleaseDC.argtypes = [W.HWND, W.HANDLE]
    g.CreateCompatibleDC.argtypes = [W.HANDLE]
    g.CreateCompatibleBitmap.argtypes = [W.HANDLE, C.c_int, C.c_int]
    g.SelectObject.argtypes = [W.HANDLE, W.HANDLE]
    g.DeleteObject.argtypes = g.DeleteDC.argtypes = [W.HANDLE]
    g.GetPixel.argtypes = [W.HANDLE, C.c_int, C.c_int]
    u.PrintWindow.argtypes = [W.HWND, W.HANDLE, W.UINT]
    u.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]

class THUMB(C.Structure):
    _fields_ = [("flags", W.DWORD), ("dest", W.RECT), ("src", W.RECT),
                ("opacity", C.c_ubyte), ("visible", W.BOOL), ("client", W.BOOL)]

def exe_of(h):
    pid = W.DWORD(); u.GetWindowThreadProcessId(W.HWND(h), C.byref(pid))
    k = C.windll.kernel32; k.OpenProcess.restype = W.HANDLE
    p = k.OpenProcess(0x1000, False, pid.value)
    if not p: return ""
    b = C.create_unicode_buffer(520); n = W.DWORD(520)
    k.QueryFullProcessImageNameW(W.HANDLE(p), 0, b, C.byref(n)); k.CloseHandle(W.HANDLE(p))
    return os.path.basename(b.value).lower()

PROC = None if sys.platform != "win32" else C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)

def windows():
    """{top window: (title, flash input window)}; finds Flash even when embedded in the launcher."""
    found = {}
    def top(h, _):
        if not u.IsWindowVisible(h): return True
        hits = []
        def child(c, _):
            b = C.create_unicode_buffer(100); u.GetClassNameW(W.HWND(c), b, 100)
            flash = "flash" in b.value.lower()
            if flash or exe_of(c).startswith("flashplayer"): hits.append((flash, c))
            return True
        child(h, 0); u.EnumChildWindows(W.HWND(h), PROC(child), 0)
        if hits:
            t = C.create_unicode_buffer(200); u.GetWindowTextW(W.HWND(h), t, 200)
            found[h] = (t.value or "Gunny", max(hits, key=lambda x: x[0])[1])
        return True
    u.EnumWindows(PROC(top), 0)
    return found

def client_size(h):
    r = W.RECT(); u.GetClientRect(h, C.byref(r)); return r.right, r.bottom

def pixel(h, x, y):
    """Read one client pixel, even if the window is covered (not minimised)."""
    w, ht = client_size(h)
    if not (0 <= x < w and 0 <= y < ht): return None
    dc = u.GetDC(h); mem = g.CreateCompatibleDC(dc); bmp = g.CreateCompatibleBitmap(dc, w, ht)
    old = g.SelectObject(mem, bmp)
    ok = u.PrintWindow(h, mem, 3)
    c = g.GetPixel(mem, x, y) if ok else None
    g.SelectObject(mem, old); g.DeleteObject(bmp); g.DeleteDC(mem); u.ReleaseDC(h, dc)
    return c

def key(h, vk, down):
    scan = u.MapVirtualKeyW(vk, 0)
    ext = 1 << 24 if 37 <= vk <= 40 else 0
    u.PostMessageW(h, 0x100 if down else 0x101, vk, 1 | scan << 16 | ext | (0 if down else 0xC0000000))

KEYS = [32, 37, 38, 39, 40] + list(range(48, 58)) + [c for c in range(65, 91) if c != 80]

class Panel(ttk.Frame):
    def __init__(self, app, h, title, target):
        super().__init__(app.area, relief="solid", borderwidth=1)
        self.app, self.h, self.target, self.name = app, h, target, title
        self.was_turn, self.busy, self.first, self.rec = False, False, True, None
        ttk.Label(self, text=title[:28]).pack(anchor="w")
        row = ttk.Frame(self); row.pack(fill="x")
        self.map = ttk.Combobox(row, values=list(app.cfg["shots"]), width=12)
        self.mode = ttk.Combobox(row, values=["Shoot", "Skip"], state="readonly", width=6)
        self.mode.set("Shoot"); self.map.pack(side="left"); self.mode.pack(side="left")
        self.on = tk.BooleanVar()
        ttk.Checkbutton(row, text="Run", variable=self.on, command=self.reset).pack(side="left")
        ttk.Button(self, text="Record shot for this map", command=self.record).pack(fill="x")
        self.status = ttk.Label(self, text="Idle"); self.status.pack(anchor="w")
        self.view = tk.Frame(self, bg="black"); self.view.pack(fill="both", expand=True)
        self.thumb = W.HANDLE()
        dwm.DwmRegisterThumbnail(W.HWND(app.top()), W.HWND(h), C.byref(self.thumb))

    def reset(self):
        self.first, self.was_turn = True, False

    def record(self):
        name = self.map.get().strip()
        if not name: return self.status.config(text="Type a map name first")
        self.on.set(False)
        self.rec, self.down, self.t0 = [], set(), None
        self.status.config(text="Recording: play one shot in the game")
        u.SetForegroundWindow(W.HWND(self.h))
        self.poll(name)

    def poll(self, name):
        if u.GetAncestor(u.GetForegroundWindow(), 2) == self.h:
            for vk in KEYS:
                held = bool(u.GetAsyncKeyState(vk) & 0x8000)
                if held == (vk in self.down): continue
                self.down ^= {vk}
                now = time.monotonic(); self.t0 = self.t0 or now
                self.rec.append([vk, held, int((now - self.t0) * 1000)])
                if vk == 32 and not held:
                    self.app.cfg["shots"][name] = self.rec; self.app.save()
                    for p in self.app.panels.values(): p.map["values"] = list(self.app.cfg["shots"])
                    return self.status.config(text=f"Saved: {name}")
        self.after(10, self.poll, name)

    def tick(self):
        t = self.app.cfg.get("turn")
        if not t: return self.status.config(text="Press 'Set turn pixel' once")
        if not self.on.get() or self.busy: return
        turn = pixel(self.h, t[0], t[1]) == t[2]
        if turn and not self.was_turn:
            if self.mode.get() == "Skip":
                key(self.target, 0x50, True); key(self.target, 0x50, False)
                self.status.config(text="Skipped turn")
            else:
                self.fire()
        self.was_turn = turn

    def fire(self):
        shot = self.app.cfg["shots"].get(self.map.get())
        if not shot: return self.status.config(text="No recorded shot for this map")
        # the game keeps the angle between turns, so arrows are replayed only once
        events = [e for e in shot if self.first or not 37 <= e[0] <= 40]
        self.first, self.busy = False, True
        base = events[0][2]
        for vk, down, ms in events:
            self.after(ms - base + 1, key, self.target, vk, down)
        def done():
            self.busy = False; self.status.config(text="Fired")
        self.after(events[-1][2] - base + 100, done)

    def place(self, **kw):
        super().place(**kw); self.update_idletasks()
        x = self.view.winfo_rootx() - self.app.winfo_rootx(); y = self.view.winfo_rooty() - self.app.winfo_rooty()
        vw, vh = self.view.winfo_width(), self.view.winfo_height()
        sw, sh = client_size(self.h)
        s = min(vw / max(sw, 1), vh / max(sh, 1))
        p = THUMB(1 | 8 | 16, W.RECT(x, y, x + int(sw * s), y + int(sh * s)), W.RECT(), 255, True, True)
        dwm.DwmUpdateThumbnailProperties(self.thumb, C.byref(p))

    def close(self):
        dwm.DwmUnregisterThumbnail(self.thumb); self.destroy()

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Gunny Helper"); self.geometry("1100x720")
        self.cfg = {"shots": {}, "turn": None}
        if os.path.exists(CFG):
            with open(CFG, encoding="utf-8") as f: self.cfg.update(json.load(f))
        side = ttk.Frame(self, width=190); side.pack(side="left", fill="y"); side.pack_propagate(False)
        ttk.Label(side, text="Game windows").pack()
        self.list = tk.Listbox(side); self.list.pack(fill="both", expand=True)
        for text, cmd in (("Set turn pixel", self.set_turn),):
            ttk.Button(side, text=text, command=cmd).pack(fill="x")
        self.canvas = tk.Canvas(self, highlightthickness=0); self.canvas.pack(side="left", fill="both", expand=True)
        self.area = self.canvas
        self.panels, self.size = {}, None
        self.bind_all("<MouseWheel>", self.scroll)
        self.offset = 0
        self.after(200, self.loop)

    def top(self):
        return u.GetAncestor(self.winfo_id(), 2)

    def scroll(self, e):
        self.offset = max(0, self.offset - e.delta // 2); self.size = None

    def layout(self):
        w = self.canvas.winfo_width() // 4
        h = max(int(w * 1.5), 300)
        rows = (len(self.panels) + 3) // 4
        self.offset = min(self.offset, max(0, rows * h - self.canvas.winfo_height()))
        for i, p in enumerate(self.panels.values()):
            p.place(x=i % 4 * w, y=i // 4 * h - self.offset, width=w - 4, height=h - 4)

    def loop(self):
        found = windows()
        changed = set(found) != set(self.panels)
        for h in set(self.panels) - set(found): self.panels.pop(h).close()
        for h in set(found) - set(self.panels): self.panels[h] = Panel(self, h, *found[h])
        if changed:
            self.list.delete(0, "end")
            for p in self.panels.values(): self.list.insert("end", p.name)
        size = (self.canvas.winfo_width(), self.canvas.winfo_height())
        if changed or size != self.size:
            self.size = size; self.layout()
        for p in self.panels.values(): p.tick()
        self.after(500, self.loop)

    def save(self):
        with open(CFG, "w", encoding="utf-8") as f: json.dump(self.cfg, f, indent=1)

    def set_turn(self):
        messagebox.showinfo("Turn pixel", "When it is your turn: press OK, then within 3 s hover the mouse over a spot that only looks like this on your turn.")
        def grab():
            pt = W.POINT(); u.GetCursorPos(C.byref(pt))
            h = u.GetAncestor(u.WindowFromPoint(pt), 2)
            if h not in self.panels: return messagebox.showerror("Turn pixel", "Mouse was not over a game window.")
            u.ScreenToClient(W.HWND(h), C.byref(pt))
            self.cfg["turn"] = [pt.x, pt.y, pixel(h, pt.x, pt.y)]; self.save()
            messagebox.showinfo("Turn pixel", "Saved.")
        u.WindowFromPoint.restype = W.HWND; u.WindowFromPoint.argtypes = [W.POINT]
        self.after(3000, grab)

if __name__ == "__main__":
    if sys.platform != "win32": sys.exit("Windows only")
    App().mainloop()
