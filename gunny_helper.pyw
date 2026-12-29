"""Gunny Helper - Windows only, Python 3.9+, no extra packages."""
import ctypes as C, json, math, os, sys, tkinter as tk
from ctypes import wintypes as W
from tkinter import ttk, simpledialog, messagebox

CFG = os.path.join(os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)), "gunny_config.json")

def reach(v, deg, wa, dy):
    """Horizontal distance when the shell comes down to height dy (gravity = 1)."""
    a = math.radians(deg); vy = v * math.sin(a)
    if vy * vy < 2 * dy: return None
    t = vy + math.sqrt(vy * vy - 2 * dy)
    return v * math.cos(a) * t + 0.5 * wa * t * t

def solve(m, deg, dist, dy, wind):
    """Power 1-100 that lands closest to dist, or None if out of range."""
    best = min(((abs(r - dist), p / 10) for p in range(10, 1001)
                if (r := reach(m["kv"] * p / 10, deg, m["kw"] * wind, dy)) is not None), default=None)
    return best[1] if best and best[0] <= max(0.02 * dist, 0.1) else None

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

def windows(words):
    found = {}
    def cb(h, _):
        b = C.create_unicode_buffer(200); u.GetWindowTextW(h, b, 200)
        if u.IsWindowVisible(h) and b.value != "Gunny Helper" and any(w in b.value.lower() for w in words):
            found[h] = b.value
        return True
    u.EnumWindows(C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)(cb), 0)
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

class Panel(ttk.Frame):
    def __init__(self, app, h, title):
        super().__init__(app.area, relief="solid", borderwidth=1)
        self.app, self.h, self.armed, self.was_turn, self.busy = app, h, False, False, False
        self.name = title
        ttk.Label(self, text=title[:28]).pack(anchor="w")
        row = ttk.Frame(self); row.pack(fill="x")
        self.map = ttk.Combobox(row, values=list(app.cfg["maps"]), state="readonly", width=10)
        self.mode = ttk.Combobox(row, values=["Shoot", "Skip"], state="readonly", width=6)
        self.mode.set("Skip"); self.map.pack(side="left"); self.mode.pack(side="left")
        self.on = tk.BooleanVar()
        ttk.Checkbutton(row, text="Run", variable=self.on).pack(side="left")
        row = ttk.Frame(self); row.pack(fill="x")
        self.inp = {}
        for k, label, d in (("dist", "Dist", "10"), ("dy", "Height", "0"), ("wind", "Wind", "0"), ("ang", "Angle", "50"), ("cur", "Now", "50")):
            f = ttk.Frame(row); f.pack(side="left", expand=True)
            ttk.Label(f, text=label).pack()
            self.inp[k] = ttk.Entry(f, width=4); self.inp[k].insert(0, d); self.inp[k].pack()
        ttk.Button(self, text="Arm one shot", command=self.arm).pack(fill="x")
        self.status = ttk.Label(self, text="Idle"); self.status.pack(anchor="w")
        self.view = tk.Frame(self, bg="black"); self.view.pack(fill="both", expand=True)
        self.thumb = W.HANDLE()
        dwm.DwmRegisterThumbnail(W.HWND(app.top()), W.HWND(h), C.byref(self.thumb))

    def arm(self):
        try:
            m = self.app.cfg["maps"][self.map.get()]
            v = {k: float(e.get()) for k, e in self.inp.items()}
        except (KeyError, ValueError):
            return self.status.config(text="Pick a map and enter numbers")
        p = solve(m, v["ang"], v["dist"], v["dy"], v["wind"])
        if p is None: return self.status.config(text="Out of range: change angle")
        self.shot, self.armed = (p, v["ang"], round(v["ang"] - v["cur"])), True
        self.status.config(text=f"Armed: {v['ang']:g}°, power {p:.1f}")

    def tick(self):
        t = self.app.cfg.get("turn")
        if not (self.on.get() and t) or self.busy:
            return
        turn = pixel(self.h, t[0], t[1]) == t[2]
        if turn and not self.was_turn:
            if self.mode.get() == "Skip":
                key(self.h, 0x50, True); key(self.h, 0x50, False); self.status.config(text="Skipped turn")
            elif self.armed:
                self.fire()
            else:
                self.status.config(text="YOUR TURN: enter values and Arm")
                self.was_turn = False
                return
        self.was_turn = turn

    def fire(self):
        power, ang, steps = self.shot
        self.armed, self.busy = False, True
        seq = [ord(c) for c in self.app.cfg.get("items", "") if c.isalnum()]
        seq = [c - 32 if c > 96 else c for c in seq] + [38 if steps > 0 else 40] * abs(steps)
        def step(i=0):
            if i < len(seq):
                key(self.h, seq[i], True); key(self.h, seq[i], False)
                return self.after(90, step, i + 1)
            key(self.h, 32, True)
            self.after(int(self.app.cfg["charge"] * power * 10), release)
        def release():
            key(self.h, 32, False); self.busy = False
            self.inp["cur"].delete(0, "end"); self.inp["cur"].insert(0, f"{ang:g}")
            self.status.config(text=f"Fired power {power:.1f}")
        step()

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
        self.cfg = {"maps": {}, "turn": None, "items": "", "charge": 4.0, "titles": "gunny,flash"}
        if os.path.exists(CFG):
            with open(CFG, encoding="utf-8") as f: self.cfg.update(json.load(f))
        side = ttk.Frame(self, width=190); side.pack(side="left", fill="y"); side.pack_propagate(False)
        ttk.Label(side, text="Game windows").pack()
        self.list = tk.Listbox(side); self.list.pack(fill="both", expand=True)
        for text, cmd in (("Calibrate map", self.calibrate), ("Set turn pixel", self.set_turn), ("Settings", self.settings)):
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
        found = windows([s.strip().lower() for s in self.cfg["titles"].split(",") if s.strip()])
        changed = set(found) != set(self.panels)
        for h in set(self.panels) - set(found): self.panels.pop(h).close()
        for h in set(found) - set(self.panels): self.panels[h] = Panel(self, h, found[h])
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

    def ask(self, text, initial=None):
        return simpledialog.askfloat("Calibrate", text, initialvalue=initial, parent=self)

    def calibrate(self):
        name = simpledialog.askstring("Calibrate", "Map name:", parent=self)
        if not name: return
        a = self.ask("Test shot with NO wind, flat ground.\nAngle:", 50)
        p = self.ask("Power (0-100):", 50); d = self.ask("Distance it travelled:", 10)
        if not (a and p and d) or not 0 < a < 90: return
        kv = math.sqrt(d / math.sin(math.radians(2 * a))) / p
        kw = 0.0
        wind = self.ask("Second shot, same angle and power, WITH wind.\nWind (+ toward target, 0 to skip):", 0)
        if wind:
            d2 = self.ask("Distance it travelled:", d)
            if d2: kw = (d2 - d) / (0.5 * (2 * kv * p * math.sin(math.radians(a))) ** 2 * wind)
        self.cfg["maps"][name] = {"kv": kv, "kw": kw}; self.save()
        for panel in self.panels.values(): panel.map["values"] = list(self.cfg["maps"])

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

    def settings(self):
        for k, label in (("titles", "Window title words (comma separated)"), ("items", "Item keys pressed before a shot"), ("charge", "Seconds to charge 0 to 100 power")):
            v = simpledialog.askstring("Settings", label, initialvalue=str(self.cfg[k]), parent=self)
            if v is None: continue
            try: self.cfg[k] = float(v) if k == "charge" else v
            except ValueError: pass
        self.save()

if __name__ == "__main__":
    if sys.platform != "win32": sys.exit("Windows only")
    App().mainloop()
