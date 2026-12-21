from pathlib import Path
import re
import shutil
import sys

PKG_DIR = Path("/home/yuda/niri-gamemode-src")
DM_PATH = PKG_DIR / "daemon.py"
PB_PATH = PKG_DIR / "PKGBUILD"
BAK_DIR = PKG_DIR / "_backup_lama"

HELPERS_CODE = r'''
# --- Smart Accurate Scanner & Sorter (Home + Disk D: + /mnt/linuxdata) ---
_GB_SKIP_DIRS = {
    ".cache", ".git", ".hg", ".svn", ".npm", ".pnpm-store", ".yarn",
    ".cargo", ".rustup", ".gradle", ".m2", ".ivy2", ".venv", "venv",
    "__pycache__", "node_modules", ".trash", "trash", ".mozilla",
    ".config", "windows", "$recycle.bin", "system volume information",
    "recovery", "perflogs", "msocache", "config.msi", "programdata",
    "package cache", "appdata", "shadercache", "compatdata", "downloading",
    "workshop", "depotcache", "temp", "tmp", "clientui", "steamui",
    "tenfoot", "friends", "graphics", "logs", "dumps", "userdata",
    "_backup_lama", "_commonredist", "directx", "vcredist", "redist",
    "prerequisites", "easyanticheat", "battleye", "crashreportclient",
    "niri-gamemode-src", "dosdevices",
}

_GB_JUNK_PATH_PARTS = (
    "windows/system32", "windows/syswow64", "windows/winsxs",
    "programdata/", "package cache/", "_commonredist/", "/directx/",
    "/vcredist/", "/redist/", "/prerequisites/", "easyanticheat/",
    "battleye/", "crashreportclient/", "$recycle.bin/",
    "system volume information/", "/appdata/", "node_modules/",
    "/.cache/",
)

_GB_HARD_SKIP_RE = re.compile(
    r"(?i)^(?:"
    r"unins\d*|uninstall.*|.*[\-_]setup|setup.*|install.*|installer.*|"
    r"inst[\-_].*|.*dotnet.*|.*windowsdesktop.*|.*[\-_]runtime.*|"
    r"vcredist.*|vc_redist.*|dxsetup.*|dxwebsetup.*|oalinst.*|"
    r"physx.*|openal.*|ue\d*prereq.*|prereq.*|redist.*|"
    r"unitycrashhandler.*|crashhandler.*|crashreport.*|crashpad.*|bugsplat.*|ue\d*crash.*|"
    r"autoupdate.*|updater.*|patcher.*|cefsharp.*|qtwebengine.*|.*subprocess.*|.*webview.*|"
    r"easyanticheat.*|eac_.*|battleye.*|beclient.*|beservice.*|"
    r"activation.*|touchup.*|cleanup.*|steamerrorreporter.*|gameoverlayui|"
    r"steam|steamwebhelper.*|steamservice.*|epicgameslauncher.*|goggalaxy.*|"
    r"ubisoftconnect.*|eadesktop.*|origin.*|discord.*|obs(?:32|64)?|"
    r"7za?|winrar.*|ffmpeg.*|ffprobe.*|ffplay.*|adb|fastboot|"
    r"python.*|node|git.*|curl|wget|aria2c|sqlite.*|cmd|powershell|conhost|"
    r"corel.*|testgame|edgeupdate.*|iscriptevaluator.*|"
    r"winemenubuilder|wineboot|winecfg|winepath|winedevice|regedit|regsvr32|"
    r"rundll32|msiexec|explorer|notepad|wordpad|taskmgr|write|winhlp32|hh|dxdiag|winver"
    r")\.exe$"
)

_GB_PENALTY_RE = re.compile(
    r"(?i)(launcher|updater|patcher|config|settings|dedicated|server|editor|benchmark|safe.?mode|modmanager|modloader)"
)

_GB_GAME_HINTS = {
    "games", "game", "steamlibrary", "steamapps", "common",
    "gog", "heroic", "lutris", "itch", "rpg", "visualnovel",
}

_GB_GAME_DLLS = {
    "steam_api.dll", "steam_api64.dll", "steam_appid.txt",
    "fmod.dll", "fmod64.dll", "fmodstudio.dll", "sdl2.dll",
    "openal32.dll", "d3dcompiler_47.dll", "binkw32.dll", "bink2w64.dll",
    "eossdk-win64-shipping.dll", "d3d9.dll", "d3d11.dll", "nvapi64.dll",
}

_GB_STEAM_SKIP = ("proton ", "steam linux runtime", "steamworks common", "steam client")
_GB_CAT_ORDER = {"steam": 0, "minecraft": 1, "roblox": 2, "exe": 3}


def _gb_is_junk_exe(raw_path: str, ignored: set[str]) -> bool:
    norm = raw_path.replace("\\", "/").lower()
    fname = norm.rsplit("/", 1)[-1]
    if not fname.endswith(".exe"):
        return True
    if fname in ignored or _GB_HARD_SKIP_RE.match(fname):
        return True
    if any(part in norm for part in _GB_JUNK_PATH_PARTS):
        return True
    return False


def _gb_listdir_low(path: Path) -> set[str]:
    try:
        return {e.name.lower() for e in os.scandir(path)}
    except OSError:
        return set()


def _gb_is_windows_os_mount(mount: Path) -> bool:
    return (mount / "Windows" / "System32").is_dir() and (mount / "Users").is_dir()


def _gb_detect_data_mounts() -> tuple[list[Path], list[str]]:
    import json as _json
    import subprocess as _subprocess

    mounts: list[Path] = []
    unmounted_ntfs: list[str] = []
    skip_mp = {"/", "/boot", "/boot/efi", "/home", "/var", "/tmp", "/swap"}
    try:
        proc = _subprocess.run(
            ["lsblk", "-J", "-o", "PATH,LABEL,FSTYPE,MOUNTPOINT,SIZE"],
            capture_output=True, text=True, timeout=5,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = _json.loads(proc.stdout)

            def walk_dev(nodes: list[dict[str, Any]]) -> None:
                for node in nodes:
                    fs = (node.get("fstype") or "").lower()
                    mp = node.get("mountpoint")
                    dev = node.get("path") or ""
                    size_s = node.get("size") or ""
                    if fs in {"ntfs", "ntfs3", "fuseblk", "exfat", "ext4"}:
                        if mp and mp not in skip_mp:
                            p = Path(mp)
                            if p.is_dir() and not _gb_is_windows_os_mount(p):
                                mounts.append(p.resolve())
                        elif not mp and fs in {"ntfs", "ntfs3", "fuseblk", "exfat"}:
                            if dev and not size_s.endswith("M"):
                                unmounted_ntfs.append(f"{dev} ({size_s})")
                    if node.get("children"):
                        walk_dev(node["children"])

            walk_dev(data.get("blockdevices", []))
    except Exception:
        pass

    for base in (Path("/run/media") / Path.home().name, Path("/mnt"), Path("/media")):
        if base.is_dir():
            try:
                for child in sorted(base.iterdir()):
                    if child.is_dir() and not _gb_is_windows_os_mount(child):
                        rp = child.resolve()
                        if rp not in mounts:
                            mounts.append(rp)
            except OSError:
                continue

    dedup: list[Path] = []
    for p in mounts:
        if p not in dedup:
            dedup.append(p)
    return dedup, unmounted_ntfs


def _gb_game_root(exe: Path) -> Path:
    parent = exe.parent
    pname = parent.name.lower()
    gpname = parent.parent.name.lower() if parent.parent else ""
    if pname in {"win64", "win32", "x64", "x86"} and gpname in {"binaries", "bin"}:
        return parent.parent.parent
    if pname in {"bin", "bin64", "bin32", "x64", "x86", "win64", "win32"} or pname.endswith(("_windows", "_win")):
        return parent.parent
    return parent


def _gb_clean_game_name(exe: Path, root: Path) -> str:
    stem = exe.stem
    stem = re.sub(r"(?i)[_\-\s]*(win64|win32|x64|x86)[_\-\s]*shipping$", "", stem)
    stem = re.sub(r"(?i)[_\-\s]+(win64|win32|x64|x86)$", "", stem)
    cleaned = re.sub(r"[_\.]+", " ", stem).strip()
    if cleaned.lower() in {"game", "main", "client", "app", "start", "shipping", "play", "run", "binary"}:
        return re.sub(r"[_\.]+", " ", root.name).strip()
    return cleaned or root.name


def _gb_score_exe(exe: Path, files_low: set[str], dirs_low: set[str], root: Path) -> tuple[int, float]:
    score = 0
    parent = exe.parent
    stem_low = exe.stem.lower()
    parts_low = [p.lower() for p in exe.parts]

    if "unityplayer.dll" in files_low or "gameassembly.dll" in files_low or any(d.endswith("_data") for d in dirs_low):
        score += 65
    elif "binaries" in parts_low and ("win64" in parts_low or "win32" in parts_low):
        score += 75 if stem_low.endswith("-shipping") else 55
    elif (
        {"game.rgss3a", "game.rgss2a", "game.rgssad"} & files_low
        or ("www" in dirs_low and (parent / "www" / "js" / "rpg_core.js").exists())
        or ("js" in dirs_low and (parent / "js" / "rmmz_core.js").exists())
        or ("data" in dirs_low and (parent / "data" / "System.json").exists())
    ):
        score += 60
    elif "renpy" in dirs_low or ("game" in dirs_low and any(f.endswith(".rpa") for f in _gb_listdir_low(parent / "game"))):
        score += 60
    elif any(f.endswith(".pck") for f in files_low):
        score += 60

    if _GB_GAME_DLLS & files_low:
        score += 40 if score == 0 else 10

    if any(p in _GB_GAME_HINTS for p in parts_low):
        score += 20

    norm_stem = re.sub(r"[^a-z0-9]", "", stem_low.replace("-win64-shipping", "").replace("-win32-shipping", ""))
    norm_root = re.sub(r"[^a-z0-9]", "", root.name.lower())
    if norm_stem and norm_root and (norm_stem in norm_root or norm_root in norm_stem):
        score += 15

    if _GB_PENALTY_RE.search(stem_low):
        score -= 25

    try:
        size_mb = exe.stat().st_size / (1024 * 1024)
    except OSError:
        size_mb = 0.0

    if score < 30 and size_mb < 0.5:
        score -= 15
    elif size_mb >= 2.0:
        score += 10
    elif size_mb >= 0.35:
        score += 5

    return score, size_mb


def _gb_find_best_exe(game_dir: Path, ignored: set[str], max_depth: int = 4) -> Path | None:
    best: tuple[int, float, Path] | None = None
    base_depth = len(game_dir.parts)
    for cur_root, dirs, files in os.walk(game_dir, followlinks=False):
        cp = Path(cur_root)
        depth = len(cp.parts) - base_depth
        dirs[:] = [] if depth >= max_depth else [d for d in dirs if d.lower() not in _GB_SKIP_DIRS]
        files_low = {f.lower() for f in files}
        dirs_low = {d.lower() for d in dirs}
        for fname in files:
            full = cp / fname
            if _gb_is_junk_exe(str(full), ignored):
                continue
            sc, sz = _gb_score_exe(full, files_low, dirs_low, game_dir)
            cand = (sc, sz, full)
            if best is None or cand[:2] > best[:2]:
                best = cand
    return best[2] if best else None
'''

NEW_SCAN_METHOD = r'''    def scan_games_locked(self) -> tuple[int, int]:
        added = 0
        removed = 0
        ignored = {x.lower() for x in self.config.get("ignored_exes", DEFAULT_IGNORED_EXES)}

        # 1. Bersihkan entri non-game (dotnet/setup/runtime/Package Cache) yang terlanjur tersimpan
        cleaned_games: list[dict[str, Any]] = []
        for g in self.games:
            src_tag = g.get("source", "")
            cat = g.get("category", "")
            if src_tag in ("scanner", "auto_exe") and cat == "exe":
                check_path = g.get("exec_path") or g.get("exe_name") or ""
                if check_path and _gb_is_junk_exe(check_path, ignored):
                    removed += 1
                    continue
            cleaned_games.append(g)
        if removed > 0:
            self.games = cleaned_games
            self._log(f"Pembersihan: -{removed} entri non-game dibuang.")

        existing_ids = {g.get("id", "") for g in self.games}
        existing_keys = {
            (g.get("category", ""), g.get("exe_name", "").lower(), g.get("name", "").lower())
            for g in self.games
        }
        existing_names = {g.get("name", "").lower() for g in self.games}
        existing_paths = {
            str(Path(g["exec_path"]).resolve()).lower()
            for g in self.games
            if g.get("exec_path") and Path(g["exec_path"]).exists()
        }

        def add_unique(game: dict[str, Any]) -> None:
            nonlocal added
            gid = game.get("id", "")
            key = (game["category"], game.get("exe_name", "").lower(), game["name"].lower())
            ep = game.get("exec_path", "")
            ep_norm = str(Path(ep).resolve()).lower() if ep and Path(ep).exists() else ""
            if gid in existing_ids or key in existing_keys or game["name"].lower() in existing_names:
                return
            if ep_norm and ep_norm in existing_paths:
                return
            self.games.append(game)
            existing_ids.add(gid)
            existing_keys.add(key)
            existing_names.add(game["name"].lower())
            if ep_norm:
                existing_paths.add(ep_norm)
            added += 1

        # 2. Roblox (Sober)
        sober_installed = (
            Path("/var/lib/flatpak/app/org.vinegarhq.Sober").exists()
            or (Path.home() / ".local/share/flatpak/app/org.vinegarhq.Sober").exists()
        )
        if sober_installed:
            add_unique({
                "id": "builtin-roblox-sober",
                "name": "Roblox (Sober)",
                "category": "roblox",
                "source": "scanner",
                "exe_name": "",
                "exec_path": "",
                "launch_cmd": "flatpak run org.vinegarhq.Sober",
                "match_patterns": ["org.vinegarhq.sober", "sober"],
                "auto_trigger": True,
                "use_gamemode": True,
                "play_count": 0,
                "last_played": 0,
            })

        # 3. Minecraft (PolyMC / PrismLauncher)
        for launcher_name, inst_root in [
            ("polymc", Path.home() / ".local/share/PolyMC/instances"),
            ("prismlauncher", Path.home() / ".local/share/PrismLauncher/instances"),
        ]:
            if inst_root.exists():
                for cfg in sorted(inst_root.glob("*/instance.cfg")):
                    txt = read_text(cfg)
                    m = re.search(r"^name=(.+)$", txt, re.MULTILINE)
                    inst_name = m.group(1).strip() if m else cfg.parent.name
                    add_unique({
                        "id": f"mc-{uuid.uuid4().hex[:8]}",
                        "name": f"Minecraft — {inst_name}",
                        "category": "minecraft",
                        "source": "scanner",
                        "exe_name": "",
                        "exec_path": str(cfg.parent),
                        "launch_cmd": f"{launcher_name} -l {shlex.quote(cfg.parent.name)}",
                        "match_patterns": ["net.minecraft", "knotclient", "fabric-loader"],
                        "auto_trigger": True,
                        "use_gamemode": True,
                        "play_count": 0,
                        "last_played": 0,
                    })

        # 4. Deteksi otomatis Disk D: & partisi data lain yang sedang ter-mount
        data_mounts, unmounted_ntfs = _gb_detect_data_mounts()
        if unmounted_ntfs:
            self._log(f"Info partisi NTFS belum ter-mount: {', '.join(unmounted_ntfs)}")

        # 5. Steam (Linux Home + libraryfolders.vdf + SteamLibrary / Steam Windows di Disk D:)
        steamapps_dirs: set[Path] = set()
        for root in (
            Path.home() / ".local/share/Steam",
            Path.home() / ".steam/steam",
            Path.home() / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
        ):
            sa = root / "steamapps"
            if sa.exists():
                steamapps_dirs.add(sa.resolve())
                vdf = read_text(sa / "libraryfolders.vdf")
                for m in re.finditer(r'"path"\s+"([^"]+)"', vdf):
                    extra = Path(m.group(1)) / "steamapps"
                    if extra.exists():
                        steamapps_dirs.add(extra.resolve())

        for dm in data_mounts:
            for rel in (
                "SteamLibrary/steamapps",
                "Steam/steamapps",
                "Games/SteamLibrary/steamapps",
                "Games/Steam/steamapps",
                "Program Files (x86)/Steam/steamapps",
                "Program Files/Steam/steamapps",
            ):
                sa = dm / rel
                if sa.is_dir():
                    steamapps_dirs.add(sa.resolve())

        steam_install_dirs: set[Path] = set()
        for sa in sorted(steamapps_dirs):
            for acf in sorted(sa.glob("appmanifest_*.acf")):
                txt = read_text(acf)
                m_id = re.search(r'"appid"\s+"(\d+)"', txt)
                m_name = re.search(r'"name"\s+"([^"]+)"', txt)
                m_dir = re.search(r'"installdir"\s+"([^"]+)"', txt)
                if not (m_id and m_name):
                    continue
                appid, name = m_id.group(1), m_name.group(1).strip()
                if any(skip in name.lower() for skip in _GB_STEAM_SKIP):
                    continue
                install_dir = sa / "common" / (m_dir.group(1) if m_dir else name)
                exe_name = ""
                if install_dir.exists():
                    steam_install_dirs.add(install_dir.resolve())
                    best_exe = _gb_find_best_exe(install_dir, ignored, max_depth=4)
                    if best_exe is not None:
                        exe_name = best_exe.name.lower()
                patterns = [f"steamapps/common/{m_dir.group(1).lower()}"] if m_dir else [name.lower()]
                if exe_name and exe_name not in patterns:
                    patterns.append(exe_name)
                add_unique({
                    "id": f"steam-{appid}",
                    "name": name,
                    "category": "steam",
                    "source": "scanner",
                    "exe_name": exe_name,
                    "exec_path": str(install_dir),
                    "launch_cmd": f"steam steam://rungameid/{appid}",
                    "match_patterns": patterns,
                    "auto_trigger": True,
                    "use_gamemode": True,
                    "play_count": 0,
                    "last_played": 0,
                })

        # 6. Scan akurat seluruh folder utama (/home/yuda), Disk D:, /mnt/linuxdata & scan_dirs
        scan_roots: list[tuple[Path, int, bool]] = [(Path.home().resolve(), 6, True)]
        wine_c = Path.home() / ".wine/drive_c"
        if wine_c.is_dir():
            scan_roots.append((wine_c.resolve(), 5, False))
        for dm in data_mounts:
            scan_roots.append((dm, 7, False))
        for raw_dir in self.config.get("scan_dirs", []):
            p = Path(os.path.expanduser(raw_dir))
            if p.exists():
                scan_roots.append((p.resolve(), 6, False))

        seen_roots: set[Path] = set()
        grouped_exes: dict[Path, tuple[int, float, dict[str, Any]]] = {}

        for base, max_depth, is_home in scan_roots:
            if base in seen_roots:
                continue
            seen_roots.add(base)
            base_depth = len(base.parts)

            for root_str, dirs, files in os.walk(base, followlinks=False):
                root_p = Path(root_str)
                try:
                    rp = root_p.resolve()
                except OSError:
                    dirs[:] = []
                    continue

                if any(rp == sd or sd in rp.parents for sd in steam_install_dirs):
                    dirs[:] = []
                    continue

                if any(s in root_str.lower() for s in _GB_JUNK_PATH_PARTS):
                    dirs[:] = []
                    continue

                depth = len(root_p.parts) - base_depth
                dirs_low_all = {d.lower() for d in dirs}

                # Di folder root Steam (Windows), cukup masuk ke steamapps/common saja
                if root_p.name.lower() == "steam" and "steamapps" in dirs_low_all:
                    dirs[:] = [d for d in dirs if d.lower() == "steamapps"]
                    continue
                if root_p.name.lower() == "steamapps" and "common" in dirs_low_all:
                    dirs[:] = [d for d in dirs if d.lower() == "common"]
                    continue

                if depth >= max_depth:
                    dirs[:] = []
                else:
                    dirs[:] = [
                        d for d in dirs
                        if d.lower() not in _GB_SKIP_DIRS
                        and not (is_home and d.startswith("."))
                    ]

                files_low = {f.lower() for f in files}
                dirs_low = {d.lower() for d in dirs}

                for fname in files:
                    full = root_p / fname
                    if _gb_is_junk_exe(str(full), ignored):
                        continue
                    groot = _gb_game_root(full)
                    sc, sz = _gb_score_exe(full, files_low, dirs_low, groot)
                    if sc < 40:
                        continue
                    fl = fname.lower()
                    entry = {
                        "id": f"exe-{uuid.uuid4().hex[:8]}",
                        "name": _gb_clean_game_name(full, groot),
                        "category": "exe",
                        "source": "scanner",
                        "exe_name": fl,
                        "exec_path": str(full),
                        "launch_cmd": "",
                        "match_patterns": [fl],
                        "auto_trigger": True,
                        "use_gamemode": True,
                        "play_count": 0,
                        "last_played": 0,
                    }
                    prev = grouped_exes.get(groot)
                    if prev is None or (sc, sz) > prev[:2]:
                        grouped_exes[groot] = (sc, sz, entry)

        for _, _, entry in grouped_exes.values():
            add_unique(entry)

        # 7. Sortir library agar rapi: Steam -> Minecraft -> Roblox -> EXE (berdasar nama)
        before_order = [g.get("id", "") for g in self.games]
        self.games.sort(key=lambda g: (_GB_CAT_ORDER.get(g.get("category", "exe"), 9), g.get("name", "").lower()))
        order_changed = [g.get("id", "") for g in self.games] != before_order

        if added > 0 or removed > 0 or order_changed:
            self._save_games()
        if added > 0 or removed > 0:
            self._log(f"Pemindaian akurat selesai: +{added} baru, -{removed} sampah (total {len(self.games)}).")
        return added, len(self.games)
'''


def main() -> int:
    if not DM_PATH.exists():
        print(f"File tidak ditemukan: {DM_PATH}")
        return 1

    txt = DM_PATH.read_text(encoding="utf-8")
    if "_GB_HARD_SKIP_RE" in txt:
        print("Patch smart scanner sudah terpasang sebelumnya di daemon.py.")
        return 0

    BAK_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(DM_PATH, BAK_DIR / "daemon.py.pre-smartscan")

    # 1. Sisipkan helper tepat sebelum definisi class pertama
    m_cls = re.search(r"^class\s+\w+", txt, re.MULTILINE)
    if not m_cls:
        print("Gagal menemukan titik class di daemon.py.")
        return 1
    txt = txt[: m_cls.start()] + HELPERS_CODE + "\n\n" + txt[m_cls.start() :]

    # 2. Tambah filter sampah pada auto-detect live .exe
    target_auto = (
        "                exe_low, raw_path = info\n"
        "                if exe_low in known_exes:\n"
    )
    repl_auto = (
        "                exe_low, raw_path = info\n"
        '                if _gb_is_junk_exe(raw_path, {x.lower() for x in self.config.get("ignored_exes", DEFAULT_IGNORED_EXES)}):\n'
        "                    continue\n"
        "                if exe_low in known_exes:\n"
    )
    if target_auto not in txt:
        print("Gagal menemukan blok auto_detect_any_exe di daemon.py.")
        return 1
    txt = txt.replace(target_auto, repl_auto, 1)

    # 3. Ganti badan scan_games_locked()
    start_marker = "    def scan_games_locked(self) -> tuple[int, int]:\n"
    end_marker = "\n    def launch_game_locked(self, gid: str) -> tuple[bool, str]:\n"
    i_start = txt.find(start_marker)
    i_end = txt.find(end_marker)
    if i_start == -1 or i_end == -1 or i_end <= i_start:
        print("Gagal menemukan batas fungsi scan_games_locked() di daemon.py.")
        return 1
    txt = txt[:i_start] + NEW_SCAN_METHOD + txt[i_end:]

    # Validasi sintaks Python sebelum menyimpan
    compile(txt, str(DM_PATH), "exec")
    DM_PATH.write_text(txt, encoding="utf-8")
    print("daemon.py berhasil dipatch & lolos validasi sintaks Python.")

    # 4. Naikkan pkgrel di PKGBUILD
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
