from pathlib import Path
import json
import re
import shutil

PKG_DIR = Path("/home/yuda/niri-gamemode-src")
DM_PATH = PKG_DIR / "daemon.py"
CTL_PATH = PKG_DIR / "game-booster-ctl"
PB_PATH = PKG_DIR / "PKGBUILD"
BAK_DIR = PKG_DIR / "_backup_lama"
CFG_PATH = Path.home() / ".config/game-booster/config.json"

HELPERS_CODE = r'''# --- Smart Accurate Scanner & Sorter (Home + Disk D: + /mnt/linuxdata) ---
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
    "niri-gamemode-src", "dosdevices", "steamworks shared",
}

_GB_NON_GAME_FOLDER_RE = re.compile(
    r"(?i)(?:^|[\s\-_])(?:save\s*data|savedata|mod\s*bahasa|patch\s*bahasa|z[\-\s]?launcher|polymc|prismlauncher|backup|backups)(?:$|[\s\-_\(\[])"
)

_GB_JUNK_PATH_PARTS = (
    "windows/system32", "windows/syswow64", "windows/winsxs",
    "programdata/", "package cache/", "_commonredist/", "/directx/",
    "/vcredist/", "/redist/", "/prerequisites/", "easyanticheat/",
    "battleye/", "crashreportclient/", "$recycle.bin/",
    "system volume information/", "/appdata/", "node_modules/",
    "/.cache/", "steamworks shared/",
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
    r"corel.*|testgame|edgeupdate.*|iscriptevaluator.*|polymc.*|prismlauncher.*|"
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
    "eossdk-win64-shipping.dll", "d3d8.dll", "d3d9.dll", "d3d11.dll", "nvapi64.dll",
    "d3dx9_26.dll", "d3dx9_34.dll", "d3dx9_42.dll", "d3dx9_43.dll",
    "xinput1_3.dll", "xinput1_4.dll", "vorbisfile.dll", "ogg.dll", "eax.dll",
    "bass.dll", "lime.ndll", "fna.dll", "monogame.framework.dll",
    "raylib.dll", "love.dll", "nw.dll",
}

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


def _gb_game_root(exe: Path) -> Path:
    parent = exe.parent
    pname = parent.name.lower()
    gpname = parent.parent.name.lower() if parent.parent else ""
    if pname in {"win64", "win32", "x64", "x86"} and gpname in {"binaries", "bin"}:
        return parent.parent.parent
    if pname in {"bin", "bin64", "bin32", "x64", "x86", "win64", "win32"} or pname.endswith(("_windows", "_win")):
        return parent.parent
    return parent


def _gb_clean_folder_name(name: str) -> str:
    cleaned = re.sub(r"(?i)[\-\._\s]*steamrip(\.com)?$", "", name).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned or name


def _gb_clean_game_name(exe: Path, root: Path) -> str:
    stem = exe.stem
    stem = re.sub(r"(?i)[_\-\s]*(win64|win32|x64|x86)[_\-\s]*shipping$", "", stem)
    stem = re.sub(r"(?i)[_\-\s]+(win64|win32|x64|x86)$", "", stem)
    cleaned = re.sub(r"[_\.]+", " ", stem).strip()
    if cleaned.lower() in {"game", "main", "client", "app", "start", "shipping", "play", "run", "binary"}:
        return _gb_clean_folder_name(root.name)
    return cleaned or _gb_clean_folder_name(root.name)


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


def _gb_find_best_exe(
    game_dir: Path,
    ignored: set[str],
    max_depth: int = 5,
    min_score: int = 1,
) -> Path | None:
    best: tuple[int, float, Path] | None = None
    base_depth = len(game_dir.parts)
    for cur_root, dirs, files in os.walk(game_dir, followlinks=False):
        root_low = cur_root.lower().replace("\\", "/")
        if any(s in root_low for s in _GB_JUNK_PATH_PARTS):
            dirs[:] = []
            continue
        cp = Path(cur_root)
        depth = len(cp.parts) - base_depth
        dirs[:] = [] if depth >= max_depth else [d for d in dirs if d.lower() not in _GB_SKIP_DIRS]
        files_low = {f.lower() for f in files}
        dirs_low = {d.lower() for d in dirs}
        for fname in files:
            if not fname.lower().endswith(".exe"):
                continue
            full = cp / fname
            if _gb_is_junk_exe(str(full), ignored):
                continue
            sc, sz = _gb_score_exe(full, files_low, dirs_low, game_dir)
            if sc < min_score:
                continue
            cand = (sc, sz, full)
            if best is None or cand[:2] > best[:2]:
                best = cand
    return best[2] if best else None
'''

NEW_SCAN_METHOD = r'''    def scan_games_locked(self) -> tuple[int, int]:
        t0 = time.monotonic()
        added = 0
        removed = 0
        ignored = {x.lower() for x in self.config.get("ignored_exes", DEFAULT_IGNORED_EXES)}
        steam_skip = ("proton ", "steam linux runtime", "steamworks common", "steamworks shared", "steam client")

        def norm_key(p: str) -> str:
            return os.path.normcase(os.path.abspath(p)).lower()

        # 1. Bersihkan entri non-game (dotnet/setup/runtime/Package Cache/Steamworks Shared/mod/save/launcher)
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
            self._log(f"Pembersihan: -{removed} entri non-game dibuang.")

        existing_ids = {g.get("id", "") for g in self.games}
        existing_keys = {
            (g.get("category", ""), g.get("exe_name", "").lower(), g.get("name", "").lower())
            for g in self.games
        }
        existing_names = {g.get("name", "").lower() for g in self.games}
        existing_paths = {
            norm_key(g["exec_path"])
            for g in self.games
            if g.get("exec_path")
        }

        def add_unique(game: dict[str, Any]) -> None:
            nonlocal added
            gid = game.get("id", "")
            key = (game["category"], game.get("exe_name", "").lower(), game["name"].lower())
            ep = game.get("exec_path", "")
            ep_norm = norm_key(ep) if ep else ""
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

        # 3. Minecraft (PolyMC / PrismLauncher Linux native)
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

        # 4. Steam (Linux Home + Disk D: steamapps/common tertarget)
        steamapps_dirs: dict[str, Path] = {}
        common_dirs: dict[str, Path] = {}

        def register_steamapps(sa: Path) -> None:
            if sa.is_dir():
                steamapps_dirs[norm_key(str(sa))] = sa
                cm = sa / "common"
                if cm.is_dir():
                    common_dirs[norm_key(str(cm))] = cm

        for root in (
            Path.home() / ".local/share/Steam",
            Path.home() / ".steam/steam",
            Path.home() / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
        ):
            sa = root / "steamapps"
            if sa.is_dir():
                register_steamapps(sa)
                vdf = read_text(sa / "libraryfolders.vdf")
                for m in re.finditer(r'"path"\s+"([^"]+)"', vdf):
                    register_steamapps(Path(m.group(1)) / "steamapps")

        for fixed_sa in (
            Path("/mnt/diskd/Program Files (x86)/Steam/steamapps"),
            Path("/mnt/diskd/Program Files/Steam/steamapps"),
            Path("/mnt/diskd/SteamLibrary/steamapps"),
            Path("/mnt/diskd/Steam/steamapps"),
        ):
            register_steamapps(fixed_sa)

        cfg_scan_dirs = [Path(os.path.expanduser(d)) for d in self.config.get("scan_dirs", [])]
        for p in cfg_scan_dirs:
            pl = str(p).rstrip("/").lower()
            if pl.endswith("/steamapps/common") and p.is_dir():
                common_dirs[norm_key(str(p))] = p
                register_steamapps(p.parent)
            elif pl.endswith("/steamapps") and p.is_dir():
                register_steamapps(p)

        seen_game_dirs: set[str] = set()

        # 4a. Steam dari appmanifest_*.acf
        for sa in steamapps_dirs.values():
            for acf in sorted(sa.glob("appmanifest_*.acf")):
                txt = read_text(acf)
                m_id = re.search(r'"appid"\s+"(\d+)"', txt)
                m_name = re.search(r'"name"\s+"([^"]+)"', txt)
                m_dir = re.search(r'"installdir"\s+"([^"]+)"', txt)
                if not (m_id and m_name):
                    continue
                appid, name = m_id.group(1), m_name.group(1).strip()
                dir_name = m_dir.group(1) if m_dir else name
                if any(s in name.lower() or s in dir_name.lower() for s in steam_skip):
                    continue
                install_dir = sa / "common" / dir_name
                exe_name = ""
                if install_dir.is_dir():
                    seen_game_dirs.add(norm_key(str(install_dir)))
                    best_exe = _gb_find_best_exe(install_dir, ignored, max_depth=5, min_score=1)
                    if best_exe is not None:
                        exe_name = best_exe.name.lower()
                patterns = [f"steamapps/common/{dir_name.lower()}"]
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

        # 4b. Subfolder langsung di steamapps/common (termasuk Disk D: tanpa .acf)
        for cm in common_dirs.values():
            try:
                children = sorted(os.scandir(cm), key=lambda e: e.name.lower())
            except OSError:
                continue
            for entry in children:
                if not entry.is_dir(follow_symlinks=False):
                    continue
                cname = entry.name
                if any(s in cname.lower() for s in steam_skip):
                    continue
                cpath = Path(entry.path)
                ckey = norm_key(str(cpath))
                if ckey in seen_game_dirs:
                    continue
                seen_game_dirs.add(ckey)
                best_exe = _gb_find_best_exe(cpath, ignored, max_depth=5, min_score=1)
                if best_exe is None:
                    self._log(f"Lewati Steam folder tanpa .exe valid: {cname}")
                    continue
                exe_low = best_exe.name.lower()
                patterns = [f"steamapps/common/{cname.lower()}"]
                if exe_low not in patterns:
                    patterns.append(exe_low)
                appid_str = ""
                for af in (cpath / "steam_appid.txt", best_exe.parent / "steam_appid.txt"):
                    if af.is_file():
                        raw_id = read_text(af).strip()
                        if raw_id.isdigit():
                            appid_str = raw_id
                            break
                gid = f"steam-d-{appid_str}" if appid_str else f"steam-dir-{uuid.uuid4().hex[:8]}"
                add_unique({
                    "id": gid,
                    "name": cname,
                    "category": "steam",
                    "source": "scanner",
                    "exe_name": exe_low,
                    "exec_path": str(best_exe),
                    "launch_cmd": "",
                    "match_patterns": patterns,
                    "auto_trigger": True,
                    "use_gamemode": True,
                    "play_count": 0,
                    "last_played": 0,
                })

        # 5a. Folder Games (1 subfolder game = 1 .exe terbaik, nama tampil bersih dari folder)
        games_roots: dict[str, Path] = {}
        for gdir in (Path("/mnt/diskd/Games"), Path("/mnt/linuxdata/Games"), Path.home() / "Games"):
            if gdir.is_dir():
                games_roots[norm_key(str(gdir))] = gdir
        for p in cfg_scan_dirs:
            if p.is_dir() and p.name.lower() == "games":
                games_roots[norm_key(str(p))] = p

        for groot_base in games_roots.values():
            try:
                children = sorted(os.scandir(groot_base), key=lambda e: e.name.lower())
            except OSError:
                continue
            for entry in children:
                if not entry.is_dir(follow_symlinks=False):
                    continue
                cname = entry.name
                if cname.startswith(".") or cname.lower() in _GB_SKIP_DIRS or _GB_NON_GAME_FOLDER_RE.search(cname):
                    continue
                cpath = Path(entry.path)
                ckey = norm_key(str(cpath))
                if ckey in seen_game_dirs:
                    continue
                seen_game_dirs.add(ckey)
                best_exe = _gb_find_best_exe(cpath, ignored, max_depth=5, min_score=25)
                if best_exe is None:
                    self._log(f"Lewati folder Games tanpa .exe valid: {cname}")
                    continue
                exe_low = best_exe.name.lower()
                add_unique({
                    "id": f"exe-{uuid.uuid4().hex[:8]}",
                    "name": _gb_clean_folder_name(cname),
                    "category": "exe",
                    "source": "scanner",
                    "exe_name": exe_low,
                    "exec_path": str(best_exe),
                    "launch_cmd": "",
                    "match_patterns": [exe_low],
                    "auto_trigger": True,
                    "use_gamemode": True,
                    "play_count": 0,
                    "last_played": 0,
                })

        # 5b. Folder tambahan (Downloads, .wine/drive_c, atau scan_dirs kustom — filter ketat skor >= 40)
        extra_roots: list[tuple[Path, int]] = []
        seen_roots: set[str] = set()
        blocked_broad = {
            norm_key("/"),
            norm_key("/mnt"),
            norm_key("/mnt/diskd"),
            norm_key(str(Path.home())),
        }

        def add_extra(p: Path, depth: int) -> None:
            if not p.is_dir():
                return
            k = norm_key(str(p))
            if k in blocked_broad or k in seen_roots or k in common_dirs or k in games_roots:
                return
            seen_roots.add(k)
            extra_roots.append((p, depth))

        add_extra(Path.home() / "Downloads", 4)
        add_extra(Path.home() / ".wine/drive_c", 4)
        for p in cfg_scan_dirs:
            pl = str(p).rstrip("/").lower()
            if not pl.endswith(("/steamapps/common", "/steamapps")):
                add_extra(p, 5)

        grouped_exes: dict[str, tuple[int, float, dict[str, Any]]] = {}

        for base, max_depth in extra_roots:
            base_depth = len(base.parts)
            is_downloads = base.name.lower() == "downloads"
            for root_str, dirs, files in os.walk(base, followlinks=False):
                root_low = root_str.lower().replace("\\", "/")
                if any(s in root_low for s in _GB_JUNK_PATH_PARTS):
                    dirs[:] = []
                    continue
                if norm_key(root_str) in seen_game_dirs:
                    dirs[:] = []
                    continue
                root_p = Path(root_str)
                depth = len(root_p.parts) - base_depth
                if depth >= max_depth:
                    dirs[:] = []
                else:
                    dirs[:] = [
                        d for d in dirs
                        if d.lower() not in _GB_SKIP_DIRS
                        and not d.startswith(".")
                        and not _GB_NON_GAME_FOLDER_RE.search(d)
                    ]

                files_low = {f.lower() for f in files}
                dirs_low = {d.lower() for d in dirs}

                for fname in files:
                    if not fname.lower().endswith(".exe"):
                        continue
                    full = root_p / fname
                    if _gb_is_junk_exe(str(full), ignored):
                        continue
                    groot = _gb_game_root(full)
                    sc, sz = _gb_score_exe(full, files_low, dirs_low, groot)
                    if sc < 40:
                        continue
                    group_key = norm_key(str(full)) if (is_downloads and root_p == base) else norm_key(str(groot))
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
                    prev = grouped_exes.get(group_key)
                    if prev is None or (sc, sz) > prev[:2]:
                        grouped_exes[group_key] = (sc, sz, entry)

        for _, _, entry in grouped_exes.values():
            add_unique(entry)

        # 6. Sortir rapi: Steam -> Minecraft -> Roblox -> EXE (terbaru dimainkan, lalu alfabet)
        before_order = [g.get("id", "") for g in self.games]
        self.games.sort(
            key=lambda g: (
                _GB_CAT_ORDER.get(g.get("category", "exe"), 9),
                -(g.get("last_played") or 0),
                g.get("name", "").lower(),
            )
        )
        order_changed = [g.get("id", "") for g in self.games] != before_order

        if added > 0 or removed > 0 or order_changed:
            self._save_games()

        elapsed = time.monotonic() - t0
        self._log(
            f"Pemindaian akurat selesai ({elapsed:.1f}s): +{added} baru, -{removed} sampah (total {len(self.games)})."
        )
        return added, len(self.games)
'''


def main() -> int:
    BAK_DIR.mkdir(parents=True, exist_ok=True)
    txt = DM_PATH.read_text(encoding="utf-8")
    shutil.copy2(DM_PATH, BAK_DIR / "daemon.py.pre-targeted")

    # 1. Perbarui blok helper (ganti jika sudah ada dari patch_smart_scan, atau sisipkan sebelum class pertama)
    m_old = re.search(r"# --- Smart Accurate Scanner & Sorter.*?(?=\nclass\s+\w+)", txt, re.DOTALL)
    if m_old:
        txt = txt[: m_old.start()] + HELPERS_CODE + "\n\n" + txt[m_old.end() :]
        print("Blok helper smart scanner diperbarui.")
    else:
        m_cls = re.search(r"^class\s+\w+", txt, re.MULTILINE)
        if not m_cls:
            print("Gagal menemukan titik class di daemon.py.")
            return 1
        txt = txt[: m_cls.start()] + HELPERS_CODE + "\n\n" + txt[m_cls.start() :]
        print("Blok helper smart scanner disisipkan.")

    # 2. Pastikan auto-detect live memfilter sampah .exe
    if "_gb_is_junk_exe(raw_path" not in txt:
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
        if target_auto in txt:
            txt = txt.replace(target_auto, repl_auto, 1)
            print("Filter sampah pada auto_detect_any_exe ditambahkan.")

    # 3. Ganti fungsi scan_games_locked()
    start_marker = "    def scan_games_locked(self) -> tuple[int, int]:\n"
    end_marker = "\n    def launch_game_locked(self, gid: str) -> tuple[bool, str]:\n"
    i_start = txt.find(start_marker)
    i_end = txt.find(end_marker)
    if i_start == -1 or i_end == -1 or i_end <= i_start:
        print("Gagal menemukan batas scan_games_locked() di daemon.py.")
        return 1
    txt = txt[:i_start] + NEW_SCAN_METHOD + txt[i_end:]

    # 4. Aktifkan scan otomatis setiap daemon startup
    txt_after, n_auto = re.subn(
        r"if\s+not\s+self\.games:\s*\n([ \t]+)self\.scan_games_locked\(\)",
        r"self.scan_games_locked()",
        txt,
        count=1,
    )
    if n_auto:
        txt = txt_after
        print("Auto-scan saat startup diaktifkan.")

    compile(txt, str(DM_PATH), "exec")
    DM_PATH.write_text(txt, encoding="utf-8")
    print("daemon.py berhasil dipatch & lolos cek sintaks.")

    # 5. Naikkan timeout socket game-booster-ctl ke 45 detik
    if CTL_PATH.exists():
        ctl_txt = CTL_PATH.read_text(encoding="utf-8")
        ctl_new, n_to = re.subn(r"\.settimeout\(\s*[\d.]+\s*\)", ".settimeout(45.0)", ctl_txt)
        if n_to:
            shutil.copy2(CTL_PATH, BAK_DIR / "game-booster-ctl.pre-targeted")
            CTL_PATH.write_text(ctl_new, encoding="utf-8")
            print(f"game-booster-ctl timeout dinaikkan ke 45s ({n_to} titik).")

    # 6. Perbarui scan_dirs di config.json
    if CFG_PATH.exists():
        shutil.copy2(CFG_PATH, CFG_PATH.with_suffix(".json.bak"))
        cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
        desired_dirs = [
            "/mnt/diskd/Games",
            "/mnt/diskd/Program Files (x86)/Steam/steamapps/common",
            str(Path.home() / "Games"),
            str(Path.home() / "Downloads"),
            str(Path.home() / ".wine/drive_c"),
        ]
        if Path("/mnt/linuxdata/Games").is_dir():
            desired_dirs.append("/mnt/linuxdata/Games")
        cfg["scan_dirs"] = desired_dirs
        cfg["auto_detect_any_exe"] = True
        cfg["auto_add_detected_exe"] = True
        CFG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("config.json scan_dirs diperbarui:", desired_dirs)

    # 7. Naikkan pkgrel di PKGBUILD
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
