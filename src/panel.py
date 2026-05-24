#!/usr/bin/env python3
"""AI Chat — GTK4 layer-shell sidebar panel.

Uses raw GTK4 (no Gtk.Application / D-Bus) to avoid stale bus name issues
when toggling the panel via pkill.
"""

import gi
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")

from gi.repository import Gtk, Gdk, GLib, Pango, Gio, GdkPixbuf, Gtk4LayerShell as LS

W, H = 400, 600
MON = sys.argv[1] if len(sys.argv) > 1 else None
BASE = os.path.dirname(os.path.abspath(__file__))
STATE_F = os.path.join(os.environ.get("XDG_STATE_HOME",
                       os.path.expanduser("~/.local/state")), "ai-chat.json")

PROVIDERS = {
    "claude": {
        "name": "Claude",
        "model": "Opus 4.7",
        "icon": os.path.join(BASE, "icons/claude.svg"),
        "cmd": ["claude", "-p", "--dangerously-skip-permissions",
                "--output-format", "stream-json", "--verbose"],
        "stream": True,
        "accent": "#e8a55a",
    },
    "agy": {
        "name": "Antigravity",
        "model": "Gemini 3.1 Pro",
        "icon": os.path.join(BASE, "icons/gemini.svg"),
        "cmd": ["agy", "-p", "--dangerously-skip-permissions"],
        "stream": False,
        "accent": "#8b5cf6",
    },
}

CSS = """
* { transition: 150ms ease; }

.root {
    background: rgba(16, 10, 24, 0.94);
    border-right: 1px solid rgba(255,63,240,0.08);
}

.hdr {
    padding: 8px 14px;
    background: rgba(22, 12, 34, 0.98);
    border-bottom: 1px solid rgba(255,63,240,0.08);
}

.model-label { font-size: 12px; font-weight: 600; color: #ffe0f3; }
.model-sub   { font-size: 9px;  color: rgba(255,208,232,0.4); font-weight: 500; letter-spacing: 0.3px; }

.hbtn {
    min-height: 28px; min-width: 28px; border-radius: 8px; padding: 0;
    font-size: 13px; color: rgba(255,208,232,0.35);
    background: transparent; border: 1px solid rgba(255,63,240,0.06);
    -gtk-icon-size: 14px;
}
.hbtn:hover { color: #ffe0f3; background: rgba(255,63,240,0.06); border-color: rgba(255,63,240,0.15); }
.hbtn image { color: rgba(255,208,232,0.35); -gtk-icon-size: 14px; }
.hbtn:hover image { color: #ffe0f3; }

popover, popover > contents {
    background: rgba(22,12,34,0.98);
    border: none; border-radius: 12px;
    padding: 0; box-shadow: none;
}
popover { border: 1px solid rgba(255,63,240,0.15); }
popover > contents { padding: 6px; }

.popt {
    padding: 8px 12px; border-radius: 8px; font-size: 12px;
    color: #ffd0e8; background: transparent; border: none; min-height: 36px;
}
.popt:hover { background: rgba(255,63,240,0.08); }
.popt.act   { background: rgba(255,63,240,0.10); }
.popt-model { font-size: 10px; color: rgba(255,208,232,0.4); }
.popt-name  { font-size: 12px; font-weight: 500; }

.bubble { padding: 10px 14px; margin: 2px 12px; border-radius: 14px; }
.b-you  { background: rgba(255,63,240,0.06); margin-left: 50px; border: 1px solid rgba(255,63,240,0.06); }
.b-ai   { background: rgba(255,255,255,0.02); margin-right: 24px; }
.b-text { color: rgba(255,224,243,0.88); font-size: 13px; }
.b-you .b-text { color: rgba(255,224,243,0.75); font-size: 12.5px; }
.b-head { font-size: 9px; font-weight: 600; letter-spacing: 0.4px; opacity: 0.45; margin-bottom: 2px; }

.think-block {
    padding: 8px 12px; margin: 2px 12px;
    border-radius: 10px;
    background: rgba(124,58,237,0.04);
    border-left: 2px solid rgba(124,58,237,0.25);
}
.think-label {
    font-size: 8px; font-weight: 700; letter-spacing: 0.6px;
    color: rgba(168,120,255,0.5); margin-bottom: 3px;
}
.think-text { font-size: 11.5px; color: rgba(168,120,255,0.5); font-style: italic; }

.welc     { opacity: 0.25; }
.welc-txt { font-size: 11px; color: #ffd0e8; }

.izone { padding: 8px 12px 10px 12px; background: rgba(22,12,34,0.98); border-top: 1px solid rgba(255,63,240,0.06); }
.iframe { background: rgba(255,255,255,0.02); border: 1px solid rgba(255,63,240,0.08); border-radius: 14px; }
.iframe:focus-within { border-color: rgba(255,63,240,0.22); }
.itxt { background: transparent; color: #ffe0f3; font-size: 13px; padding: 10px 14px 4px 14px; border: none; }
.ibar { padding: 0 8px 6px 8px; }
.ibtn { min-height: 24px; min-width: 24px; border-radius: 6px; padding: 0 4px; font-size: 11px; color: rgba(255,208,232,0.25); background: transparent; border: none; }
.ibtn:hover { color: rgba(255,208,232,0.6); }
.isend { min-height: 26px; border-radius: 8px; padding: 0 12px; font-size: 10px; font-weight: 600; letter-spacing: 0.5px; color: rgba(16,10,24,0.9); background: rgba(255,63,240,0.6); border: none; }
.isend:hover { background: rgba(255,63,240,0.85); }
.isend:disabled { opacity: 0.1; }

.att-info { font-size: 9px; color: rgba(255,63,240,0.4); padding: 2px 14px 0 14px; }
.status  { font-size: 9px; color: rgba(255,95,223,0.35); padding: 3px 14px 0 14px; }
"""


def load_st():
    try:
        with open(STATE_F) as f: return json.load(f)
    except: return {}


def save_st(s):
    os.makedirs(os.path.dirname(STATE_F), exist_ok=True)
    with open(STATE_F, "w") as f: json.dump(s, f)


class Panel(Gtk.Application):
    def __init__(self):
        app_id = "org.omarchy.aichat"
        super().__init__(application_id=app_id,
                         flags=Gio.ApplicationFlags.NON_UNIQUE)
        s = load_st()
        self.prov = s.get("prov", "claude")
        self.convs = s.get("convs", {k: [] for k in PROVIDERS})
        self.busy = False
        self.expanded = False
        self.files = []

    def do_activate(self):
        cp = Gtk.CssProvider()
        cp.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), cp, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.win = Gtk.Window(application=self)
        self.win.set_default_size(W, H)

        LS.init_for_window(self.win)
        LS.set_layer(self.win, LS.Layer.TOP)
        LS.set_namespace(self.win, "ai-chat")
        if MON:
            d = Gdk.Display.get_default()
            for i in range(d.get_monitors().get_n_items()):
                m = d.get_monitors().get_item(i)
                if m.get_connector() == MON:
                    LS.set_monitor(self.win, m); break
        LS.set_anchor(self.win, LS.Edge.LEFT, True)
        LS.set_anchor(self.win, LS.Edge.TOP, True)
        LS.set_keyboard_mode(self.win, LS.KeyboardMode.ON_DEMAND)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.add_css_class("root")
        self.win.set_child(root)

        # ── HEADER ──
        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        hdr.add_css_class("hdr")

        sparkle = Gtk.Image.new_from_file(os.path.join(BASE, "icons/sparkle.svg"))
        sparkle.set_pixel_size(18)
        hdr.append(sparkle)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        info.set_hexpand(True)
        self.lbl_name = Gtk.Label(halign=Gtk.Align.START)
        self.lbl_name.add_css_class("model-label")
        self.lbl_mod = Gtk.Label(halign=Gtk.Align.START)
        self.lbl_mod.add_css_class("model-sub")
        self._upd_hdr()
        info.append(self.lbl_name); info.append(self.lbl_mod)
        hdr.append(info)

        sw = Gtk.MenuButton()
        sw.add_css_class("hbtn")
        self.sw_icon = Gtk.Image.new_from_file(PROVIDERS[self.prov]["icon"])
        self.sw_icon.set_pixel_size(16)
        sw.set_child(self.sw_icon)
        pop = Gtk.Popover()
        pb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        for pid, pi in PROVIDERS.items():
            o = Gtk.Button()
            o.add_css_class("popt")
            if pid == self.prov: o.add_css_class("act")
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            ic = Gtk.Image.new_from_file(pi["icon"]); ic.set_pixel_size(18)
            row.append(ic)
            tx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            n = Gtk.Label(label=pi["name"], halign=Gtk.Align.START); n.add_css_class("popt-name")
            m = Gtk.Label(label=pi["model"], halign=Gtk.Align.START); m.add_css_class("popt-model")
            tx.append(n); tx.append(m)
            row.append(tx)
            o.set_child(row)
            o.connect("clicked", self._pick, pid, pop)
            pb.append(o)
            setattr(self, f"_po{pid}", o)
        pop.set_child(pb); sw.set_popover(pop)
        hdr.append(sw)

        eb = Gtk.Button(); eb.add_css_class("hbtn")
        eb.set_icon_name("view-fullscreen-symbolic")
        eb.connect("clicked", self._expand)
        self._eb = eb; hdr.append(eb)

        nb = Gtk.Button(); nb.add_css_class("hbtn")
        nb.set_icon_name("tab-new-symbolic")
        nb.connect("clicked", self._new)
        hdr.append(nb)

        root.append(hdr)

        # ── MESSAGES ──
        self.sc = Gtk.ScrolledWindow(vexpand=True)
        self.sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.mb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.END)
        self.sc.set_child(self.mb)
        root.append(self.sc)

        self.att = Gtk.Label(halign=Gtk.Align.START, visible=False)
        self.att.add_css_class("att-info")
        root.append(self.att)

        # ── INPUT ──
        iz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        iz.add_css_class("izone")

        fr = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        fr.add_css_class("iframe")

        self.tv = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, hexpand=True)
        self.tv.add_css_class("itxt")

        kc = Gtk.EventControllerKey()
        kc.connect("key-pressed", self._key)
        self.tv.add_controller(kc)

        tvs = Gtk.ScrolledWindow(max_content_height=72, propagate_natural_height=True)
        tvs.set_child(self.tv)
        fr.append(tvs)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        bar.add_css_class("ibar")
        ab = Gtk.Button(); ab.add_css_class("ibtn")
        ab.set_icon_name("mail-attachment-symbolic")
        ab.set_tooltip_text("Attach or Ctrl+V paste")
        ab.connect("clicked", self._attach_file)
        bar.append(ab)
        bar.append(Gtk.Box(hexpand=True))
        self.sbtn = Gtk.Button(label="SEND"); self.sbtn.add_css_class("isend")
        self.sbtn.connect("clicked", self._send)
        bar.append(self.sbtn)
        fr.append(bar)

        iz.append(fr)
        self.stat = Gtk.Label(halign=Gtk.Align.START); self.stat.add_css_class("status")
        iz.append(self.stat)
        root.append(iz)

        self._render()
        self.win.present()
        self.tv.grab_focus()

    def run(self, *args):
        super().run(*args)

    # ── header ──
    def _upd_hdr(self):
        pi = PROVIDERS[self.prov]
        self.lbl_name.set_text(pi["name"])
        self.lbl_mod.set_text(pi["model"])

    def _pick(self, _b, pid, pop):
        pop.popdown()
        for k in PROVIDERS:
            o = getattr(self, f"_po{k}", None)
            if o:
                if k == pid: o.add_css_class("act")
                else: o.remove_css_class("act")
        self.prov = pid
        self.sw_icon.set_from_file(PROVIDERS[pid]["icon"])
        self._upd_hdr(); self._persist(); self._render()

    def _expand(self, _b):
        self.expanded = not self.expanded
        LS.set_anchor(self.win, LS.Edge.BOTTOM, self.expanded)
        if not self.expanded:
            self.win.set_default_size(W, H)

    def _new(self, _b):
        self.convs[self.prov] = []; self.files.clear()
        self.att.set_visible(False); self._persist(); self._render()

    # ── input ──
    def _key(self, _c, kv, _kc, st):
        ctrl = bool(st & Gdk.ModifierType.CONTROL_MASK)
        if kv == Gdk.KEY_Return and not (st & Gdk.ModifierType.SHIFT_MASK):
            self._send(None); return True
        if kv == Gdk.KEY_Escape:
            self.win.close(); return True
        if kv == Gdk.KEY_v and ctrl:
            clip = Gdk.Display.get_default().get_clipboard()
            clip.read_texture_async(None, self._on_paste_img)
        return False

    def _on_paste_img(self, clip, res):
        try:
            tex = clip.read_texture_finish(res)
            if tex:
                p = os.path.join(tempfile.gettempdir(), f"ai-paste-{len(self.files)}.png")
                tex.save_to_png(p)
                self.files.append(p); self._show_att()
        except: pass

    def _attach_file(self, _b):
        d = Gtk.FileDialog()
        d.open(self.win, None, self._on_file)

    def _on_file(self, d, res):
        try:
            self.files.append(d.open_finish(res).get_path())
            self._show_att()
        except: pass

    def _show_att(self):
        self.att.set_text("  ".join(f"📎 {os.path.basename(f)}" for f in self.files))
        self.att.set_visible(True)

    def _txt(self):
        b = self.tv.get_buffer()
        return b.get_text(b.get_start_iter(), b.get_end_iter(), False).strip()

    def _send(self, _b):
        txt = self._txt()
        if not txt or self.busy: return
        self.tv.get_buffer().set_text("")
        self.busy = True; self.sbtn.set_sensitive(False)

        show = txt
        if self.files:
            show += "\n" + " ".join(f"📎 {os.path.basename(f)}" for f in self.files)

        ms = self.convs.setdefault(self.prov, [])
        ms.append({"role": "you", "text": show})
        ms.append({"role": "ai", "text": "", "thinking": "", "prov": self.prov})
        self._render(); self.stat.set_text("thinking…")

        prov, msg, att = self.prov, txt, list(self.files)
        self.files.clear(); self.att.set_visible(False)
        threading.Thread(target=self._run, args=(prov, msg, att), daemon=True).start()

    # ── AI backend ──
    def _run(self, prov, msg, att):
        pi = PROVIDERS[prov]
        for f in att:
            try: msg += f"\n\n--- {os.path.basename(f)} ---\n{open(f).read()}"
            except: msg += f"\n[unreadable: {f}]"

        cmd = list(pi["cmd"]) + [msg]
        env = os.environ.copy(); env["NO_COLOR"] = "1"
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            if pi["stream"]:
                tp, xp = [], []
                for ln in iter(proc.stdout.readline, b""):
                    r = ln.decode("utf-8", errors="replace").strip()
                    if not r: continue
                    try: d = json.loads(r)
                    except: continue
                    if d.get("type") == "assistant":
                        for p in d.get("message", {}).get("content", []):
                            if p.get("type") == "thinking":
                                xp.append(p.get("thinking", ""))
                                GLib.idle_add(self.stat.set_text, "reasoning…")
                            elif p.get("type") == "text":
                                tp.append(p.get("text", ""))
                                GLib.idle_add(self.stat.set_text, "writing…")
                            GLib.idle_add(self._upmsg, prov, "".join(tp), "".join(xp))
            else:
                full = []
                for ln in iter(proc.stdout.readline, b""):
                    full.append(ln.decode("utf-8", errors="replace"))
                    GLib.idle_add(self._upmsg, prov, "".join(full), "")
                if not full:
                    e = proc.stderr.read().decode("utf-8", errors="replace").strip()
                    if e: GLib.idle_add(self._upmsg, prov, f"Error: {e}", "")
            proc.wait()
        except Exception as e:
            GLib.idle_add(self._upmsg, prov, f"Error: {e}", "")
        GLib.idle_add(self._done)

    def _upmsg(self, prov, text, thinking):
        ms = self.convs.get(prov, [])
        if ms and ms[-1]["role"] == "ai":
            ms[-1]["text"] = text.strip()
            ms[-1]["thinking"] = thinking.strip()
            self._render()

    def _done(self):
        self.busy = False; self.sbtn.set_sensitive(True)
        self.stat.set_text(""); self._persist(); self.tv.grab_focus()

    # ── render ──
    def _render(self):
        while (c := self.mb.get_first_child()): self.mb.remove(c)
        ms = self.convs.get(self.prov, [])

        if not ms:
            w = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                        valign=Gtk.Align.CENTER, vexpand=True, halign=Gtk.Align.CENTER)
            w.add_css_class("welc")
            ic = Gtk.Image.new_from_file(PROVIDERS[self.prov]["icon"]); ic.set_pixel_size(40)
            w.append(ic)
            t = Gtk.Label(label="Start a conversation"); t.add_css_class("welc-txt")
            w.append(t)
            self.mb.append(w); return

        for m in ms:
            if m["role"] == "you":
                b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                b.add_css_class("bubble"); b.add_css_class("b-you")
                l = Gtk.Label(label=m["text"], wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                              halign=Gtk.Align.END, selectable=True)
                l.add_css_class("b-text"); b.append(l); self.mb.append(b)

            elif m["role"] == "ai":
                pv = m.get("prov", self.prov)
                pi = PROVIDERS.get(pv, {})

                # Thinking block — separate, always visible
                th = m.get("thinking", "")
                if th:
                    tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                    tb.add_css_class("think-block")
                    tl_hdr = Gtk.Label(label="THINKING")
                    tl_hdr.add_css_class("think-label"); tl_hdr.set_halign(Gtk.Align.START)
                    tb.append(tl_hdr)
                    tl = Gtk.Label(label=th, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                                   halign=Gtk.Align.START, selectable=True)
                    tl.add_css_class("think-text"); tb.append(tl)
                    self.mb.append(tb)

                # Response block
                tx = m.get("text", "")
                if tx or not th:
                    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                    b.add_css_class("bubble"); b.add_css_class("b-ai")

                    hr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                    hic = Gtk.Image.new_from_file(pi.get("icon", "")); hic.set_pixel_size(12)
                    hr.append(hic)
                    hl = Gtk.Label(label=pi.get("model", "").upper()); hl.add_css_class("b-head")
                    hr.append(hl); b.append(hr)

                    if tx:
                        l = Gtk.Label(label=tx, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                                      halign=Gtk.Align.START, selectable=True)
                        l.add_css_class("b-text"); b.append(l)
                    self.mb.append(b)

        GLib.timeout_add(50, lambda: (
            self.sc.get_vadjustment().set_value(self.sc.get_vadjustment().get_upper()), False)[-1])

    def _persist(self):
        save_st({"prov": self.prov, "convs": self.convs})


if __name__ == "__main__":
    Panel().run()
