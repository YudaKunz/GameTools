from pathlib import Path
import re
import shutil

PKG_DIR = Path("/home/yuda/niri-gamemode-src")
UI_PATH = PKG_DIR / "ui.py"
PB_PATH = PKG_DIR / "PKGBUILD"
BAK_DIR = PKG_DIR / "_backup_lama"

ABOUT_BLOCK = '''    # === GB_ABOUT_START ===
    _gb_license_text = (
        "MIT License\\n\\n"
        "Copyright (c) 2026 Yuda Dev Software (Pembuat: Yuda)\\n\\n"
        "Permission is hereby granted, free of charge, to any person obtaining a copy\\n"
        "of this software and associated documentation files (the \\"Software\\"), to deal\\n"
        "in the Software without restriction, including without limitation the rights\\n"
        "to use, copy, modify, merge, publish, distribute, sublicense, and/or sell\\n"
        "copies of the Software, and to permit persons to whom the Software is\\n"
        "furnished to do so, subject to the following conditions:\\n\\n"
        "The above copyright notice and this permission notice shall be included in all\\n"
        "copies or substantial portions of the Software.\\n\\n"
        "THE SOFTWARE IS PROVIDED \\"AS IS\\", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\\n"
        "IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\\n"
        "FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\\n"
        "AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\\n"
        "LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\\n"
        "OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\\n"
        "SOFTWARE."
    )

    def _show_about_dialog(_btn) -> None:
        root = status_row.get_root()
        if hasattr(Adw, "AboutDialog"):
            dlg = Adw.AboutDialog()
            dlg.set_application_name("Game Booster Pro")
            dlg.set_developer_name("Yuda Dev Software")
            dlg.set_version("2.0.0")
            dlg.set_developers(["Yuda (Yuda Dev Software)"])
            dlg.set_copyright("© 2026 Yuda Dev Software")
            dlg.set_license_type(Gtk.License.MIT_X11)
            dlg.set_license(_gb_license_text)
            dlg.set_comments(
                "Optimasi CPU, GPU, RAM & prioritas game realtime tanpa gimmick "
                "untuk CachyOS Linux & Windows 10."
            )
            dlg.present(root if isinstance(root, Gtk.Window) else None)
            return

        win = Gtk.Window(
            title="Tentang & Lisensi — Yuda Dev Software",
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
            label="Game Booster Pro v2.0.0 — Yuda Dev Software\\n"
                  "Pembuat: Yuda • © 2026 Yuda Dev Software • Lisensi: MIT"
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
        "Tentang Yuda Dev Software & Lisensi",
        "Game Booster Pro v2.0.0 • Pembuat: Yuda • © 2026 Yuda Dev Software (MIT License)",
    )
    btn_about = Gtk.Button(label="Lihat Lisensi")
    btn_about.set_valign(Gtk.Align.CENTER)
    btn_about.connect("clicked", _show_about_dialog)
    about_row.add_suffix(btn_about)
    group.add(about_row)
    # === GB_ABOUT_END ===

'''


def main() -> int:
    BAK_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(UI_PATH, BAK_DIR / "ui.py.pre-about")
    txt = UI_PATH.read_text(encoding="utf-8")

    if "# === GB_ABOUT_START ===" in txt:
        new_txt, n = re.subn(
            r"    # === GB_ABOUT_START ===.*?    # === GB_ABOUT_END ===\n+",
            lambda _: ABOUT_BLOCK,
            txt,
            count=1,
            flags=re.DOTALL,
        )
        if n != 1:
            raise SystemExit("Gagal memperbarui blok GB_ABOUT di ui.py.")
    else:
        anchor = "    _refresh()\n    GLib.idle_add(_try_hook_win)\n    GLib.timeout_add_seconds(3, _poll)"
        if anchor not in txt:
            raise SystemExit("Anchor UI tidak ditemukan. Pastikan patch_gb_pro.py / patch_cpu_freq.py sudah terpasang.")
        new_txt = txt.replace(anchor, ABOUT_BLOCK + anchor, 1)

    compile(new_txt, str(UI_PATH), "exec")
    UI_PATH.write_text(new_txt, encoding="utf-8")
    print("ui.py diperbarui dengan Tentang Yuda Dev Software & Lisensi.")

    pb_txt = PB_PATH.read_text(encoding="utf-8")
    m = re.search(r"^pkgrel=(\d+)$", pb_txt, re.MULTILINE)
    if m:
        nr = int(m.group(1)) + 1
        pb_txt = pb_txt[: m.start()] + f"pkgrel={nr}" + pb_txt[m.end() :]
        PB_PATH.write_text(pb_txt, encoding="utf-8")
        print(f"PKGBUILD pkgrel dinaikkan ke {nr}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
