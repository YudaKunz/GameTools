#!/usr/bin/env python3
"""
GameTools UI — Native GTK4 + Libadwaita + Cairo untuk CachyOS Linux (Niri Wayland).
"""

from __future__ import annotations

try:
    import gt_i18n as _i18n
except ImportError:
    import os as _gt_os, sys as _gt_sys
    for _gt_p in ("/usr/lib/game-booster", _gt_os.path.dirname(_gt_os.path.abspath(__file__))):
        if _gt_p not in _gt_sys.path:
            _gt_sys.path.insert(0, _gt_p)
    try:
        import gt_i18n as _i18n
    except ImportError:
        class _GtFallbackI18n:
            SUPPORTED_LANGS = ("auto", "en", "id")
            detect_system_lang = staticmethod(lambda: "en")
            get_configured_lang = staticmethod(lambda: "auto")
            get_lang = staticmethod(lambda: "en")
            set_configured_lang = staticmethod(lambda c: c)
            tr = staticmethod(lambda s: s)
            trf = staticmethod(lambda s, **kw: s.format(**kw))
        _i18n = _GtFallbackI18n()
_tr = _i18n.tr
_trf = _i18n.trf

import re as _gt_re_amp

def _gt_esc_amp(_s):
    if not isinstance(_s, str) or "&" not in _s:
        return _s
    return _gt_re_amp.sub(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)", "&amp;", _s)


import json
import math
import os
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

import os
os.environ.setdefault("GSK_RENDERER", "gl")
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
import cairo
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/game-booster-{os.getuid()}")
SOCKET_PATH = RUNTIME_DIR / "game-booster.sock"
DAEMON_SCRIPT = Path("/usr/lib/game-booster/daemon.py")

CSS = """
window, .background {
    background-color: #0d111a;
    color: #e6edf7;
}
headerbar {
    background-color: #111726;
    border-bottom: 1px solid rgba(148, 163, 184, 0.14);
}
.gm-card {
    background-color: #141b2d;
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 16px;
    padding: 16px;
}
.gm-card-active {
    background: linear-gradient(135deg, rgba(16, 185, 129, 0.16), rgba(14, 165, 233, 0.10));
    border: 1px solid rgba(16, 185, 129, 0.55);
}
.gm-pill-idle {
    background-color: rgba(148, 163, 184, 0.16);
    color: #cbd5e1;
    border-radius: 999px;
    padding: 4px 12px;
    font-weight: 700;
    font-size: 11px;
}
.gm-pill-game {
    background-color: rgba(16, 185, 129, 0.22);
    color: #34d399;
    border: 1px solid rgba(52, 211, 153, 0.45);
    border-radius: 999px;
    padding: 4px 12px;
    font-weight: 800;
    font-size: 11px;
}
.gm-pill-coding {
    background-color: rgba(56, 189, 248, 0.20);
    color: #38bdf8;
    border-radius: 999px;
    padding: 4px 12px;
    font-weight: 700;
    font-size: 11px;
}
.gm-pill-media {
    background-color: rgba(192, 132, 252, 0.20);
    color: #c084fc;
    border-radius: 999px;
    padding: 4px 12px;
    font-weight: 700;
    font-size: 11px;
}
.gm-badge {
    background-color: rgba(56, 189, 248, 0.16);
    color: #7dd3fc;
    border-radius: 8px;
    padding: 2px 8px;
    font-size: 10px;
    font-weight: 700;
}
.gm-badge-exe {
    background-color: rgba(245, 158, 11, 0.18);
    color: #fbbf24;
}
.gm-badge-run {
    background-color: rgba(16, 185, 129, 0.24);
    color: #34d399;
}
.gm-mode-btn {
    border-radius: 14px;
    padding: 12px 14px;
    background-color: #192238;
    border: 1px solid rgba(148, 163, 184, 0.18);
    font-weight: 700;
}
.gm-mode-btn:hover {
    background-color: #212e4b;
}
.gm-mode-selected-game {
    background: linear-gradient(135deg, #059669, #0284c7);
    color: #ffffff;
    border-color: #34d399;
}
.gm-mode-selected-coding {
    background: linear-gradient(135deg, #0284c7, #2563eb);
    color: #ffffff;
    border-color: #38bdf8;
}
.gm-mode-selected-media {
    background: linear-gradient(135deg, #7c3aed, #9333ea);
    color: #ffffff;
    border-color: #c084fc;
}
.gm-mode-selected-idle {
    background-color: #334155;
    color: #ffffff;
    border-color: #64748b;
}
.gm-chip {
    border-radius: 999px;
    padding: 4px 12px;
    font-size: 12px;
    background-color: #1b243b;
}
.gm-chip-active {
    background-color: #0284c7;
    color: #ffffff;
}
.gm-log {
    font-family: monospace;
    font-size: 11px;
    background-color: #0a0e16;
    border-radius: 10px;
    padding: 10px;
    color: #93c5fd;
}
.gm-dim {
    color: #94a3b8;
    font-size: 12px;
}
.gm-title-lg {
    font-size: 19px;
    font-weight: 800;
}
.gm-section-title {
    font-size: 13px;
    font-weight: 700;
    color: #94a3b8;
}
"""


def ipc_call(payload: dict[str, Any], timeout: float = 2.5) -> dict[str, Any]:
    if not SOCKET_PATH.exists():
        return {"ok": False, "error": _tr("Daemon is not running")}
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(str(SOCKET_PATH))
        s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            data = s.recv(65536)
            if not data:
                break
            chunks.append(data)
            if b"\n" in data:
                break
        return json.loads(b"".join(chunks).decode("utf-8", errors="ignore"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        s.close()


def hex_to_rgb(hx: str) -> tuple[float, float, float]:
    hx = hx.lstrip("#")
    return int(hx[0:2], 16) / 255.0, int(hx[2:4], 16) / 255.0, int(hx[4:6], 16) / 255.0



def _get_cpu_model_name() -> str:
    import re as _re
    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if line.lower().startswith("model name"):
                    _, val = line.split(":", 1)
                    name = _re.sub(r"\(R\)|\(TM\)|\bCPU\b|@.*$", "", val.strip(), flags=_re.I)
                    name = _re.sub(r"\s+", " ", name).strip()
                    if name:
                        return name
    except OSError:
        pass
    return "CPU"


# === GB_PRO_UI_START ===
def _gb_pro_attach_ui(group) -> None:
    import json as _json
    import os as _os
    import shutil as _sh
    import socket as _sock
    import subprocess as _sp
    import threading as _th
    from gi.repository import Adw, GLib, Gtk

    def _sock_path() -> str:
        sp = globals().get("SOCKET_PATH")
        if sp:
            return str(sp)
        xdg = _os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{_os.getuid()}"
        return _os.path.join(xdg, "game-booster.sock")

    def _rpc(payload: dict) -> dict:
        try:
            with _sock.socket(_sock.AF_UNIX, _sock.SOCK_STREAM) as s:
                s.settimeout(3.5)
                s.connect(_sock_path())
                s.sendall((_json.dumps(payload) + "\n").encode("utf-8"))
                chunks = []
                while True:
                    d = s.recv(4096)
                    if not d:
                        break
                    chunks.append(d)
                    if b"\n" in d:
                        break
            raw = b"".join(chunks).split(b"\n", 1)[0].decode("utf-8", errors="ignore").strip()
            return _json.loads(raw) if raw else {"ok": False}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _safe_row(title: str, subtitle: str) -> Adw.ActionRow:
        r = Adw.ActionRow(title=_gt_esc_amp(title), subtitle=_gt_esc_amp(subtitle))
        if hasattr(r, "set_use_markup"):
            r.set_use_markup(False)
        return r

    def _snap_mhz(val: int, hmin: int, hmax: int, avail: list[int]) -> int:
        clamped = max(hmin, min(int(val), hmax))
        if avail:
            return min(avail, key=lambda x: abs(x - clamped))
        step = 100 if (hmax - hmin) >= 1200 else 50
        snapped = hmin + round((clamped - hmin) / step) * step
        return max(hmin, min(snapped, hmax))

    def _build_dynamic_cpu_presets(hmin: int, hmax: int, avail: list[int]) -> list[tuple[str, int | None, int | None]]:
        if hmin <= 0 or hmax < hmin:
            return [(_tr("Not Supported on This Hardware"), None, None)]
        span = hmax - hmin
        p1_hi = _snap_mhz(hmin + round(span * 0.20), hmin, hmax, avail)
        p2_hi = _snap_mhz(hmin + round(span * 0.40), hmin, hmax, avail)
        p3_lo = _snap_mhz(hmin + round(span * 0.25), hmin, hmax, avail)
        p3_hi = _snap_mhz(hmin + round(span * 0.65), hmin, hmax, avail)
        p4_lo = _snap_mhz(hmin + round(span * 0.45), hmin, hmax, avail)
        p4_hi = _snap_mhz(hmin + round(span * 0.85), hmin, hmax, avail)
        p5_lo = _snap_mhz(hmin + round(span * 0.65), hmin, hmax, avail)
        p5_hi = _snap_mhz(hmin + round(span * 0.95), hmin, hmax, avail)
        return [
            (_trf("Dynamic ({hmin}-{hmax} MHz • Default)", hmin=hmin, hmax=hmax), 0, 0),
            (_trf("Very Low / Cool ({hmin}-{p1_hi} MHz)", hmin=hmin, p1_hi=p1_hi), hmin, p1_hi),
            (_trf("Low Power Saver ({hmin}-{p2_hi} MHz)", hmin=hmin, p2_hi=p2_hi), hmin, p2_hi),
            (_trf("Balanced • GPU Headroom ({p3_lo}-{p3_hi} MHz)", p3_lo=p3_lo, p3_hi=p3_hi), p3_lo, p3_hi),
            (_trf("High Gaming ({p4_lo}-{p4_hi} MHz)", p4_lo=p4_lo, p4_hi=p4_hi), p4_lo, p4_hi),
            (_trf("High Performance ({p5_lo}-{p5_hi} MHz)", p5_lo=p5_lo, p5_hi=p5_hi), p5_lo, p5_hi),
            (_trf("Maximum Full ({hmax}-{hmax} MHz)", hmax=hmax), hmax, hmax),
            (_tr("Custom (Manual Values)"), None, None),
        ]

    state = {
        "busy": True,
        "keep_on_close": True,
        "close_hooked": False,
        "cpu_supported": True,
        "cpu_hw_min": 0,
        "cpu_hw_max": 0,
        "cpu_avail": [],
        "cpu_presets": [(_tr("Reading CPU specifications..."), None, None)],
        "gpu_supported": True,
        "gpu_steps": [0],
        "hw_sig_ui": "",
        "cpu_spins_init": False,
        "last_cpu_cfg": None,
    }
    switches: dict[str, Gtk.Switch] = {}
    profile_keys = ["custom", "idle", "balanced", "cpu_focus", "gpu_focus", "max_spec"]

    def _set_gui_nice(low: bool) -> None:
        try:
            _os.setpriority(_os.PRIO_PROCESS, 0, 5 if low else 0)
        except OSError:
            pass

    def _async_rpc(payload: dict, cb=None) -> None:
        def _w() -> None:
            res = _rpc(payload)
            if cb is not None:
                GLib.idle_add(cb, res)
        _th.Thread(target=_w, daemon=True).start()

    # 1. Header status live + tombol Boost & Lepas
    status_row = _safe_row(_gt_esc_amp(_tr("Pro Engine & Real Hardware Status")), _gt_esc_amp(_tr("Loading kernel sensors...")))
    hdr_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    hdr_btns.set_valign(Gtk.Align.CENTER)
    btn_boost = Gtk.Button(label="Boost Sekarang")
    btn_boost.add_css_class("suggested-action")
    btn_revert = Gtk.Button(label=_tr("Normal / Release"))
    hdr_btns.append(btn_boost)
    hdr_btns.append(btn_revert)
    status_row.add_suffix(hdr_btns)
    # === GT_LIVE_INDICATORS_START ===
    import html as _gt_html

    def _gt_set_row_sub(_row, _txt: str) -> None:
        if hasattr(_row, "set_use_markup"):
            try:
                _row.set_use_markup(False)
            except Exception:
                pass
            _row.set_subtitle(_txt)
        else:
            _row.set_subtitle(_gt_html.escape(_txt, quote=False))

    def _gt_set_cls(_widget, _cls: str) -> None:
        for _c in ("success", "warning", "error", "accent", "dim-label"):
            _widget.remove_css_class(_c)
        if _cls:
            _widget.add_css_class(_cls)

    def _gt_set_badge(_lbl, _txt: str, _cls: str) -> None:
        _lbl.set_text(_txt)
        _gt_set_cls(_lbl, _cls)

    _gt_lang_codes = ("auto", "en", "id")
    _gt_sys_lang_lbl = _tr("Indonesian") if _i18n.detect_system_lang() == "id" else _tr("English")
    _gt_lang_labels = [
        _trf("Auto ({lang})", lang=_gt_sys_lang_lbl),
        "English",
        "Bahasa Indonesia",
    ]
    gt_lang_row = _safe_row(
        _gt_esc_amp(_tr("Language / Bahasa")),
        _gt_esc_amp(_tr("Follows system language by default; restarts window when changed.")),
    )
    gt_lang_icon = Gtk.Image.new_from_icon_name("preferences-desktop-locale-symbolic")
    gt_lang_icon.set_valign(Gtk.Align.CENTER)
    if hasattr(gt_lang_row, "add_prefix"):
        gt_lang_row.add_prefix(gt_lang_icon)
    gt_lang_dd = Gtk.DropDown.new_from_strings(_gt_lang_labels)
    gt_lang_dd.set_valign(Gtk.Align.CENTER)
    _gt_cur_cfg_lang = _i18n.get_configured_lang()
    gt_lang_dd.set_selected(_gt_lang_codes.index(_gt_cur_cfg_lang) if _gt_cur_cfg_lang in _gt_lang_codes else 0)
    _gt_lang_state = {"ready": False}

    def _gt_on_lang_changed(_dd, _pspec) -> None:
        if not _gt_lang_state["ready"]:
            return
        _sel = int(_dd.get_selected())
        if _sel < 0 or _sel >= len(_gt_lang_codes):
            return
        _code = _gt_lang_codes[_sel]
        if _code == _i18n.get_configured_lang():
            return
        _i18n.set_configured_lang(_code)
        import os as _gt_os
        import shutil as _gt_sh
        import subprocess as _gt_sp
        import sys as _gt_sys
        _bin = _gt_sh.which("game-booster") or _gt_os.path.abspath(_gt_sys.argv[0])
        _cmd = [_gt_sys.executable, _bin] if _bin.endswith(".py") else [_bin]
        try:
            _gt_sp.Popen(
                ["sh", "-c", 'sleep 0.35 && exec "$@"', "_", *_cmd],
                start_new_session=True,
                stdin=_gt_sp.DEVNULL,
                stdout=_gt_sp.DEVNULL,
                stderr=_gt_sp.DEVNULL,
            )
        except Exception:
            pass
        _root = _dd.get_root()
        _app = _root.get_application() if (_root is not None and hasattr(_root, "get_application")) else None
        if _app is not None:
            _app.quit()
        elif _root is not None and hasattr(_root, "close"):
            _root.close()

    gt_lang_dd.connect("notify::selected", _gt_on_lang_changed)
    gt_lang_row.add_suffix(gt_lang_dd)
    group.add(gt_lang_row)
    _gt_lang_state["ready"] = True

    gt_warn_row = _safe_row(_gt_esc_amp(_tr("Active Warnings")), "")
    gt_warn_icon = Gtk.Image.new_from_icon_name("dialog-warning-symbolic")
    gt_warn_icon.set_valign(Gtk.Align.CENTER)
    if hasattr(gt_warn_row, "add_prefix"):
        gt_warn_row.add_prefix(gt_warn_icon)
    gt_warn_row.set_visible(False)
    group.add(gt_warn_row)

    gt_power_row = _safe_row(_gt_esc_amp(_tr("System Power Source")), _gt_esc_amp(_tr("Reading AC / battery status...")))
    gt_power_icon = Gtk.Image.new_from_icon_name("ac-adapter-symbolic")
    gt_power_icon.set_valign(Gtk.Align.CENTER)
    if hasattr(gt_power_row, "add_prefix"):
        gt_power_row.add_prefix(gt_power_icon)
    gt_power_badge = Gtk.Label(label=_tr("Reading"))
    gt_power_badge.set_valign(Gtk.Align.CENTER)
    gt_power_badge.add_css_class("caption")
    gt_power_badge.add_css_class("dim-label")
    gt_power_row.add_suffix(gt_power_badge)
    group.add(gt_power_row)

    gt_gm_row = _safe_row(_gt_esc_amp(_tr("gamemoded Status")), _gt_esc_amp(_tr("Checking for governor & nice conflicts...")))
    gt_gm_icon = Gtk.Image.new_from_icon_name("applications-games-symbolic")
    gt_gm_icon.set_valign(Gtk.Align.CENTER)
    if hasattr(gt_gm_row, "add_prefix"):
        gt_gm_row.add_prefix(gt_gm_icon)
    gt_gm_badge = Gtk.Label(label=_tr("Reading"))
    gt_gm_badge.set_valign(Gtk.Align.CENTER)
    gt_gm_badge.add_css_class("caption")
    gt_gm_badge.add_css_class("dim-label")
    gt_gm_row.add_suffix(gt_gm_badge)
    group.add(gt_gm_row)

    def _gt_update_live_ui(_live: dict) -> None:
        if not isinstance(_live, dict):
            return
        _pwr = _live.get("power")
        if isinstance(_pwr, dict):
            _src = str(_pwr.get("source") or "unknown")
            _pct = _pwr.get("battery_pct")
            _bst = str(_pwr.get("battery_status") or "").strip()
            _has_bat = bool(_pwr.get("has_battery"))
            _pct_s = f"{_pct}%" if _pct is not None else ""
            _detail_s = " • ".join(_p for _p in (_pct_s, _bst) if _p)
            if _src == "ac":
                gt_power_icon.set_from_icon_name("ac-adapter-symbolic")
                _gt_set_cls(gt_power_icon, "success")
                _gt_set_badge(gt_power_badge, _trf("AC {pct}", pct=_pct_s) if _pct_s else _tr("AC Connected"), "success")
                _sub = _tr("AC power active — full PL1 & MHz limits available")
                if _has_bat and _detail_s:
                    _sub = _trf("Charger connected ({detail}) — PL1 & MHz full limits available", detail=_detail_s)
                _gt_set_row_sub(gt_power_row, _sub)
            elif _src == "battery":
                gt_power_icon.set_from_icon_name("battery-symbolic")
                _gt_set_cls(gt_power_icon, "warning")
                _gt_set_badge(gt_power_badge, _trf("Battery {pct}", pct=_pct_s) if _pct_s else _tr("Battery"), "warning")
                _sub = _tr("Battery mode: plug in charger to prevent PL1 & MHz throttling")
                if _detail_s:
                    _sub = _trf("Battery mode ({detail}) — plug in charger to prevent PL1 & MHz throttling", detail=_detail_s)
                _gt_set_row_sub(gt_power_row, _sub)
            elif _src == "desktop":
                gt_power_icon.set_from_icon_name("computer-symbolic")
                _gt_set_cls(gt_power_icon, "dim-label")
                _gt_set_badge(gt_power_badge, _tr("Desktop"), "dim-label")
                _gt_set_row_sub(gt_power_row, _tr("Direct mains power (no battery)"))
            else:
                gt_power_icon.set_from_icon_name("dialog-question-symbolic")
                _gt_set_cls(gt_power_icon, "dim-label")
                _gt_set_badge(gt_power_badge, _tr("Unknown"), "dim-label")
                _gt_set_row_sub(gt_power_row, _tr("Power supply status not readable from sysfs"))

        _gm = _live.get("gamemoded")
        if isinstance(_gm, dict):
            _st = str(_gm.get("state") or "off")
            _conflict = bool(_gm.get("conflict")) or _st == "active"
            if _conflict:
                gt_gm_icon.set_from_icon_name("dialog-error-symbolic")
                _gt_set_cls(gt_gm_icon, "error")
                _gt_set_badge(gt_gm_badge, _tr("Conflict"), "error")
                _gt_set_row_sub(gt_gm_row, _tr("gamemoded is active concurrently — avoid gamemoderun to prevent governor & nice conflicts"))
            elif _st == "standby":
                gt_gm_icon.set_from_icon_name("applications-games-symbolic")
                _gt_set_cls(gt_gm_icon, "dim-label")
                _gt_set_badge(gt_gm_badge, _tr("Standby"), "dim-label")
                _gt_set_row_sub(gt_gm_row, _tr("gamemoded daemon is running but inactive for this session"))
            else:
                gt_gm_icon.set_from_icon_name("emblem-ok-symbolic")
                _gt_set_cls(gt_gm_icon, "success")
                _gt_set_badge(gt_gm_badge, _tr("OK (Off)"), "success")
                _gt_set_row_sub(gt_gm_row, _tr("No conflict with gamemoded"))

        _warns_raw = _live.get("warnings")
        _warns = [str(_w).strip() for _w in _warns_raw if str(_w).strip()] if isinstance(_warns_raw, list) else []
        if _warns:
            gt_warn_row.set_visible(True)
            gt_warn_row.set_title(_trf("Active Warnings ({n})", n=len(_warns)))
            _gt_set_row_sub(gt_warn_row, "\n".join(_warns))
            _wcls = "error" if any(("conflict" in _w.lower() or "konflik" in _w.lower()) for _w in _warns) else "warning"
            _gt_set_cls(gt_warn_row, _wcls)
            _gt_set_cls(gt_warn_icon, _wcls)
        else:
            gt_warn_row.set_visible(False)
    # === GT_LIVE_INDICATORS_END ===
    group.add(status_row)

    # 2. Info Spesifikasi Hardware Terdeteksi Otomatis
    hw_spec_row = _safe_row(
        _gt_esc_amp(_tr("Detected Hardware Specs (Automatic)")),
        _gt_esc_amp(_tr("Detecting system CPU & GPU...")),
    )
    group.add(hw_spec_row)

    # 3. Profil Anti-Drop / Distribusi Daya TDP (label dinamis mengikuti hardware)
    prof_row = _safe_row(
        _gt_esc_amp(_tr("CPU vs GPU Power Profile (Anti-Drop)")),
        _gt_esc_amp(_tr("Automatically adapts to this laptop/PC CPU & GPU MHz range.")),
    )
    prof_dd = Gtk.DropDown.new_from_strings([_tr("Reading hardware specifications...")])
    prof_dd.set_valign(Gtk.Align.CENTER)
    prof_row.add_suffix(prof_dd)
    group.add(prof_row)

    def _on_prof(w, _pspec) -> None:
        if state["busy"]:
            return
        idx = w.get_selected()
        if 1 <= idx < len(profile_keys):
            _async_rpc({"cmd": "pro_set_profile", "profile": profile_keys[idx]}, _apply_status)

    prof_dd.connect("notify::selected", _on_prof)

    def _make_toggle(target, key: str, title: str, subtitle: str) -> Gtk.Switch:
        row = _safe_row(_gt_esc_amp(title), _gt_esc_amp(subtitle))
        sw = Gtk.Switch()
        sw.set_valign(Gtk.Align.CENTER)
        row.add_suffix(sw)
        row.set_activatable_widget(sw)
        if hasattr(target, "add_row"):
            target.add_row(row)
        else:
            target.add(row)
        switches[key] = sw

        def _on_toggled(w, _pspec) -> None:
            if state["busy"]:
                return
            val = w.get_active()
            if key == "keep_running_on_close":
                state["keep_on_close"] = val
            if key == "lower_gui_priority":
                _set_gui_nice(val)
            if key == "autostart_daemon":
                _async_rpc({"cmd": "pro_daemon_autostart", "enable": val}, lambda _r: _refresh())
                return
            _async_rpc({"cmd": "pro_set", "key": key, "value": val}, _apply_status)

        sw.connect("notify::active", _on_toggled)
        return sw

    # 4. Kontrol Sustained Boost & GPU
    _make_toggle(
        group,
        "oc_sustained_boost",
        _tr("Max Sustained Boost (EPB=0, GPU Max/Boost & RAPL Spec)"),
        _tr("Enable full performance bias & raise PL1 only up to official vendor cap (if BIOS allows)."),
    )
    _make_toggle(
        group,
        "gpu_force_render",
        _tr("Force Hardware GPU Rendering (crocus)"),
        _tr("Set MESA_LOADER_DRIVER_OVERRIDE=crocus & LIBGL_ALWAYS_SOFTWARE=0 for Flatpak PolyMC/Sober."),
    )
    _make_toggle(
        group,
        "wine_force_opengl",
        _tr("Force OpenGL for Wine/Proton (WINED3D)"),
        _tr("Set PROTON_USE_WINED3D=1 for Steam/Windows games if DXVK has issues."),
    )

    mhz_row = _safe_row(_gt_esc_amp(_tr("GPU Clock Lock Target")), _gt_esc_amp(_tr("Reading system GPU frequency range...")))
    mhz_dd = Gtk.DropDown.new_from_strings([_tr("Reading GPU specifications...")])
    mhz_dd.set_valign(Gtk.Align.CENTER)
    mhz_row.add_suffix(mhz_dd)
    group.add(mhz_row)

    def _on_mhz(w, _pspec) -> None:
        if state["busy"] or not state["gpu_supported"]:
            return
        idx = w.get_selected()
        steps = state["gpu_steps"]
        if 0 <= idx < len(steps):
            _async_rpc({"cmd": "pro_set", "key": "gpu_target_mhz", "value": steps[idx]}, _apply_status)

    mhz_dd.connect("notify::selected", _on_mhz)

    # 5. Kontrol CPU MHz (Hanya saat Mode Game secara default)
    _make_toggle(
        group,
        "cpu_freq_enabled",
        _tr("Manual CPU MHz Limits (Game Mode)"),
        _tr("Apply scaling_min_freq & scaling_max_freq limits only while gaming (reverts on exit)."),
    )
    _make_toggle(
        group,
        "apply_cpu_on_idle",
        _tr("Keep CPU MHz Locked When Idle (Not Recommended)"),
        _tr("Keep OFF so CPU clocks scale down automatically after gaming to stay cool."),
    )

    cpu_preset_row = _safe_row(_gt_esc_amp(_tr("CPU MHz Quick Preset")), _gt_esc_amp(_tr("Automatically adapts to the system processor MHz range.")))
    cpu_preset_dd = Gtk.DropDown.new_from_strings([_tr("Reading CPU specifications...")])
    cpu_preset_dd.set_valign(Gtk.Align.CENTER)
    cpu_preset_row.add_suffix(cpu_preset_dd)
    group.add(cpu_preset_row)

    cpu_custom_row = _safe_row(_gt_esc_amp(_tr("Custom CPU Limits (Min / Max MHz)")), _gt_esc_amp(_tr("Reading hardware frequency limits...")))
    cpu_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    cpu_box.set_valign(Gtk.Align.CENTER)

    adj_min = Gtk.Adjustment(value=800, lower=100, upper=8000, step_increment=100, page_increment=200, page_size=0)
    adj_max = Gtk.Adjustment(value=2400, lower=100, upper=8000, step_increment=100, page_increment=200, page_size=0)
    spin_min = Gtk.SpinButton(adjustment=adj_min, climb_rate=1.0, digits=0)
    spin_max = Gtk.SpinButton(adjustment=adj_max, climb_rate=1.0, digits=0)
    for sp in (spin_min, spin_max):
        sp.set_numeric(True)
        sp.set_width_chars(4)
        sp.set_valign(Gtk.Align.CENTER)

    lbl_sep = Gtk.Label(label="-")
    btn_cpu_apply = Gtk.Button(label=_tr("Save & Apply"))
    btn_cpu_apply.set_valign(Gtk.Align.CENTER)
    btn_cpu_apply.add_css_class("suggested-action")
    btn_cpu_reset = Gtk.Button(label="Reset")
    btn_cpu_reset.set_valign(Gtk.Align.CENTER)

    cpu_box.append(spin_min)
    cpu_box.append(lbl_sep)
    cpu_box.append(spin_max)
    cpu_box.append(btn_cpu_apply)
    cpu_box.append(btn_cpu_reset)
    cpu_custom_row.add_suffix(cpu_box)
    group.add(cpu_custom_row)

    def _find_preset_index(en: bool, mn: int, mx: int) -> int:
        presets = state["cpu_presets"]
        if not state["cpu_supported"] or len(presets) <= 1:
            return 0
        if not en or (mn == 0 and mx == 0):
            return 0
        for i, (_lbl, pm, px) in enumerate(presets):
            if pm is None or px is None or (pm == 0 and px == 0):
                continue
            if mn == pm and mx == px:
                return i
        return len(presets) - 1

    def _on_cpu_preset(w, _pspec) -> None:
        if state["busy"] or not state["cpu_supported"]:
            return
        idx = w.get_selected()
        presets = state["cpu_presets"]
        if not (0 <= idx < len(presets)):
            return
        _lbl, pm, px = presets[idx]
        if pm is None or px is None:
            return
        if pm == 0 and px == 0:
            _async_rpc({"cmd": "pro_set_cpu_freq", "min_mhz": 0, "max_mhz": 0}, _apply_status)
            return
        spin_min.set_value(float(pm))
        spin_max.set_value(float(px))
        _async_rpc({"cmd": "pro_set_cpu_freq", "min_mhz": pm, "max_mhz": px}, _apply_status)

    def _on_cpu_apply(_btn) -> None:
        if not state["cpu_supported"]:
            return
        v_min = spin_min.get_value_as_int()
        v_max = spin_max.get_value_as_int()
        hmin = state["cpu_hw_min"]
        hmax = state["cpu_hw_max"]
        v_min = max(hmin, min(v_min, hmax))
        v_max = max(hmin, min(v_max, hmax))
        if v_min > v_max:
            v_min = v_max
            spin_min.set_value(float(v_min))
        spin_max.set_value(float(v_max))
        _async_rpc({"cmd": "pro_set_cpu_freq", "min_mhz": v_min, "max_mhz": v_max}, _apply_status)

    def _on_cpu_reset(_btn) -> None:
        _async_rpc({"cmd": "pro_set_cpu_freq", "min_mhz": 0, "max_mhz": 0}, _apply_status)

    cpu_preset_dd.connect("notify::selected", _on_cpu_preset)
    btn_cpu_apply.connect("clicked", _on_cpu_apply)
    btn_cpu_reset.connect("clicked", _on_cpu_reset)

    # 6. Prioritas game utama
    _make_toggle(
        group,
        "force_perf_enabled",
        _tr("Force Performance CPU & Swappiness 10"),
        _tr("Lock performance governor, EPP, Turbo ON, and swappiness=10 during Game Mode."),
    )
    _make_toggle(
        group,
        "boost_game_threads",
        _tr("Full Game Thread Priority (nice -10 + I/O)"),
        _tr("Boost all java/sober/wine/Steam threads & highest ionice (safe below compositor)."),
    )
    _make_toggle(
        group,
        "pause_ananicy_on_game",
        _tr("Pause ananicy-cpp During Game Mode"),
        _tr("Prevent ananicy-cpp from resetting game priority; automatically resumes when done."),
    )
    _make_toggle(
        group,
        "demote_bg_apps",
        _tr("Throttle Background Apps"),
        _tr("Lower browsers, editors & indexers to nice +15 / idle I/O without touching audio/compositor."),
    )

    # 7. Pengaturan lanjutan
    exp = Adw.ExpanderRow(
        title=_gt_esc_amp(_tr("Advanced Features: Thermal, Services &amp; Background")),
        subtitle=_gt_esc_amp(_tr("Automatic thermal control, service pausing, close-to-background &amp; legacy daemon conflicts.")),
    )
    group.add(exp)

    _make_toggle(
        exp,
        "thermal_guard_enabled",
        _tr("Automatic Thermal Guard (82°C)"),
        _tr("Release RAPL & lower GPU at CPU ≥82°C; release CPU limits at ≥86°C; recover ≤73°C."),
    )
    _make_toggle(
        exp,
        "pause_localsearch",
        "Jeda Indexer File (localsearch-3)",
        _tr("Stop localsearch-3 while gaming to avoid storage stalls; resumes when done."),
    )
    _make_toggle(
        exp,
        "pause_heavy_user_services",
        _tr("Pause Bot & Remote Desktop While Gaming"),
        _tr("Temporarily pause wa-bot, Cloudflare tunnel & cachy-remote (auto-resumes afterwards)."),
    )
    _make_toggle(
        exp,
        "keep_running_on_close",
        _tr("Keep Running in Background When Closed"),
        _tr("Closing the window only exits the GUI; game-booster.service daemon keeps running."),
    )
    _make_toggle(
        exp,
        "lower_gui_priority",
        "Turunkan Prioritas GUI (nice +5)",
        _tr("Prevent GUI window from competing with game threads if left open on another workspace."),
    )
    _make_toggle(
        exp,
        "notify_on_game",
        "Notifikasi Desktop Mode Game",
        _tr("Send notify-send when Game Mode starts/stops, Thermal Guard triggers, or GUI closes."),
    )
    _make_toggle(
        exp,
        "autostart_daemon",
        _tr("Auto-Start Daemon on Login"),
        _tr("Enable/disable game-booster.service automatically via systemd --user."),
    )

    legacy_row = _safe_row(_gt_esc_amp(_tr("Clear Legacy niri-gamemode Conflict")), _gt_esc_amp(_tr("Checking legacy daemon...")))
    btn_legacy = Gtk.Button(label="Hentikan")
    btn_legacy.set_valign(Gtk.Align.CENTER)
    legacy_row.add_suffix(btn_legacy)
    exp.add_row(legacy_row)

    def _apply_status(res: dict) -> bool:
        # GT_LIVE_INDICATORS_CALL
        if isinstance(res, dict) and isinstance(res.get('live'), dict):
            _gt_update_live_ui(res['live'])
        if not res or not res.get("ok"):
            status_row.set_subtitle(_gt_esc_amp(_tr("Daemon is not responding to Pro API (try restarting game-booster.service).")))
            return False
        cfg = res.get("cfg") or {}
        live = res.get("live") or {}
        cpu = live.get("cpu") or {}
        gpu = live.get("gpu") or {}
        rapl = live.get("rapl") or {}

        cpu_sup = bool(cpu.get("supported", False))
        hw_min = int(cpu.get("hw_min") or 0)
        hw_max = int(cpu.get("hw_max") or 0)
        avail_mhz = list(cpu.get("avail_mhz") or [])
        cpu_model = str(cpu.get("model") or _tr("Unknown CPU"))

        gpu_sup = bool(gpu.get("supported", False))
        rpn = int(gpu.get("rpn") or 0)
        rp0 = int(gpu.get("rp0") or 0)
        gpu_model = str(gpu.get("model") or _tr("GPU Not Detected"))
        steps = list(gpu.get("steps_mhz") or [0])

        hw_sig_now = f"{cpu_model}|{hw_min}-{hw_max}|{avail_mhz}|{gpu_model}|{rpn}-{rp0}|{steps}"

        state["busy"] = True
        try:
            if hw_sig_now != state["hw_sig_ui"]:
                state["hw_sig_ui"] = hw_sig_now
                state["cpu_supported"] = cpu_sup
                state["cpu_hw_min"] = hw_min
                state["cpu_hw_max"] = hw_max
                state["cpu_avail"] = avail_mhz
                state["gpu_supported"] = gpu_sup
                state["gpu_steps"] = steps

                if cpu_sup and hw_min > 0 and hw_max >= hw_min:
                    adj_min.set_lower(float(hw_min))
                    adj_min.set_upper(float(hw_max))
                    adj_max.set_lower(float(hw_min))
                    adj_max.set_upper(float(hw_max))
                    presets = _build_dynamic_cpu_presets(hw_min, hw_max, avail_mhz)
                    state["cpu_presets"] = presets
                    cpu_preset_dd.set_model(Gtk.StringList.new([p[0] for p in presets]))
                else:
                    state["cpu_presets"] = [(_tr("Not Supported on This Hardware"), None, None)]
                    cpu_preset_dd.set_model(Gtk.StringList.new([_tr("Not Supported on This Hardware")]))

                for w_cpu in (cpu_preset_dd, spin_min, spin_max, btn_cpu_apply, btn_cpu_reset):
                    w_cpu.set_sensitive(cpu_sup)
                if "cpu_freq_enabled" in switches:
                    switches["cpu_freq_enabled"].set_sensitive(cpu_sup)

                if gpu_sup and len(steps) > 1:
                    glabels = []
                    mid_idx = max(1, (len(steps) - 1) // 2)
                    for i_m, m in enumerate(steps):
                        if m == 0:
                            glabels.append(_trf("Dynamic ({rpn}-{rp0} MHz)", rpn=rpn, rp0=rp0))
                        elif m == rp0:
                            glabels.append(f"{m} MHz (Maks RP0)")
                        elif i_m == 1:
                            glabels.append(_trf("{m} MHz (Saver)", m=m))
                        elif i_m == mid_idx:
                            glabels.append(f"{m} MHz (Seimbang)")
                        else:
                            glabels.append(f"{m} MHz")
                    mhz_dd.set_model(Gtk.StringList.new(glabels))
                    mhz_dd.set_sensitive(True)
                    mhz_row.set_subtitle(_gt_esc_amp(_trf("Hardware range for {gpu_model}: {rpn}–{rp0} MHz (reverts automatically on exit).", gpu_model=gpu_model, rpn=rpn, rp0=rp0)))
                else:
                    mhz_dd.set_model(Gtk.StringList.new([_tr("Not Supported on This Hardware")]))
                    mhz_dd.set_sensitive(False)
                    mhz_row.set_subtitle(_gt_esc_amp(_trf("{gpu_model} does not expose MHz clock controls in the kernel.", gpu_model=gpu_model)))

                # Label profil daya otomatis mengikuti CPU & GPU user
                span = max(0, hw_max - hw_min)
                b_lo = _snap_mhz(hw_min + round(span * 0.25), hw_min, hw_max, avail_mhz) if cpu_sup else 0
                b_hi = _snap_mhz(hw_min + round(span * 0.65), hw_min, hw_max, avail_mhz) if cpu_sup else 0
                cf_lo = _snap_mhz(hw_min + round(span * 0.55), hw_min, hw_max, avail_mhz) if cpu_sup else 0
                gf_hi = _snap_mhz(hw_min + round(span * 0.40), hw_min, hw_max, avail_mhz) if cpu_sup else 0
                g_bal = min([s for s in steps if s > 0], key=lambda s: abs(s - (rpn + round((rp0 - rpn) * 0.65)))) if (gpu_sup and len(steps) > 1) else 0
                g_low = min([s for s in steps if s > 0], key=lambda s: abs(s - (rpn + round((rp0 - rpn) * 0.45)))) if (gpu_sup and len(steps) > 1) else 0
                prof_labels = [
                    _tr("Custom (Manual)"),
                    _tr("Idle / Safe Default"),
                    f"Seimbang TDP (CPU {b_lo}-{b_hi} • GPU {g_bal or 'Auto'})",
                    f"Fokus CPU ({cf_lo}-{hw_max} • GPU {g_low or 'Auto'})",
                    f"Fokus GPU (CPU {hw_min}-{gf_hi} • GPU {rp0 or 'Auto'})",
                    f"Max Pabrik + Boost (CPU {hw_max} • GPU {rp0 or 'Auto'})",
                ]
                prof_dd.set_model(Gtk.StringList.new(prof_labels))

            c_en = bool(cfg.get("cpu_freq_enabled", False))
            c_mn = int(cfg.get("cpu_min_mhz", 0) or 0)
            c_mx = int(cfg.get("cpu_max_mhz", 0) or 0)
            cur_cpu_cfg = (c_en, c_mn, c_mx)

            for k, sw in switches.items():
                if k == "autostart_daemon":
                    sw.set_active(bool(live.get("daemon_autostart", True)))
                elif k in cfg:
                    sw.set_active(bool(cfg[k]))
            state["keep_on_close"] = bool(cfg.get("keep_running_on_close", True))
            _set_gui_nice(bool(cfg.get("lower_gui_priority", True)))

            tmhz = int(cfg.get("gpu_target_mhz", 0) or 0) if cfg.get("gpu_freq_boost", False) else 0
            mhz_dd.set_selected(state["gpu_steps"].index(tmhz) if tmhz in state["gpu_steps"] else 0)

            pk = str(cfg.get("power_balance_profile", "custom"))
            prof_dd.set_selected(profile_keys.index(pk) if pk in profile_keys else 0)

            cpu_preset_dd.set_selected(_find_preset_index(c_en, c_mn, c_mx))
            if cpu_sup and (not state["cpu_spins_init"] or cur_cpu_cfg != state["last_cpu_cfg"]) and (
                not spin_min.has_focus() and not spin_max.has_focus()
            ):
                spin_min.set_value(float(c_mn if c_mn > 0 else hw_min))
                spin_max.set_value(float(c_mx if c_mx > 0 else hw_max))
                state["cpu_spins_init"] = True
                state["last_cpu_cfg"] = cur_cpu_cfg
        finally:
            state["busy"] = False

        cpu_spec_txt = f"{cpu_model} ({hw_min}-{hw_max} MHz)" if cpu_sup else f"{cpu_model} (cpufreq n/a)"
        gpu_spec_txt = f"{gpu_model} ({rpn}-{rp0} MHz)" if gpu_sup else f"{gpu_model} (clock lock n/a)"
        hw_spec_row.set_subtitle(_gt_esc_amp(f"CPU: {cpu_spec_txt}  •  GPU: {gpu_spec_txt}"))

        ctxt = f"{cpu.get('min') or '-'}/{cpu.get('cur') or '-'}/{cpu.get('max') or '-'} MHz"
        gtxt = (
            f"min/cur/act/RP0: {gpu.get('min') or '-'}/{gpu.get('cur') or '-'}/{gpu.get('act') or '-'}/{rp0} MHz"
            if gpu_sup else "GPU clock n/a"
        )
        temp = live.get("cpu_temp")
        ttxt = f"{temp:.0f}°C" if isinstance(temp, (int, float)) else "-"
        pl1 = rapl.get("pl1_uw")
        if pl1:
            rapl_txt = f"PL1 {pl1 / 1_000_000:.1f}W ({'headroom' if rapl.get('headroom') else 'locked'})"
        else:
            rapl_txt = "RAPL n/a"
        mode_lbl = "GAME" if live.get("in_game") else "IDLE"
        epb_txt = f"EPB:{cpu.get('epb')}" if cpu.get("epb") is not None else "EPB:-"
        warn = _tr(" • SUDOERS REQUIRED") if not live.get("sudo_pro_ok", True) else ""
        ts = live.get("thermal_state", "normal")
        ts_txt = f" • TG:{ts}" if ts != "normal" else ""
        status_row.set_subtitle(
            _gt_esc_amp(_trf("[{mode_lbl}] CPU {ctxt} ({epb_txt}) • GPU {gtxt} • {rapl_txt} • Temp {ttxt} • Swap {swap}{ts_txt}{warn}", mode_lbl=mode_lbl, ctxt=ctxt, epb_txt=epb_txt, gtxt=gtxt, rapl_txt=rapl_txt, ttxt=ttxt, swap=live.get("swappiness", "-"), ts_txt=ts_txt, warn=warn))
        )
        if cpu_sup:
            apply_note = _tr(" (active while gaming)") if not cfg.get("apply_cpu_on_idle") else _tr(" (also active idle)")
            target_txt = f"{c_mn if c_mn > 0 else hw_min}-{c_mx if c_mx > 0 else hw_max} MHz{apply_note}" if c_en else _tr("default dynamic")
            cpu_custom_row.set_subtitle(
                _gt_esc_amp(_trf("Hardware range: {hw_min}-{hw_max} MHz ({driver}) • Target: {target_txt}", hw_min=hw_min, hw_max=hw_max, driver=cpu.get("driver", "-"), target_txt=target_txt))
            )
        else:
            cpu_custom_row.set_subtitle(_gt_esc_amp(_tr("cpufreq driver is not available on this kernel/device.")))

        lpids = live.get("legacy_pids") or []
        if lpids:
            legacy_row.set_subtitle(_gt_esc_amp(_trf("DETECTED ACTIVE (PID {pids}) — click Stop to avoid conflicts.", pids=", ".join(map(str, lpids)))))
            btn_legacy.set_sensitive(True)
        else:
            legacy_row.set_subtitle(_gt_esc_amp(_tr("OK — no legacy niri-gamemode daemon is running.")))
            btn_legacy.set_sensitive(False)
        return False

    def _refresh() -> None:
        _async_rpc({"cmd": "pro_status"}, _apply_status)

    btn_boost.connect("clicked", lambda _b: _async_rpc({"cmd": "pro_apply_now"}, _apply_status))
    btn_revert.connect("clicked", lambda _b: _async_rpc({"cmd": "pro_revert_now"}, _apply_status))
    btn_legacy.connect("clicked", lambda _b: _async_rpc({"cmd": "pro_kill_legacy"}, lambda _r: _refresh()))

    def _on_close_req(_win) -> bool:
        if state["keep_on_close"]:
            try:
                _sp.Popen(
                    ["systemctl", "--user", "start", "game-booster.service"],
                    stdout=_sp.DEVNULL,
                    stderr=_sp.DEVNULL,
                )
                if switches.get("notify_on_game") and switches["notify_on_game"].get_active():
                    nb = _sh.which("notify-send")
                    if nb:
                        _sp.Popen(
                            [nb, "-a", "GameTools", "-t", "3000", _tr("GameTools Running in Background"),
                             _tr("GUI closed to save RAM/CPU; game detection & optimization remain active.")],
                            stdout=_sp.DEVNULL,
                            stderr=_sp.DEVNULL,
                        )
            except OSError:
                pass
        return False

    def _try_hook_win() -> bool:
        if state["close_hooked"]:
            return False
        root = status_row.get_root()
        if isinstance(root, Gtk.Window):
            if not getattr(root, "_gb_pro_close_hooked", False):
                root.connect("close-request", _on_close_req)
                root._gb_pro_close_hooked = True
            state["close_hooked"] = True
            return False
        return True

    def _poll() -> bool:
        if not state["close_hooked"]:
            _try_hook_win()
        if status_row.get_mapped():
            _refresh()
        return True

    # === GB_ABOUT_START ===
    _gb_license_text = (
        "MIT License\n\nCopyright (c) 2026 Yuda Dev Software (Author: Yuda)\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the \"Software\"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE."
    )

    def _show_about_dialog(_btn) -> None:
        root = status_row.get_root()
        if hasattr(Adw, "AboutDialog"):
            dlg = Adw.AboutDialog()
            dlg.set_application_name("GameTools")
            dlg.set_developer_name("Yuda Dev Software")
            dlg.set_version("1.4.0")
            dlg.set_developers(["Yuda (Yuda Dev Software)"])
            dlg.set_copyright("© 2026 Yuda Dev Software")
            dlg.set_license_type(Gtk.License.MIT_X11)
            dlg.set_license(_gb_license_text)
            dlg.set_comments(
                _tr("Realtime CPU, GPU, RAM & game priority optimizer without gimmicks for CachyOS Linux & Windows 10.")
            )
            dlg.present(root if isinstance(root, Gtk.Window) else None)
            return

        win = Gtk.Window(
            title=_tr("About & License — Yuda Dev Software"),
            default_width=540,
            default_height=440,
        )
        if isinstance(root, Gtk.Window):
            win.set_transient_for(root)
            win.set_modal(True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(14)
        box.set_margin_bottom(14)
        box.set_margin_start(14)
        box.set_margin_end(14)
        hdr = Gtk.Label(
            label=_tr("GameTools v1.4.0 — Yuda Dev Software\nAuthor: Yuda • © 2026 Yuda Dev Software • License: MIT")
        )
        hdr.set_xalign(0.0)
        hdr.set_wrap(True)
        box.append(hdr)
        tv = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
        tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        tv.get_buffer().set_text(_gb_license_text)
        sc = Gtk.ScrolledWindow(vexpand=True)
        sc.set_child(tv)
        box.append(sc)
        win.set_child(box)
        win.present()

    about_row = _safe_row(
        _gt_esc_amp(_tr("About Yuda Dev Software & License")),
        _gt_esc_amp(_tr("GameTools v1.4.0 • Author: Yuda • © 2026 Yuda Dev Software (MIT License)")),
    )
    btn_about = Gtk.Button(label=_tr("View License"))
    btn_about.set_valign(Gtk.Align.CENTER)
    btn_about.connect("clicked", _show_about_dialog)
    about_row.add_suffix(btn_about)
    group.add(about_row)
    # === GB_ABOUT_END ===

    _refresh()
    GLib.idle_add(_try_hook_win)
    GLib.timeout_add_seconds(3, _poll)
# === GB_PRO_UI_END ===


class HardwareGauge(Gtk.DrawingArea):
    def __init__(self, title: str, accent_hex: str) -> None:
        super().__init__()
        self.title = title
        self.base_color = hex_to_rgb(accent_hex)
        self.value = 0.0
        self.sub1 = "—"
        self.sub2 = "—"
        self.history: deque[float] = deque([0.0] * 32, maxlen=32)
        self.set_content_width(190)
        self.set_content_height(198)
        self.set_hexpand(True)
        self.set_draw_func(self._on_draw)

    def update_data(self, pct: float, sub1: str, sub2: str) -> None:
        self.value = max(0.0, min(100.0, float(pct)))
        self.sub1 = sub1
        self.sub2 = sub2
        self.history.append(self.value)
        self.queue_draw()

    def _active_color(self) -> tuple[float, float, float]:
        if self.value >= 88.0:
            return hex_to_rgb("#ef4444")
        if self.value >= 72.0:
            return hex_to_rgb("#f59e0b")
        return self.base_color

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        r = 16.0
        cr.new_sub_path()
        cr.arc(w - r, r, r, -math.pi / 2, 0)
        cr.arc(w - r, h - r, r, 0, math.pi / 2)
        cr.arc(r, h - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.set_source_rgb(*hex_to_rgb("#141b2d"))
        cr.fill_preserve()
        cr.set_source_rgba(0.58, 0.64, 0.72, 0.16)
        cr.set_line_width(1.0)
        cr.stroke()

        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(11.5)
        cr.set_source_rgba(0.58, 0.64, 0.72, 0.95)
        ext = cr.text_extents(self.title)
        cr.move_to((w - ext.width) / 2, 24)
        cr.show_text(self.title)

        cx = w / 2.0
        cy = 88.0
        rad = min(w, h) * 0.255
        start = math.radians(135)
        full_span = math.radians(270)
        col = self._active_color()

        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_width(10.0)
        cr.set_source_rgba(0.20, 0.25, 0.34, 0.9)
        cr.arc(cx, cy, rad, start, start + full_span)
        cr.stroke()

        if self.value > 0.3:
            end = start + full_span * (self.value / 100.0)
            cr.set_source_rgba(col[0], col[1], col[2], 0.22)
            cr.set_line_width(16.0)
            cr.arc(cx, cy, rad, start, end)
            cr.stroke()
            cr.set_source_rgb(*col)
            cr.set_line_width(10.0)
            cr.arc(cx, cy, rad, start, end)
            cr.stroke()

        val_txt = f"{self.value:.0f}%"
        cr.set_font_size(24.0)
        cr.set_source_rgb(0.92, 0.95, 0.98)
        ve = cr.text_extents(val_txt)
        cr.move_to(cx - ve.width / 2 - ve.x_bearing, cy + ve.height / 2 - 2)
        cr.show_text(val_txt)

        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(11.0)
        cr.set_source_rgb(0.80, 0.85, 0.92)
        e1 = cr.text_extents(self.sub1)
        cr.move_to((w - e1.width) / 2, 138)
        cr.show_text(self.sub1)

        cr.set_font_size(10.2)
        cr.set_source_rgba(0.58, 0.64, 0.72, 0.92)
        e2 = cr.text_extents(self.sub2)
        cr.move_to((w - e2.width) / 2, 153)
        cr.show_text(self.sub2)

        sx = 16.0
        sy = h - 12.0
        sw = w - 32.0
        sh = 24.0
        pts = list(self.history)
        step = sw / max(1, len(pts) - 1)

        cr.move_to(sx, sy)
        for i, v in enumerate(pts):
            cr.line_to(sx + i * step, sy - (v / 100.0) * sh)
        cr.line_to(sx + sw, sy)
        cr.close_path()
        cr.set_source_rgba(col[0], col[1], col[2], 0.16)
        cr.fill()

        cr.set_line_width(1.6)
        cr.set_source_rgba(col[0], col[1], col[2], 0.85)
        for i, v in enumerate(pts):
            px = sx + i * step
            py = sy - (v / 100.0) * sh
            cr.move_to(px, py) if i == 0 else cr.line_to(px, py)
        cr.stroke()


class AddGameDialog(Gtk.Window):
    def __init__(self, parent: Gtk.Window, on_submit: Any) -> None:
        super().__init__(transient_for=parent, modal=True, title=_tr("Add Game / .exe"))
        self.set_default_size(480, 440)
        self.on_submit = on_submit

        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        box.set_margin_start(16)
        box.set_margin_end(16)

        grp = Adw.PreferencesGroup(title="Detail Game", description=_gt_esc_amp(_tr("Select an .exe / binary / launcher command.")))
        self.name_row = Adw.EntryRow(title=_gt_esc_amp(_tr("Game Name")))
        self.path_row = Adw.EntryRow(title="Path Executable (.exe / .sh / binary)")
        self.cmd_row = Adw.EntryRow(title="Launch Command (opsional, timpa path)")
        self.pat_row = Adw.EntryRow(title=_gt_esc_amp(_tr("Process Detection Keywords (comma-separated)")))

        self.cat_drop = Gtk.DropDown.new_from_strings(["exe", "minecraft", "roblox", "steam", "native", "custom"])
        cat_row = Adw.ActionRow(title="Kategori")
        cat_row.add_suffix(self.cat_drop)

        self.auto_row = Adw.SwitchRow(title=_gt_esc_amp(_tr("Enable Automatic Game Mode")))
        self.auto_row.set_active(True)
        self.gm_row = Adw.SwitchRow(title=_gt_esc_amp(_tr("Use gamemoderun when launching")))
        self.gm_row.set_active(True)

        browse_btn = Gtk.Button(label=_tr("Select File..."))
        browse_btn.connect("clicked", self._on_browse)
        self.path_row.add_suffix(browse_btn)

        for w in (self.name_row, self.path_row, self.cmd_row, self.pat_row, cat_row, self.auto_row, self.gm_row):
            grp.add(w)
        box.append(grp)

        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, halign=Gtk.Align.END)
        cancel_btn = Gtk.Button(label=_tr("Cancel"))
        cancel_btn.connect("clicked", lambda *_: self.close())
        save_btn = Gtk.Button(label=_tr("Save Game"))
        save_btn.add_css_class("suggested-action")
        save_btn.connect("clicked", self._on_save)
        btns.append(cancel_btn)
        btns.append(save_btn)
        box.append(btns)

        scroll.set_child(box)
        self.set_child(scroll)

    def _on_browse(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileDialog(title=_tr("Select Game / .exe File"))
        flt = Gtk.FileFilter()
        flt.set_name("Executable / Game (.exe, .sh, AppImage)")
        flt.add_pattern("*.exe")
        flt.add_pattern("*.sh")
        flt.add_pattern("*.AppImage")
        flt.add_pattern("*")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(flt)
        dialog.set_filters(filters)
        dialog.open(self, None, self._on_file_picked)

    def _on_file_picked(self, dialog: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            f = dialog.open_finish(res)
            if f:
                path_str = f.get_path() or ""
                self.path_row.set_text(path_str)
                if not self.name_row.get_text().strip():
                    self.name_row.set_text(Path(path_str).stem.replace("_", " ").title())
                if path_str.lower().endswith(".exe"):
                    self.cat_drop.set_selected(0)
                    if not self.pat_row.get_text().strip():
                        self.pat_row.set_text(Path(path_str).name.lower())
        except GLib.Error:
            pass

    def _on_save(self, _btn: Gtk.Button) -> None:
        name = self.name_row.get_text().strip()
        if not name:
            return
        cats = ["exe", "minecraft", "roblox", "steam", "native", "custom"]
        cat = cats[self.cat_drop.get_selected()]
        exec_path = self.path_row.get_text().strip()
        pats = [p.strip() for p in self.pat_row.get_text().split(",") if p.strip()]
        self.on_submit({
            "name": name,
            "category": cat,
            "exec_path": exec_path,
            "exe_name": Path(exec_path).name.lower() if exec_path.lower().endswith(".exe") else "",
            "launch_cmd": self.cmd_row.get_text().strip(),
            "match_patterns": pats,
            "auto_trigger": self.auto_row.get_active(),
            "use_gamemode": self.gm_row.get_active(),
        })
        self.close()


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title="GameTools")
        self.set_default_size(960, 690)

        self._updating_ui = False
        self._stop_poll = False
        self._games_cache: list[dict[str, Any]] = []
        self._games_version_seen = -1
        self._running_sig: tuple[str, ...] = ()
        self._filter_cat = "all"
        self._search_text = ""
        self._sort_key = "recent"
        self._config_cache: dict[str, Any] = {}
        self._running_ids: set[str] = set()

        self._build_layout()
        self._ensure_daemon_running()

        threading.Thread(target=self._poll_loop, daemon=True).start()
        self.connect("close-request", self._on_close)

    def _on_close(self, _win: Gtk.Window) -> bool:
        self._stop_poll = True
        return False

    def _ensure_daemon_running(self) -> None:
        if ipc_call({"cmd": "ping"}, timeout=0.6).get("ok"):
            return
        if DAEMON_SCRIPT.exists():
            subprocess.Popen(
                ["/usr/bin/python3", str(DAEMON_SCRIPT)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )

    def _async_cmd(self, payload: dict[str, Any], refresh_games: bool = False) -> None:
        def work() -> None:
            res = ipc_call(payload, timeout=5.0)
            if refresh_games and res.get("ok"):
                self._games_version_seen = -1
            if "msg" in res and res["msg"]:
                GLib.idle_add(self._set_toast, str(res["msg"]))
            elif "added" in res:
                GLib.idle_add(self._set_toast, _trf("Scan complete: +{added} new game(s) (total {total})", added=res["added"], total=res["total"]))

        threading.Thread(target=work, daemon=True).start()

    def _set_toast(self, text: str) -> None:
        self.toast_overlay.add_toast(Adw.Toast(title=text, timeout=3))

    def _build_layout(self) -> None:
        self.toast_overlay = Adw.ToastOverlay()
        toolbar_view = Adw.ToolbarView()

        header = Adw.HeaderBar()
        self.status_pill = Gtk.Label(label="CONNECTING...")
        self.status_pill.add_css_class("gm-pill-idle")
        header.pack_start(self.status_pill)

        self.view_stack = Adw.ViewStack()
        switcher = Adw.ViewSwitcher(stack=self.view_stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        rollback_btn = Gtk.Button(label="Rollback")
        rollback_btn.set_tooltip_text(_tr("Restore all settings to normal"))
        rollback_btn.connect("clicked", lambda *_: self._async_cmd({"cmd": "rollback"}))
        header.pack_end(rollback_btn)

        toolbar_view.add_top_bar(header)
        self.view_stack.add_titled_with_icon(self._build_tab_switch(), "switch", "Game Switch", "applications-games-symbolic")
        self.view_stack.add_titled_with_icon(self._build_tab_library(), "library", "Sortir Game", "view-list-symbolic")
        self.view_stack.add_titled_with_icon(self._build_tab_booster(), "booster", "GameTools", "preferences-system-symbolic")
        self.view_stack.add_titled_with_icon(self._build_tab_system(), "system", _tr("System & Niri"), "utilities-terminal-symbolic")

        toolbar_view.set_content(self.view_stack)
        self.toast_overlay.set_child(toolbar_view)
        self.set_content(self.toast_overlay)

    def _build_tab_switch(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        clamp = Adw.Clamp(maximum_size=980)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        root.set_margin_top(18)
        root.set_margin_bottom(22)
        root.set_margin_start(16)
        root.set_margin_end(16)

        self.hero_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self.hero_card.add_css_class("gm-card")

        hero_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        self.hero_title = Gtk.Label(label="GameTools — Balanced", xalign=0)
        self.hero_title.add_css_class("gm-title-lg")
        self.hero_sub = Gtk.Label(label=_tr("Waiting for a registered game or Wine/Proton .exe file..."), xalign=0, wrap=True)
        self.hero_sub.add_css_class("gm-dim")
        hero_text.append(self.hero_title)
        hero_text.append(self.hero_sub)

        self.quick_toggle_btn = Gtk.Button(label=_tr("Enable Game Mode"))
        self.quick_toggle_btn.add_css_class("suggested-action")
        self.quick_toggle_btn.set_valign(Gtk.Align.CENTER)
        self.quick_toggle_btn.connect("clicked", lambda *_: self._async_cmd({"cmd": "toggle_game"}))

        self.hero_card.append(hero_text)
        self.hero_card.append(self.quick_toggle_btn)
        root.append(self.hero_card)

        gauges_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True)
        self.cpu_gauge = HardwareGauge(_get_cpu_model_name(), "#22d3ee")
        self.ram_gauge = HardwareGauge("RAM • ZRAM", "#a855f7")
        self.gpu_gauge = HardwareGauge("GPU • INTEL i915", "#22c55e")
        gauges_box.append(self.cpu_gauge)
        gauges_box.append(self.ram_gauge)
        gauges_box.append(self.gpu_gauge)
        root.append(gauges_box)

        sec_lbl = Gtk.Label(label="SESSION MODE SWITCHER", xalign=0)
        sec_lbl.add_css_class("gm-section-title")
        root.append(sec_lbl)

        modes_grid = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, homogeneous=True)
        self.mode_buttons: dict[str, Gtk.Button] = {}
        for key, label in (
            ("game", "Game Mode\nFokus CPU/GPU & RAM"),
            ("idle", _tr("Balanced\nDaily Normal")),
            ("coding", "Coding & Server\nEditor + Service"),
            ("media", _tr("Media / Cool\nPower-Saver")),
        ):
            btn = Gtk.Button(label=label)
            btn.add_css_class("gm-mode-btn")
            btn.connect("clicked", lambda _b, m=key: self._async_cmd({"cmd": "set_mode", "mode": m, "manual": True}))
            self.mode_buttons[key] = btn
            modes_grid.append(btn)
        root.append(modes_grid)

        stats_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True)
        stats_card.add_css_class("gm-card")

        def make_stat(title: str) -> Gtk.Label:
            b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t = Gtk.Label(label=title, xalign=0)
            t.add_css_class("gm-dim")
            v = Gtk.Label(label="—", xalign=0)
            v.add_css_class("gm-title-lg")
            b.append(t)
            b.append(v)
            stats_card.append(b)
            return v

        self.stat_bg_tuned = make_stat("Bg App Ditahan")
        self.stat_cache = make_stat(_tr("HDD Cache Freed"))
        self.stat_gpu_clk = make_stat("GPU Boost")
        self.stat_helper = make_stat("Deep Boost")
        root.append(stats_card)

        run_hdr = Gtk.Label(label=_tr("DETECTED GAME PROCESSES RIGHT NOW"), xalign=0)
        run_hdr.add_css_class("gm-section-title")
        root.append(run_hdr)

        self.running_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.running_box.add_css_class("gm-card")
        root.append(self.running_box)

        clamp.set_child(root)
        scroll.set_child(clamp)
        return scroll

    def _build_tab_library(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        clamp = Adw.Clamp(maximum_size=980)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(16)
        root.set_margin_bottom(22)
        root.set_margin_start(16)
        root.set_margin_end(16)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.search_entry = Gtk.SearchEntry(placeholder_text=_tr("Search game name or .exe file..."), hexpand=True)
        self.search_entry.connect("search-changed", self._on_search_changed)

        self.sort_drop = Gtk.DropDown.new_from_strings([
            "Terakhir Dimainkan", _tr("Name (A–Z)"), "Paling Sering", "Kategori / .exe Dulu",
        ])
        self.sort_drop.connect("notify::selected", self._on_sort_changed)

        scan_btn = Gtk.Button(label=_tr("Rescan"))
        scan_btn.set_tooltip_text(_tr("Scan Steam, PolyMC/Prism, Roblox Sober, and .exe folders"))
        scan_btn.connect("clicked", lambda *_: self._async_cmd({"cmd": "scan_games"}, refresh_games=True))

        add_btn = Gtk.Button(label=_tr("+ Add Game"))
        add_btn.add_css_class("suggested-action")
        add_btn.connect("clicked", self._open_add_dialog)

        top.append(self.search_entry)
        top.append(self.sort_drop)
        top.append(scan_btn)
        top.append(add_btn)
        root.append(top)

        chips_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.chip_btns: dict[str, Gtk.Button] = {}
        for key, lbl in (
            ("all", _tr("All")), ("exe", ".exe (Wine/Proton)"),
            ("minecraft", "Minecraft"), ("roblox", "Roblox"),
            ("steam", "Steam"), ("native", "Native Linux"), ("custom", "Custom"),
        ):
            b = Gtk.Button(label=lbl)
            b.add_css_class("gm-chip")
            if key == "all":
                b.add_css_class("gm-chip-active")
            b.connect("clicked", lambda _btn, k=key: self._set_filter(k))
            self.chip_btns[key] = b
            chips_bar.append(b)
        root.append(chips_bar)

        self.lib_count_lbl = Gtk.Label(label="0 game terdaftar", xalign=0)
        self.lib_count_lbl.add_css_class("gm-dim")
        root.append(self.lib_count_lbl)

        self.lib_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root.append(self.lib_list)

        clamp.set_child(root)
        scroll.set_child(clamp)
        return scroll

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self._search_text = entry.get_text().strip().lower()
        self._render_library()

    def _on_sort_changed(self, drop: Gtk.DropDown, _pspec: Any) -> None:
        self._sort_key = ["recent", "name", "plays", "cat"][drop.get_selected()]
        self._render_library()

    def _set_filter(self, key: str) -> None:
        self._filter_cat = key
        for k, b in self.chip_btns.items():
            b.add_css_class("gm-chip-active") if k == key else b.remove_css_class("gm-chip-active")
        self._render_library()

    def _open_add_dialog(self, _btn: Gtk.Button) -> None:
        AddGameDialog(self, lambda p: self._async_cmd({"cmd": "add_game", "game": p}, refresh_games=True)).present()

    def _render_library(self) -> None:
        while (child := self.lib_list.get_first_child()) is not None:
            self.lib_list.remove(child)

        items = list(self._games_cache)
        if self._filter_cat != "all":
            items = [g for g in items if g.get("category") == self._filter_cat]
        if self._search_text:
            items = [
                g for g in items
                if self._search_text in g.get("name", "").lower()
                or self._search_text in g.get("exe_name", "").lower()
            ]

        if self._sort_key == "name":
            items.sort(key=lambda g: g.get("name", "").lower())
        elif self._sort_key == "plays":
            items.sort(key=lambda g: int(g.get("play_count", 0)), reverse=True)
        elif self._sort_key == "cat":
            items.sort(key=lambda g: (0 if g.get("category") == "exe" else 1, g.get("category", ""), g.get("name", "").lower()))
        else:
            items.sort(key=lambda g: (g["id"] not in self._running_ids, -int(g.get("last_played", 0)), g.get("name", "").lower()))

        self.lib_count_lbl.set_text(_trf("Showing {shown} of {total} games (including auto-detected .exe)", shown=len(items), total=len(self._games_cache)))

        if not items:
            empty = Gtk.Label(label=_tr("No matching games yet. Click 'Rescan' or '+ Add Game'."), xalign=0)
            empty.add_css_class("gm-dim")
            self.lib_list.append(empty)
            return

        for g in items:
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            card.add_css_class("gm-card")

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
            title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            lbl = Gtk.Label(label=g["name"], xalign=0)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.add_css_class("heading")
            title_row.append(lbl)

            cat_badge = Gtk.Label(label=g.get("category", "custom").upper())
            cat_badge.add_css_class("gm-badge")
            if g.get("category") == "exe":
                cat_badge.add_css_class("gm-badge-exe")
            title_row.append(cat_badge)

            if g["id"] in self._running_ids:
                rb = Gtk.Label(label="RUNNING")
                rb.add_css_class("gm-badge")
                rb.add_css_class("gm-badge-run")
                title_row.append(rb)

            sub_parts = []
            if g.get("exe_name"):
                sub_parts.append(g["exe_name"])
            if g.get("source") == "auto_exe":
                sub_parts.append("Auto-detect")
            sub_parts.append(f"{g.get('play_count', 0)}× main")
            sub = Gtk.Label(label=" • ".join(sub_parts), xalign=0)
            sub.add_css_class("gm-dim")
            info.append(title_row)
            info.append(sub)

            auto_sw = Gtk.Switch()
            auto_sw.set_active(bool(g.get("auto_trigger", True)))
            auto_sw.set_valign(Gtk.Align.CENTER)
            auto_sw.set_tooltip_text(_tr("Automatically enter Game Mode when this game opens"))
            auto_sw.connect("notify::active", lambda sw, _p, gid=g["id"]: self._async_cmd(
                {"cmd": "update_game", "id": gid, "patch": {"auto_trigger": sw.get_active()}},
                refresh_games=True,
            ))

            play_btn = Gtk.Button(label="Play")
            play_btn.add_css_class("suggested-action")
            play_btn.set_valign(Gtk.Align.CENTER)
            play_btn.connect("clicked", lambda _b, gid=g["id"]: self._async_cmd({"cmd": "launch_game", "id": gid}, refresh_games=True))

            del_btn = Gtk.Button(icon_name="user-trash-symbolic")
            del_btn.add_css_class("flat")
            del_btn.set_valign(Gtk.Align.CENTER)
            del_btn.set_tooltip_text(_tr("Remove from library"))
            del_btn.connect("clicked", lambda _b, gid=g["id"]: self._async_cmd({"cmd": "remove_game", "id": gid}, refresh_games=True))

            card.append(info)
            card.append(auto_sw)
            card.append(play_btn)
            card.append(del_btn)
            self.lib_list.append(card)

    def _build_tab_booster(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        clamp = Adw.Clamp(maximum_size=900)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(16)
        root.set_margin_bottom(22)
        root.set_margin_start(16)
        root.set_margin_end(16)

        self.cfg_switches: dict[str, Adw.SwitchRow] = {}

        def make_switch(grp: Adw.PreferencesGroup, key: str, title: str, subtitle: str) -> None:
            row = Adw.SwitchRow(title=_gt_esc_amp(title), subtitle=_gt_esc_amp(subtitle))
            row.connect("notify::active", lambda r, _p, k=key: self._on_cfg_toggle(k, r.get_active()))
            self.cfg_switches[key] = row
            grp.add(row)

        g1 = Adw.PreferencesGroup(title=_gt_esc_amp(_tr("Auto Detection")))
        make_switch(g1, "auto_mode_enabled", _tr("Auto Game Mode"), _tr("Enable booster instantly when a game is detected."))
        make_switch(g1, "auto_detect_any_exe", _tr("Detect All .exe Files (Wine/Proton)"), _tr("Automatically recognize new Windows games outside Wine system helpers."))
        make_switch(g1, "auto_add_detected_exe", _tr("Auto-Sort New .exe to Library"), _tr("Add newly detected .exe games straight to the Game Library tab."))
        make_switch(g1, "niri_fullscreen_on_game", "Auto Fullscreen Niri", _tr("Send fullscreen-window action to the active window when Game Mode starts."))
        make_switch(g1, "notifications_enabled", "Notifikasi Desktop", _tr("Show notifications when switching modes."))
        root.append(g1)

        g2 = Adw.PreferencesGroup(title=_gt_esc_amp("Optimasi CPU, GPU &amp; RAM/HDD (CachyOS)"))
        make_switch(g2, "power_profile_boost", "Boost Power Profile (CPU)", _tr("Switch to performance (or balanced if CPU is limited)."))
        _gb_pro_attach_ui(g2)
        make_switch(g2, "renice_bg_enabled", _tr("Throttle Heavy Background Processes"), _tr("Set nice +12 &amp; HDD idle I/O for browsers/Electron while gaming (requires Deep Boost)."))
        make_switch(g2, "boost_game_priority", _tr("Prioritize Game Processes"), _tr("Set nice -5 &amp; high I/O priority for game processes (requires Deep Boost)."))
        make_switch(g2, "gpu_freq_boost", _tr("Lock Intel i915 GPU Clock"), _tr("Raise gt_min_freq_mhz while gaming for steadier FPS (requires Deep Boost)."))
        make_switch(g2, "drop_caches_on_game", "Bersihkan Page Cache HDD Sekali", _tr("Run sync + drop_caches before launching a game to free RAM (requires Deep Boost)."))
        make_switch(g2, "zram_tune_enabled", "Optimasi ZRAM (swappiness=150)", _tr("Compress cold RAM faster into ZRAM for game textures (requires Deep Boost)."))
        make_switch(g2, "use_gamemoderun", _tr("Use gamemoderun on Launch"), _tr("Automatically wrap game launches with GameMode."))
        make_switch(g2, "mesa_glthread", _tr("Enable mesa_glthread=true"), _tr("Helpful for OpenGL games (like Minecraft) on Intel HD 500."))
        root.append(g2)

        g3 = Adw.PreferencesGroup(
            title=_gt_esc_amp(_tr("Process &amp; Scan Folder List")),
            description=_gt_esc_amp(_tr("Comma-separated. Niri, iNiR, PipeWire, Tailscale, and GameTools are always protected.")),
        )
        self.hogs_row = Adw.EntryRow(title="Background Hogs")
        self.dirs_row = Adw.EntryRow(title="Folder Scan .exe")
        self.svcs_row = Adw.EntryRow(title="Stop User Service (opsional)")
        save_lists_btn = Gtk.Button(label=_tr("Save List"))
        save_lists_btn.add_css_class("suggested-action")
        save_lists_btn.set_margin_top(6)
        save_lists_btn.connect("clicked", self._save_lists)
        g3.add(self.hogs_row)
        g3.add(self.dirs_row)
        g3.add(self.svcs_row)
        root.append(g3)
        root.append(save_lists_btn)

        log_lbl = Gtk.Label(label="LOG AKSI BOOSTER", xalign=0)
        log_lbl.add_css_class("gm-section-title")
        root.append(log_lbl)

        self.log_label = Gtk.Label(label="Menunggu aktivitas...", xalign=0, wrap=True, selectable=True)
        self.log_label.add_css_class("gm-log")
        root.append(self.log_label)

        clamp.set_child(root)
        scroll.set_child(clamp)
        return scroll

    def _on_cfg_toggle(self, key: str, val: bool) -> None:
        if not self._updating_ui:
            self._async_cmd({"cmd": "update_config", "patch": {key: val}})

    def _save_lists(self, _btn: Gtk.Button) -> None:
        hogs = [x.strip().lower() for x in self.hogs_row.get_text().split(",") if x.strip()]
        dirs = [x.strip() for x in self.dirs_row.get_text().split(",") if x.strip()]
        svcs = [x.strip() for x in self.svcs_row.get_text().split(",") if x.strip()]
        self._async_cmd({
            "cmd": "update_config",
            "patch": {"bg_hog_names": hogs, "scan_dirs": dirs, "stop_user_services": svcs},
        })
        self._set_toast(_tr("Process & scan folder list saved."))

    def _build_tab_system(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        clamp = Adw.Clamp(maximum_size=900)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(16)
        root.set_margin_bottom(22)
        root.set_margin_start(16)
        root.set_margin_end(16)

        self.sys_helper_lbl = Gtk.Label(label=_tr("System status: checking..."), xalign=0, wrap=True)
        self.sys_helper_lbl.add_css_class("gm-card")
        root.append(self.sys_helper_lbl)

        snippet = (
            _tr("// Add these 2 lines inside the binds { ... } block in ~/.config/niri/config.kdl\nMod+G { spawn \"/usr/bin/game-booster-ctl\" \"toggle\"; }\nMod+Shift+G { spawn \"/usr/bin/game-booster\"; }\n\n// Window rule mengambang (ditambahkan otomatis oleh game-booster-ctl integrate-niri)\nwindow-rule {\n    match app-id=\"id.yuda.GameBooster\"\n    open-floating true\n    default-column-width { fixed 960; }\n    default-window-height { fixed 690; }\n}")
        )
        g_niri = Adw.PreferencesGroup(title=_gt_esc_amp("Integrasi Keybind &amp; Floating Window Niri"))
        lbl_snip = Gtk.Label(label=snippet, xalign=0, wrap=True, selectable=True)
        lbl_snip.add_css_class("gm-log")
        copy_btn = Gtk.Button(label=_tr("Copy Niri Configuration"))
        copy_btn.connect("clicked", lambda *_: self._copy_text(snippet, _tr("Niri configuration copied!")))
        g_niri.add(lbl_snip)
        root.append(g_niri)
        root.append(copy_btn)

        boost_cmd = (
            "sudo game-booster-setup-boost enable\n"
            "systemctl --user restart game-booster.service"
        )
        g_help = Adw.PreferencesGroup(
            title=_gt_esc_amp(_tr("Enable Deep Boost (Optional: GPU i915, Renice, HDD I/O, ZRAM &amp; Cache)")),
            description=_gt_esc_amp(_tr("Run in fish terminal to enable the limited-privilege root helper:")),
        )
        lbl_help = Gtk.Label(label=boost_cmd, xalign=0, selectable=True)
        lbl_help.add_css_class("gm-log")
        g_help.add(lbl_help)
        root.append(g_help)

        rm_cmd = "sudo pacman -Rns game-booster"
        g_rm = Adw.PreferencesGroup(
            title=_gt_esc_amp(_tr("Uninstall Software (Clean Removal)")),
            description=_gt_esc_amp(_tr("Run in fish terminal if you ever want to uninstall GameTools:")),
        )
        lbl_rm = Gtk.Label(label=rm_cmd, xalign=0, selectable=True)
        lbl_rm.add_css_class("gm-log")
        g_rm.add(lbl_rm)
        root.append(g_rm)

        clamp.set_child(root)
        scroll.set_child(clamp)
        return scroll

    def _copy_text(self, text: str, notice: str) -> None:
        Gdk.Display.get_default().get_clipboard().set(text)
        self._set_toast(notice)

    def _poll_loop(self) -> None:
        while not self._stop_poll:
            st = ipc_call({"cmd": "status"}, timeout=2.0)
            games_resp = None
            if st.get("ok") and st.get("games_version", 0) != self._games_version_seen:
                games_resp = ipc_call({"cmd": "list_games"}, timeout=3.0)
            GLib.idle_add(self._apply_update, st, games_resp)
            time.sleep(1.2)

    def _apply_update(self, st: dict[str, Any], games_resp: dict[str, Any] | None) -> bool:
        if not st.get("ok"):
            self.status_pill.set_text("DAEMON OFFLINE")
            self.hero_title.set_text(_tr("GameTools Daemon Disconnected"))
            self.hero_sub.set_text(st.get("error", _tr("Reconnecting...")))
            return False

        mode = st["mode"]
        active_game = st.get("active_game")
        running = st.get("running_games", [])
        m = st["metrics"]
        br = st["boost_report"]
        cfg = st["config"]

        for cls in ("gm-pill-idle", "gm-pill-game", "gm-pill-coding", "gm-pill-media"):
            self.status_pill.remove_css_class(cls)
        if mode == "game":
            self.status_pill.set_text("GAME MODE ACTIVE")
            self.status_pill.add_css_class("gm-pill-game")
            self.hero_card.add_css_class("gm-card-active")
            gname = active_game["name"] if active_game else "Manual Boost"
            tag = _tr("Auto") if st.get("auto_active") else "Manual"
            self.hero_title.set_text(_trf("Game Mode Active ({tag}) — {gname}", tag=tag, gname=gname))
            self.hero_sub.set_text(_tr("CPU, RAM/ZRAM, and GPU are focused on gaming. Exiting the game restores the system automatically."))
            self.quick_toggle_btn.set_label(_tr("Disable Game Mode"))
        elif mode == "coding":
            self.status_pill.set_text("CODING & SERVER")
            self.status_pill.add_css_class("gm-pill-coding")
            self.hero_card.remove_css_class("gm-card-active")
            self.hero_title.set_text("Mode Coding & Server")
            self.hero_sub.set_text(_tr("Balanced profile keeps terminals, VSCodium, and background services steady."))
            self.quick_toggle_btn.set_label(_tr("Enable Game Mode"))
        elif mode == "media":
            self.status_pill.set_text(_tr("MEDIA / SAVER"))
            self.status_pill.add_css_class("gm-pill-media")
            self.hero_card.remove_css_class("gm-card-active")
            self.hero_title.set_text(_tr("Media / Power-Saver Mode"))
            self.hero_sub.set_text(_tr("Power-saver active to keep the laptop cool & quiet while playing media."))
            self.quick_toggle_btn.set_label(_tr("Enable Game Mode"))
        else:
            self.status_pill.set_text("BALANCED")
            self.status_pill.add_css_class("gm-pill-idle")
            self.hero_card.remove_css_class("gm-card-active")
            self.hero_title.set_text(_tr("GameTools — Auto Standby"))
            self.hero_sub.set_text(_tr("Opening a registered game or Wine/Proton .exe triggers Game Mode automatically."))
            self.quick_toggle_btn.set_label(_tr("Enable Game Mode"))

        for key, btn in self.mode_buttons.items():
            for cls in ("gm-mode-selected-game", "gm-mode-selected-coding", "gm-mode-selected-media", "gm-mode-selected-idle"):
                btn.remove_css_class(cls)
            if key == mode:
                btn.add_css_class(f"gm-mode-selected-{key}")

        cpu_ghz = m["cpu_mhz"] / 1000.0 if m["cpu_mhz"] else 0.0
        temp_txt = f"{m['cpu_temp']:.0f}°C" if m["cpu_temp"] > 0 else "—"
        self.cpu_gauge.update_data(m["cpu_pct"], f"{cpu_ghz:.2f} GHz • {temp_txt}", f"IO Wait HDD: {m['iowait_pct']:.1f}%")
        self.ram_gauge.update_data(
            m["ram_pct"],
            f"{m['ram_used_gb']:.2f} / {m['ram_total_gb']:.1f} GB",
            f"ZRAM/Swap: {m['swap_used_gb']:.2f} GB" if m["has_zram"] else f"Swap: {m['swap_used_gb']:.2f} GB",
        )
        gpu_sub2 = "Sensor: i915 RC6" if m["gpu_mode"] == "rc6" else ("Sensor: Clock" if m["gpu_mode"] == "clk" else "i915 N/A")
        self.gpu_gauge.update_data(m["gpu_pct"], f"{m['gpu_cur_mhz']} / {m['gpu_max_mhz']} MHz", gpu_sub2)

        self.stat_bg_tuned.set_text(_trf("{count} process(es)", count=br["tuned_bg_count"]))
        self.stat_cache.set_text(f"+{br['freed_cache_mb']:.0f} MB")
        self.stat_gpu_clk.set_text(_tr("ACTIVE") if br["gpu_boosted"] else "Normal")
        self.stat_helper.set_text(_tr("ACTIVE") if br["helper_ok"] else _tr("Inactive"))

        run_sig = tuple(sorted(f"{g['id']}:{int(g['rss_mb'])}" for g in running))
        new_run_ids = {g["id"] for g in running}
        if run_sig != self._running_sig:
            self._running_sig = run_sig
            while (ch := self.running_box.get_first_child()) is not None:
                self.running_box.remove(ch)
            if not running:
                lbl = Gtk.Label(label=_tr("No game processes are currently running."), xalign=0)
                lbl.add_css_class("gm-dim")
                self.running_box.append(lbl)
            else:
                for g in running:
                    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                    txt = Gtk.Label(
                        label=f"{g['name']}  •  {g['category'].upper()}  •  RAM {g['rss_mb']:.0f} MB  •  PID {', '.join(map(str, g['pids'][:3]))}",
                        xalign=0, hexpand=True,
                    )
                    kbtn = Gtk.Button(label=_tr("Close Game"))
                    kbtn.add_css_class("destructive-action")
                    kbtn.connect("clicked", lambda _b, gid=g["id"]: self._async_cmd({"cmd": "kill_game", "id": gid}))
                    row.append(txt)
                    row.append(kbtn)
                    self.running_box.append(row)

        if cfg != self._config_cache:
            self._config_cache = dict(cfg)
            self._updating_ui = True
            for key, sw in self.cfg_switches.items():
                sw.set_active(bool(cfg.get(key, False)))
            self.hogs_row.set_text(", ".join(cfg.get("bg_hog_names", [])))
            self.dirs_row.set_text(", ".join(cfg.get("scan_dirs", [])))
            self.svcs_row.set_text(", ".join(cfg.get("stop_user_services", [])))
            self._updating_ui = False

        if br.get("last_actions"):
            self.log_label.set_text("\n".join(br["last_actions"][-10:]))

        self.sys_helper_lbl.set_text(
            _trf("Available Power Profiles: {pp}\nGameMode (gamemoderun): {gm}\nZRAM detected: {zr}\nDeep Boost Helper: {hb}", pp=(", ".join(br["power_profiles_available"]) or _tr("not detected")), gm=(_tr("AVAILABLE") if br["gamemoded_ok"] else _tr("Not installed")), zr=(_tr("YES") if m["has_zram"] else _tr("No")), hb=(_tr("ACTIVE (Renice / GPU / ZRAM / Cache fully reversible)") if br["helper_ok"] else _tr("INACTIVE — run the Deep Boost command below")))
        )

        need_lib_render = False
        if games_resp and games_resp.get("ok"):
            self._games_cache = games_resp["games"]
            self._games_version_seen = games_resp["games_version"]
            need_lib_render = True
        if new_run_ids != self._running_ids:
            self._running_ids = new_run_ids
            need_lib_render = True
        if need_lib_render:
            self._render_library()

        return False


class GameBoosterApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(
            application_id="id.yuda.GameBooster",
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        provider = Gtk.CssProvider()
        if hasattr(provider, "load_from_string"):
            provider.load_from_string(CSS)
        else:
            provider.load_from_data(CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def do_activate(self) -> None:
        win = self.props.active_window
        if not win:
            win = MainWindow(self)
        win.present()


if __name__ == "__main__":
    GameBoosterApp().run(sys.argv)
