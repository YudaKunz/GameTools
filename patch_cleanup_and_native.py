from pathlib import Path
import re
import shutil

PKG_DIR = Path("/home/yuda/niri-gamemode-src")
DM_PATH = PKG_DIR / "daemon.py"
UI_PATH = PKG_DIR / "ui.py"
PB_PATH = PKG_DIR / "PKGBUILD"
BAK_DIR = PKG_DIR / "_backup_lama"

NEW_NON_GAME_RE = (
    '_GB_NON_GAME_FOLDER_RE = re.compile(\n'
    '    r"(?i)(?:^|[/\\\\\\s\\-_])(?:save\\s*data|savedata|mod\\s*bahasa|patch\\s*bahasa|'
    'z[\\-\\s]?launcher|voice\\s*editor|polymc|prismlauncher|backup|backups)'
    '(?:$|[/\\\\\\s\\-_\\(\\[])"\n'
    ')'
)

OLD_CLEANUP_BLOCK = r'''        # 1. Bersihkan entri non-game (dotnet/setup/runtime/Package Cache/Steamworks Shared/mod/save/launcher)
        cleaned_games: list[dict[str, Any]] = []
        for g in self.games:
            src_tag = g.get("source", "")
            cat = g.get("category", "")
            name_low = g.get("name", "").lower()
            ep_low = (g.get("exec_path") or "").lower().replace("\\", "/")
            if "steamworks shared" in name_low or "steamworks shared" in ep_low:
                removed += 1
                continue
            if src_tag in ("scanner", "auto_exe") and cat == "exe":
                check_path = g.get("exec_path") or g.get("exe_name") or ""
                if check_path and _gb_is_junk_exe(check_path, ignored):
                    removed += 1
                    continue
                if ep_low and _GB_NON_GAME_FOLDER_RE.search(ep_low):
                    removed += 1
                    continue
            cleaned_games.append(g)

        if removed > 0:
            self.games = cleaned_games
            self._save_games()
            self._log(f"Pembersihan: -{removed} entri non-game dibuang.")'''

NEW_CLEANUP_BLOCK = r'''        # 1. Bersihkan entri non-game, duplikat launcher, & selaraskan kategori linux -> native
        meta_changed = False
        cleaned_games: list[dict[str, Any]] = []
        muse_main_exists = Path("/mnt/diskd/Games/Muse.Dash.v4.11.0/Muse Dash/MuseDash.exe").is_file()
        for g in self.games:
            src_tag = g.get("source", "")
            cat = g.get("category", "")
            name_low = g.get("name", "").lower()
            ep_low = (g.get("exec_path") or "").lower().replace("\\", "/")

            if "steamworks shared" in name_low or "steamworks shared" in ep_low:
                removed += 1
                continue

            if cat in ("linux", "native") and src_tag == "scanner":
                if any(k in name_low or k in ep_low for k in ("niri gamemode", "niri-gamemode", "luatools")):
                    removed += 1
                    continue

            if cat == "linux":
                g["category"] = "native"
                cat = "native"
                meta_changed = True

            if src_tag in ("scanner", "auto_exe") and cat == "exe":
                check_path = g.get("exec_path") or g.get("exe_name") or ""
                if check_path and _gb_is_junk_exe(check_path, ignored):
                    removed += 1
                    continue
                if ep_low and _GB_NON_GAME_FOLDER_RE.search(ep_low):
                    removed += 1
                    continue
                if muse_main_exists and ep_low.endswith("/muse.dash.v4.11.0/muse dash.exe"):
                    removed += 1
                    continue
                if ep_low.endswith("/need for speed most wanted original/speed.exe") and g.get("name") != "Need For Speed Most Wanted Original":
                    g["name"] = "Need For Speed Most Wanted Original"
                    meta_changed = True
                if "muse.dash.v4.11.0" in ep_low and g.get("name", "").lower() == "musedash":
                    g["name"] = "Muse Dash"
                    meta_changed = True

            cleaned_games.append(g)

        if removed > 0 or meta_changed:
            self.games = cleaned_games
            self._save_games()
            if removed > 0:
                self._log(f"Pembersihan: -{removed} entri non-game/duplikat dibuang.")'''


def main() -> int:
    BAK_DIR.mkdir(parents=True, exist_ok=True)

    # --- Patch daemon.py ---
    dm_txt = DM_PATH.read_text(encoding="utf-8")
    shutil.copy2(DM_PATH, BAK_DIR / "daemon.py.pre-cleanup")

    dm_txt = dm_txt.replace(
        '_GB_CAT_ORDER = {"steam": 0, "minecraft": 1, "roblox": 2, "linux": 3, "exe": 4}',
        '_GB_CAT_ORDER = {"steam": 0, "minecraft": 1, "roblox": 2, "native": 3, "linux": 3, "exe": 4}',
        1,
    )

    dm_txt, n_ng = re.subn(
        r'_GB_NON_GAME_FOLDER_RE\s*=\s*re\.compile\(\s*r"[^"]+"\s*\)',
        lambda _: NEW_NON_GAME_RE,
        dm_txt,
        count=1,
    )
    if not n_ng:
        print("Gagal memperbarui _GB_NON_GAME_FOLDER_RE di daemon.py.")
        return 1

    old_skip = r'r"unins\d*|uninstall.*|.*[\-_]setup|setup.*|install.*|installer.*|"'
    new_skip = r'r"unins\d*|uninst.*|uninstall.*|.*setup|setup.*|install.*|installer.*|scrcpy.*|ui32|vlauncher.*|luatools.*|"'
    if old_skip in dm_txt:
        dm_txt = dm_txt.replace(old_skip, new_skip, 1)
    else:
        print("Info: pola _GB_HARD_SKIP_RE sudah berubah, melewati penggantian regex.")

    dm_txt = dm_txt.replace(
        '"game-booster", "steam",',
        '"game-booster", "niri-gamemode", "luatools", "steam",',
        1,
    )
    dm_txt = dm_txt.replace(
        'if any(k in name.lower() for k in ("game booster", "polymc", "prismlauncher", "sober")):',
        'if any(k in name.lower() for k in ("game booster", "niri gamemode", "luatools", "polymc", "prismlauncher", "sober")):',
        1,
    )
    dm_txt = dm_txt.replace('"category": "linux",', '"category": "native",')

    if OLD_CLEANUP_BLOCK not in dm_txt:
        print("Gagal menemukan blok pembersihan # 1 di daemon.py.")
        return 1
    dm_txt = dm_txt.replace(OLD_CLEANUP_BLOCK, NEW_CLEANUP_BLOCK, 1)

    dm_txt = dm_txt.replace(
        "if added > 0 or removed > 0 or order_changed:",
        "if added > 0 or removed > 0 or order_changed or meta_changed:",
        1,
    )

    compile(dm_txt, str(DM_PATH), "exec")
    DM_PATH.write_text(dm_txt, encoding="utf-8")
    print("daemon.py berhasil dipatch & lolos cek sintaks.")

    # --- Patch ui.py ---
    ui_txt = UI_PATH.read_text(encoding="utf-8")
    shutil.copy2(UI_PATH, BAK_DIR / "ui.py.pre-nativechip")
    old_chip = '("steam", "Steam"), ("custom", "Custom"),'
    new_chip = '("steam", "Steam"), ("native", "Native Linux"), ("custom", "Custom"),'
    if old_chip in ui_txt:
        ui_txt = ui_txt.replace(old_chip, new_chip, 1)
        compile(ui_txt, str(UI_PATH), "exec")
        UI_PATH.write_text(ui_txt, encoding="utf-8")
        print("ui.py berhasil ditambah tombol filter 'Native Linux'.")
    elif '"native"' in ui_txt and 'Native Linux' in ui_txt:
        print("ui.py sudah memiliki filter 'Native Linux'.")
    else:
        print("Gagal menemukan baris filter chip di ui.py.")
        return 1

    # --- Naikkan pkgrel ---
    pb_txt = PB_PATH.read_text(encoding="utf-8")
    m_rel = re.search(r"^pkgrel=(\d+)$", pb_txt, re.MULTILINE)
    if m_rel:
        new_rel = int(m_rel.group(1)) + 1
        pb_txt = pb_txt[: m_rel.start()] + f"pkgrel={new_rel}" + pb_txt[m_rel.end() :]
        PB_PATH.write_text(pb_txt, encoding="utf-8")
        print(f"PKGBUILD pkgrel dinaikkan ke {new_rel}.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
