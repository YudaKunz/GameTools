#!/usr/bin/env python3
"""
GameTools Daemon (CachyOS Linux + Niri Wayland + Intel i915 + ZRAM/HDD)
Ringan, Python stdlib murni (<15 MB RAM).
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


import copy
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

CONFIG_DIR = Path.home() / ".config" / "game-booster"
CONFIG_FILE = CONFIG_DIR / "config.json"
GAMES_FILE = CONFIG_DIR / "games.json"

RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/game-booster-{os.getuid()}")
SOCKET_PATH = RUNTIME_DIR / "game-booster.sock"
STATE_FILE = RUNTIME_DIR / "game-booster-state.json"

HELPER_PATH = Path("/usr/lib/game-booster/helper.py")
PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")

DEFAULT_IGNORED_EXES = [
    "explorer.exe", "services.exe", "winedevice.exe", "plugplay.exe",
    "rpcss.exe", "svchost.exe", "conhost.exe", "tabtip.exe",
    "winemenubuilder.exe", "rundll32.exe", "msiexec.exe", "start.exe",
    "wineboot.exe", "winecfg.exe", "regedit.exe", "regsvr32.exe",
    "control.exe", "cmd.exe", "powershell.exe", "taskmgr.exe",
    "notepad.exe", "unins000.exe", "unins001.exe", "setup.exe",
    "installer.exe", "dxsetup.exe", "vcredist_x64.exe", "vcredist_x86.exe",
    "vc_redist.x64.exe", "vc_redist.x86.exe", "steam.exe",
    "steamwebhelper.exe", "steamservice.exe", "gameoverlayui.exe",
    "crashhandler.exe", "crashreportclient.exe", "unitycrashhandler64.exe",
    "unitycrashhandler32.exe", "unrealcefsubprocess.exe", "epicgameslauncher.exe",
    "battle.net.exe", "ubisoftconnect.exe", "iscriptevaluator.exe",
    "winepath.exe", "winhlp32.exe", "hh.exe", "write.exe", "wordpad.exe",
    "dxdiag.exe", "winver.exe", "iexplore.exe", "7z.exe", "7za.exe",
    "dotnetfx.exe", "mono.exe", "gecko.exe", "easyanticheat_setup.exe",
    "battleye.exe", "edgeupdate.exe", "webview2setup.exe",
    "microsoftedgewebview2setup.exe", "patcher.exe", "updater.exe",
]

DEFAULT_BG_HOGS = [
    "firefox", "firefox-bin", "librewolf", "chromium", "chrome",
    "google-chrome", "brave", "vscodium", "codium", "code",
    "discord", "vesktop", "telegram-desktop", "gimp", "pinta",
    "synfigstudio", "soffice.bin", "thunderbird", "obsidian",
    "spotify", "qbittorrent", "tracker-miner-fs", "baloo_file",
]

DEFAULT_PROTECTED = [
    "niri", "inir", "quickshell", "qs", "pipewire", "pipewire-pulse",
    "wireplumber", "networkmanager", "tailscaled", "sshd", "dbus-daemon",
    "dbus-broker", "systemd", "xwayland", "polkit", "gamemoded",
    "sddm", "gdm", "greetd", "ly", "wineserver", "sober", "polymc",
    "prismlauncher", "steam", "gamescope", "mikrotik_autologin",
    "game-booster", "game-booster-ctl",
]

DEFAULT_CONFIG: dict[str, Any] = {
    "auto_mode_enabled": True,
    "auto_detect_any_exe": True,
    "auto_add_detected_exe": True,
    "exit_grace_sec": 8,
    "scan_interval_sec": 2.0,
    "power_profile_boost": True,
    "renice_bg_enabled": True,
    "boost_game_priority": True,
    "gpu_freq_boost": True,
    "drop_caches_on_game": True,
    "zram_tune_enabled": True,
    "niri_fullscreen_on_game": False,
    "notifications_enabled": True,
    "use_gamemoderun": True,
    "mesa_glthread": False,
    "bg_hog_names": DEFAULT_BG_HOGS,
    "protected_names": DEFAULT_PROTECTED,
    "ignored_exes": DEFAULT_IGNORED_EXES,
    "stop_user_services": [],
    "scan_dirs": [
        str(Path.home() / "Games"),
        str(Path.home() / "Downloads"),
        str(Path.home() / ".wine" / "drive_c"),
    ],
}

EXE_RE = re.compile(r"([A-Za-z0-9_.\- ()]+\.exe)\b", re.IGNORECASE)
WIN_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]")
MC_KEYWORDS = (
    "net.minecraft", "knotclient", "fabric-loader", "net.minecraftforge",
    "org.quiltmc", "optifine", "lwjgl", "minecraft.client",
)


def read_text(path: Path | str, default: str = "") -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return default


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def run_cmd(args: list[str], timeout: float = 4.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout, check=False
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def nice_exe_label(raw_name: str) -> str:
    base = re.split(r"[\\/]", raw_name)[-1]
    if base.lower().endswith(".exe"):
        base = base[:-4]
    base = base.replace("_", " ").replace("-", " ").strip()
    return base.title() if base.islower() else (base or raw_name)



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
    "niri-gamemode-src", "dosdevices", "steamworks shared",
}

_GB_NON_GAME_FOLDER_RE = re.compile(
    r"(?i)(?:^|[/\\\s\-_])(?:save\s*data|savedata|mod\s*bahasa|patch\s*bahasa|z[\-\s]?launcher|voice\s*editor|polymc|prismlauncher|backup|backups)(?:$|[/\\\s\-_\(\[])"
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
    r"unins\d*|uninst.*|uninstall.*|.*setup|setup.*|install.*|installer.*|scrcpy.*|ui32|vlauncher.*|luatools.*|"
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

_GB_CAT_ORDER = {"steam": 0, "minecraft": 1, "roblox": 2, "native": 3, "linux": 3, "exe": 4}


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




def _gb_read_desktop_entry(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    in_main = False
    try:
        for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("[") and line.endswith("]"):
                if line == "[Desktop Entry]":
                    in_main = True
                elif in_main:
                    break
                continue
            if in_main and "=" in line:
                k, v = line.split("=", 1)
                data[k.strip()] = v.strip()
    except OSError:
        pass
    return data


def _gb_discover_mc_instances(home: Path) -> list[tuple[str, str, Path]]:
    candidates = [
        ("polymc", "PolyMC", home / ".local/share/PolyMC"),
        ("polymc", "PolyMC", home / ".local/share/polymc"),
        ("flatpak run org.polymc.PolyMC", "PolyMC", home / ".var/app/org.polymc.PolyMC/data/PolyMC"),
        ("flatpak run org.polymc.PolyMC", "PolyMC", home / ".var/app/org.polymc.PolyMC/data/polymc"),
        ("prismlauncher", "Prism", home / ".local/share/PrismLauncher"),
        ("prismlauncher", "Prism", home / ".local/share/prismlauncher"),
        ("flatpak run org.prismlauncher.PrismLauncher", "Prism", home / ".var/app/org.prismlauncher.PrismLauncher/data/PrismLauncher"),
        ("flatpak run org.prismlauncher.PrismLauncher", "Prism", home / ".var/app/org.prismlauncher.PrismLauncher/data/prismlauncher"),
        ("polymc", "PolyMC", Path("/mnt/linuxdata/PolyMC")),
        ("polymc", "PolyMC", Path("/mnt/linuxdata/polymc")),
        ("prismlauncher", "Prism", Path("/mnt/linuxdata/PrismLauncher")),
    ]
    inst_dirs: list[tuple[str, str, Path]] = []
    seen_dirs: set[str] = set()

    for cmd_prefix, tag, base in candidates:
        if not base.is_dir():
            continue
        target_roots: list[Path] = [base / "instances"]
        for cname in ("polymc.cfg", "prismlauncher.cfg"):
            cpath = base / cname
            if cpath.is_file():
                try:
                    for line in cpath.read_text(encoding="utf-8", errors="ignore").splitlines():
                        if line.startswith("InstanceDir="):
                            raw_dir = line.split("=", 1)[1].strip()
                            if raw_dir:
                                p = Path(os.path.expanduser(raw_dir))
                                if not p.is_absolute():
                                    p = base / p
                                target_roots.insert(0, p)
                except OSError:
                    pass
        for ir in target_roots:
            if not ir.is_dir():
                continue
            key = os.path.normcase(os.path.abspath(str(ir))).lower()
            if key in seen_dirs:
                continue
            seen_dirs.add(key)
            inst_dirs.append((cmd_prefix, tag, ir))
    return inst_dirs


def _gb_scan_linux_desktop_games(home: Path) -> list[dict[str, Any]]:
    desktop_dirs = [
        home / ".local/share/applications",
        home / ".local/share/flatpak/exports/share/applications",
        Path("/var/lib/flatpak/exports/share/applications"),
        Path("/usr/share/applications"),
    ]
    skip_ids = {
        "game-booster", "niri-gamemode", "luatools", "steam", "com.valvesoftware.steam", "net.lutris.lutris",
        "com.heroicgameslauncher.hgl", "com.usebottles.bottles",
        "org.polymc.polymc", "org.prismlauncher.prismlauncher",
        "polymc", "prismlauncher", "org.vinegarhq.sober",
    }
    generic_bins = {
        "env", "sh", "bash", "fish", "zsh", "flatpak", "python", "python3",
        "java", "wine", "wine64", "gamemoderun", "mangohud", "steam", "xdg-open",
    }
    found: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for ddir in desktop_dirs:
        if not ddir.is_dir():
            continue
        for df in sorted(ddir.glob("*.desktop")):
            stem_low = df.stem.lower()
            if stem_low in skip_ids or stem_low in seen_ids:
                continue
            entry = _gb_read_desktop_entry(df)
            if not entry or entry.get("Type", "") != "Application":
                continue
            if entry.get("NoDisplay", "").lower() == "true" or entry.get("Hidden", "").lower() == "true":
                continue
            cats = {c.strip().lower() for c in entry.get("Categories", "").split(";") if c.strip()}
            if "game" not in cats:
                continue
            name = entry.get("Name", "").strip()
            exec_raw = entry.get("Exec", "").strip()
            if not name or not exec_raw:
                continue
            if "steam://rungameid/" in exec_raw.lower():
                continue
            if any(k in name.lower() for k in ("game booster", "niri gamemode", "luatools", "polymc", "prismlauncher", "sober")):
                continue

            exec_clean = re.sub(r"\s+%[fFuUdDnNickvm]", "", exec_raw).strip()
            patterns: list[str] = []
            try:
                toks = shlex.split(exec_clean)
            except ValueError:
                toks = exec_clean.split()

            if "flatpak" in exec_clean and "run" in toks:
                ri = toks.index("run")
                for tok in toks[ri + 1:]:
                    if not tok.startswith("-"):
                        patterns.append(tok.lower())
                        patterns.append(tok.rsplit(".", 1)[-1].lower())
                        break
            else:
                for tok in toks:
                    if ("=" in tok and not tok.startswith("/")) or tok.startswith("-"):
                        continue
                    base = Path(tok).name.lower()
                    if base and base not in generic_bins and len(base) >= 3:
                        patterns.append(base)
                        break

            if not patterns:
                patterns = [stem_low.rsplit(".", 1)[-1]]

            dedup_pat: list[str] = []
            for p in patterns:
                if p and p not in dedup_pat:
                    dedup_pat.append(p)

            slug = re.sub(r"[^a-z0-9]+", "-", stem_low).strip("-")[:32]
            seen_ids.add(stem_low)
            found.append({
                "id": f"linux-{slug}",
                "name": name,
                "category": "native",
                "source": "scanner",
                "exe_name": "",
                "exec_path": str(df),
                "launch_cmd": exec_clean,
                "match_patterns": dedup_pat,
                "auto_trigger": True,
                "use_gamemode": True,
                "play_count": 0,
                "last_played": 0,
            })
    return found


def _gb_scan_linux_native_bins(home: Path) -> list[dict[str, Any]]:
    roots = [home / "Games", Path("/mnt/linuxdata/Games"), Path("/mnt/linuxdata")]
    skip_dirs = {
        ".cache", ".git", "node_modules", "__pycache__", "lost+found",
        "polymc", "prismlauncher", "steamapps", "compatdata", "shadercache",
    }
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for base in roots:
        if not base.is_dir():
            continue
        base_depth = len(base.parts)
        for root_str, dirs, files in os.walk(base, followlinks=False):
            rp = Path(root_str)
            depth = len(rp.parts) - base_depth
            max_d = 2 if base == Path("/mnt/linuxdata") else 3
            dirs[:] = [] if depth >= max_d else [d for d in dirs if d.lower() not in skip_dirs and not d.startswith(".")]
            for fn in files:
                fl = fn.lower()
                if not fl.endswith((".appimage", ".x86_64")):
                    continue
                if any(s in fl for s in ("polymc", "prism", "corel", "vscodium", "blender", "obs", "krita", "gimp")):
                    continue
                full = rp / fn
                key = os.path.normcase(os.path.abspath(str(full))).lower()
                if key in seen:
                    continue
                seen.add(key)
                nice = re.sub(r"(?i)(\.appimage|\.x86_64)$", "", fn)
                nice = re.sub(r"[_\.]+", " ", nice).strip()
                found.append({
                    "id": f"linuxbin-{uuid.uuid4().hex[:8]}",
                    "name": nice or fn,
                    "category": "native",
                    "source": "scanner",
                    "exe_name": "",
                    "exec_path": str(full),
                    "launch_cmd": shlex.quote(str(full)),
                    "match_patterns": [fl],
                    "auto_trigger": True,
                    "use_gamemode": True,
                    "play_count": 0,
                    "last_played": 0,
                })
    return found


class HardwareMonitor:
    def __init__(self) -> None:
        self._prev_cpu_total = 0
        self._prev_cpu_idle = 0
        self._prev_cpu_iowait = 0
        self._prev_rc6_ms: int | None = None
        self._prev_rc6_ts: float = 0.0
        self.gpu_dir: Path | None = self._find_intel_gpu()
        self.temp_path: Path | None = self._find_cpu_temp()

    def _find_intel_gpu(self) -> Path | None:
        drm = Path("/sys/class/drm")
        if not drm.exists():
            return None
        for card in sorted(drm.glob("card[0-9]*")):
            if "-" in card.name:
                continue
            vendor = read_text(card / "device" / "vendor").lower()
            if vendor == "0x8086":
                return card
        for card in sorted(drm.glob("card[0-9]*")):
            if (card / "gt_cur_freq_mhz").exists() or (card / "gt/gt0/rps_cur_freq_mhz").exists():
                return card
        return None

    def _find_cpu_temp(self) -> Path | None:
        hwmon_root = Path("/sys/class/hwmon")
        preferred: Path | None = None
        if hwmon_root.exists():
            for hw in sorted(hwmon_root.glob("hwmon*")):
                name = read_text(hw / "name").lower()
                if name in ("coretemp", "k10temp", "zenpower"):
                    for inp in sorted(hw.glob("temp*_input")):
                        label = read_text(inp.with_name(inp.name.replace("_input", "_label"))).lower()
                        if "package" in label or "tctl" in label:
                            return inp
                        if preferred is None:
                            preferred = inp
        if preferred is not None:
            return preferred
        tz_root = Path("/sys/class/thermal")
        if tz_root.exists():
            for tz in sorted(tz_root.glob("thermal_zone*")):
                t = read_text(tz / "type").lower()
                if t in ("x86_pkg_temp", "cpu-thermal", "acpitz"):
                    return tz / "temp"
            for tz in sorted(tz_root.glob("thermal_zone*")):
                if (tz / "temp").exists():
                    return tz / "temp"
        return None

    def _read_gpu_freq(self, *rel_names: str) -> int:
        if self.gpu_dir is None:
            return 0
        for rel in rel_names:
            val = read_text(self.gpu_dir / rel)
            if val.isdigit():
                return int(val)
        return 0

    def sample(self, power_profile: str, has_zram: bool) -> dict[str, Any]:
        cpu_pct = 0.0
        iowait_pct = 0.0
        stat_lines = read_text("/proc/stat").splitlines()
        if stat_lines:
            parts = stat_lines[0].split()
            if parts[0] == "cpu" and len(parts) >= 8:
                vals = [int(x) for x in parts[1:9]]
                idle = vals[3] + vals[4]
                iowait = vals[4]
                total = sum(vals)
                if self._prev_cpu_total > 0 and total > self._prev_cpu_total:
                    dt = total - self._prev_cpu_total
                    di = idle - self._prev_cpu_idle
                    dw = iowait - self._prev_cpu_iowait
                    cpu_pct = max(0.0, min(100.0, 100.0 * (dt - di) / dt))
                    iowait_pct = max(0.0, min(100.0, 100.0 * dw / dt))
                self._prev_cpu_total = total
                self._prev_cpu_idle = idle
                self._prev_cpu_iowait = iowait

        freqs: list[float] = []
        for f in sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*/cpufreq/scaling_cur_freq")):
            txt = read_text(f)
            if txt.isdigit():
                freqs.append(int(txt) / 1000.0)
        cpu_mhz = int(round(sum(freqs) / len(freqs))) if freqs else 0
        if cpu_mhz == 0:
            cpuinfo = read_text("/proc/cpuinfo")
            found = [float(m) for m in re.findall(r"cpu MHz\s*:\s*([0-9.]+)", cpuinfo)]
            if found:
                cpu_mhz = int(round(sum(found) / len(found)))

        cpu_temp = 0.0
        if self.temp_path is not None:
            t_txt = read_text(self.temp_path)
            if t_txt.lstrip("-").isdigit():
                cpu_temp = round(int(t_txt) / 1000.0, 1)

        mem: dict[str, int] = {}
        for line in read_text("/proc/meminfo").splitlines():
            kv = line.split(":")
            if len(kv) == 2:
                num = kv[1].strip().split()[0]
                if num.isdigit():
                    mem[kv[0]] = int(num)
        ram_total_kb = mem.get("MemTotal", 1)
        ram_avail_kb = mem.get("MemAvailable", mem.get("MemFree", 0))
        ram_used_kb = max(0, ram_total_kb - ram_avail_kb)
        swap_total_kb = mem.get("SwapTotal", 0)
        swap_used_kb = max(0, swap_total_kb - mem.get("SwapFree", 0))

        gpu_cur = self._read_gpu_freq(
            "gt_act_freq_mhz", "gt/gt0/rps_act_freq_mhz",
            "gt_cur_freq_mhz", "gt/gt0/rps_cur_freq_mhz",
        )
        gpu_max = self._read_gpu_freq(
            "gt_RP0_freq_mhz", "gt/gt0/rps_RP0_freq_mhz",
            "gt_max_freq_mhz", "gt/gt0/rps_max_freq_mhz",
        )
        gpu_pct = 0.0
        gpu_mode = "na"
        if self.gpu_dir is not None:
            rc6_path = self.gpu_dir / "power" / "rc6_residency_ms"
            if not rc6_path.exists():
                rc6_path = self.gpu_dir / "gt" / "gt0" / "rc6_residency_ms"
            rc6_txt = read_text(rc6_path)
            now = time.monotonic()
            if rc6_txt.isdigit():
                rc6_ms = int(rc6_txt)
                if self._prev_rc6_ms is not None and now > self._prev_rc6_ts:
                    wall_ms = (now - self._prev_rc6_ts) * 1000.0
                    d_rc6 = max(0, rc6_ms - self._prev_rc6_ms)
                    gpu_pct = max(0.0, min(100.0, 100.0 * (1.0 - (d_rc6 / wall_ms))))
                    gpu_mode = "rc6"
                self._prev_rc6_ms = rc6_ms
                self._prev_rc6_ts = now
            elif gpu_max > 0:
                gpu_pct = max(0.0, min(100.0, 100.0 * gpu_cur / gpu_max))
                gpu_mode = "clk"

        return {
            "cpu_pct": round(cpu_pct, 1),
            "iowait_pct": round(iowait_pct, 1),
            "cpu_mhz": cpu_mhz,
            "cpu_temp": cpu_temp,
            "ram_used_gb": round(ram_used_kb / 1048576.0, 2),
            "ram_total_gb": round(ram_total_kb / 1048576.0, 2),
            "ram_pct": round(100.0 * ram_used_kb / max(1, ram_total_kb), 1),
            "swap_used_gb": round(swap_used_kb / 1048576.0, 2),
            "swap_total_gb": round(swap_total_kb / 1048576.0, 2),
            "gpu_pct": round(gpu_pct, 1),
            "gpu_mode": gpu_mode,
            "gpu_cur_mhz": gpu_cur,
            "gpu_max_mhz": gpu_max,
            "power_profile": power_profile,
            "has_zram": has_zram,
        }


class GameBoosterDaemon:
    def __init__(self) -> None:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)

        self.lock = threading.RLock()
        self.stop_event = threading.Event()

        self.config: dict[str, Any] = self._load_config()
        self.games: list[dict[str, Any]] = self._load_games()
        self.games_version = 1

        self.monitor = HardwareMonitor()
        self.power_profiles_available = self._detect_power_profiles()
        self._cached_pp = "balanced"
        self._cached_pp_ts = 0.0
        self.has_zram = self._detect_zram()
        self.gamemoded_ok = shutil.which("gamemoded") is not None and shutil.which("gamemoderun") is not None
        self.helper_ok = self._check_helper()

        self.mode = "idle"
        self.auto_active = False
        self.active_game_id: str | None = None
        self.running_games: list[dict[str, Any]] = []
        self.last_game_seen_ts = 0.0
        self.last_actions: list[str] = []

        self.saved_state: dict[str, Any] = {
            "power_profile": None,
            "orig_swappiness": None,
            "orig_page_cluster": None,
            "reniced_pids": {},
            "boosted_game_pids": {},
            "ioniced_pids": [],
            "stopped_services": [],
            "gpu_boosted": False,
            "zram_tuned": False,
            "freed_cache_mb": 0.0,
        }
        self._restore_crash_state()

        self.metrics: dict[str, Any] = self.monitor.sample(self._get_power_profile(), self.has_zram)
        self._log("GameTools daemon siap. Deep Boost Helper: " + (_tr("ACTIVE") if self.helper_ok else _tr("inactive (safe mode)")))

    def _log(self, msg: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        line = f"[{stamp}] {msg}"
        with self.lock:
            self.last_actions.append(line)
            if len(self.last_actions) > 25:
                self.last_actions = self.last_actions[-25:]
        print(line, flush=True)

    def _load_config(self) -> dict[str, Any]:
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        if CONFIG_FILE.exists():
            try:
                loaded = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    cfg.update(loaded)
            except (OSError, json.JSONDecodeError):
                pass
        write_json_atomic(CONFIG_FILE, cfg)
        return cfg

    def _save_config(self) -> None:
        write_json_atomic(CONFIG_FILE, self.config)

    def _load_games(self) -> list[dict[str, Any]]:
        if GAMES_FILE.exists():
            try:
                data = json.loads(GAMES_FILE.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return data
            except (OSError, json.JSONDecodeError):
                pass
        return []

    def _save_games(self) -> None:
        write_json_atomic(GAMES_FILE, self.games)
        self.games_version += 1

    def _save_state_file(self) -> None:
        write_json_atomic(STATE_FILE, self.saved_state)

    def _restore_crash_state(self) -> None:
        if STATE_FILE.exists():
            try:
                old = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                if isinstance(old, dict):
                    self.saved_state.update(old)
                    self._log(_tr("Restoring previous session state (safe rollback)..."))
                    self._rollback_locked()
            except (OSError, json.JSONDecodeError):
                STATE_FILE.unlink(missing_ok=True)

    def _detect_power_profiles(self) -> list[str]:
        if shutil.which("powerprofilesctl") is None:
            return []
        rc, out, _ = run_cmd(["powerprofilesctl", "list"])
        if rc != 0:
            return []
        found: list[str] = []
        for p in ("performance", "balanced", "power-saver"):
            if re.search(rf"\b{re.escape(p)}\s*:", out):
                found.append(p)
        return found

    def _get_power_profile(self, force: bool = False) -> str:
        if not self.power_profiles_available:
            return "n/a"
        now = time.monotonic()
        if not force and (now - self._cached_pp_ts) < 30.0:
            return self._cached_pp
        rc, out, _ = run_cmd(["powerprofilesctl", "get"])
        self._cached_pp = out.strip() if rc == 0 and out.strip() else "balanced"
        self._cached_pp_ts = now
        return self._cached_pp

    def _detect_zram(self) -> bool:
        return "zram" in read_text("/proc/swaps").lower()

    def _check_helper(self) -> bool:
        if os.geteuid() == 0:
            return True
        if not HELPER_PATH.exists():
            return False
        rc, out, _ = run_cmd(["sudo", "-n", str(HELPER_PATH), "ping"], timeout=2.0)
        return rc == 0 and "ok" in out.lower()

    def _call_helper(self, *args: str) -> bool:
        if os.geteuid() == 0:
            cmd = [str(HELPER_PATH), *args]
        else:
            if not self.helper_ok:
                return False
            cmd = ["sudo", "-n", str(HELPER_PATH), *args]
        rc, _, _ = run_cmd(cmd, timeout=4.0)
        return rc == 0

    def _notify(self, title: str, body: str) -> None:
        if not self.config.get("notifications_enabled", True):
            return
        if shutil.which("notify-send"):
            subprocess.Popen(
                ["notify-send", "-a", "GameTools", "-i", "game-booster", title, body],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

    def _iter_processes(self) -> list[dict[str, Any]]:
        procs: list[dict[str, Any]] = []
        my_pid = os.getpid()
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            if pid == my_pid:
                continue
            try:
                raw_cmd = (entry / "cmdline").read_bytes()
                if not raw_cmd:
                    continue
                argv = [a.decode("utf-8", errors="ignore") for a in raw_cmd.split(b"\x00") if a]
                if not argv:
                    continue
                comm = read_text(entry / "comm")
                statm = read_text(entry / "statm").split()
                rss_mb = (int(statm[1]) * PAGE_SIZE / 1048576.0) if len(statm) >= 2 and statm[1].isdigit() else 0.0
                procs.append({
                    "pid": pid,
                    "comm": comm,
                    "comm_l": comm.lower(),
                    "argv": argv,
                    "cmd": " ".join(argv),
                    "cmd_l": " ".join(argv).lower(),
                    "rss_mb": rss_mb,
                })
            except OSError:
                continue
        return procs

    def _is_wine_or_proton_proc(self, proc: dict[str, Any]) -> bool:
        cmd_l = proc["cmd_l"]
        argv0_l = proc["argv"][0].lower()
        if WIN_PATH_RE.match(proc["argv"][0]):
            return True
        if any(k in argv0_l for k in ("wine", "proton", "umu-run")):
            return True
        try:
            exe_link = os.readlink(f"/proc/{proc['pid']}/exe").lower()
            if "wine" in exe_link or "proton" in exe_link:
                return True
        except OSError:
            pass
        if proc["comm_l"].endswith(".exe"):
            return True
        if "wineprefix" in cmd_l or "steamapps/compatdata" in cmd_l:
            return True
        return False

    def _extract_exe_info(self, proc: dict[str, Any]) -> tuple[str, str] | None:
        ignored = {x.lower() for x in self.config.get("ignored_exes", DEFAULT_IGNORED_EXES)}
        candidates: list[str] = [arg for arg in proc["argv"] if ".exe" in arg.lower()]
        if not candidates and proc["comm_l"].endswith(".exe"):
            candidates.append(proc["comm"])
        if not candidates or not self._is_wine_or_proton_proc(proc):
            return None

        for cand in candidates:
            match = EXE_RE.search(cand)
            if not match:
                continue
            exe_name = re.split(r"[\\/]", match.group(1))[-1].lower()
            if exe_name in ignored:
                continue
            if exe_name.startswith(("unins", "vcredist", "vc_redist", "crashhandler")):
                continue
            return exe_name, cand
        return None

    def _detect_running_games(self, procs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        detected_by_id: dict[str, dict[str, Any]] = {}
        changed_library = False

        # Pisahkan deteksi Minecraft agar hanya instance yang cocok yang tampil RUNNING
        mc_games = [g for g in self.games if g.get("category") == "minecraft"]
        mc_procs = [
            p for p in procs
            if p["comm_l"] == "java" and any(k in p["cmd_l"] for k in MC_KEYWORDS)
        ]

        for game in self.games:
            gid = game["id"]
            patterns = [p.lower() for p in game.get("match_patterns", []) if p.strip()]
            exe_name = game.get("exe_name", "").lower().strip()
            cat = game.get("category", "custom")

            if cat == "minecraft":
                continue

            for p in procs:
                matched = False
                if exe_name and (exe_name in p["cmd_l"] or exe_name[:15] == p["comm_l"]):
                    matched = True
                elif cat == "roblox":
                    if "org.vinegarhq.sober" in p["cmd_l"] or p["comm_l"] == "sober":
                        matched = True
                elif patterns:
                    if any(pat in p["cmd_l"] or pat == p["comm_l"] for pat in patterns):
                        matched = True

                if matched:
                    entry = detected_by_id.setdefault(gid, {
                        "id": gid,
                        "name": game["name"],
                        "category": cat,
                        "auto_trigger": game.get("auto_trigger", True),
                        "pids": [],
                        "rss_mb": 0.0,
                    })
                    entry["pids"].append(p["pid"])
                    entry["rss_mb"] = round(entry["rss_mb"] + p["rss_mb"], 1)

        # Cocokkan proses Minecraft ke instance spesifik terlebih dahulu
        if mc_procs and mc_games:
            for p in mc_procs:
                matched_mc = None
                for g in mc_games:
                    ep = (g.get("exec_path") or "").strip()
                    folder_key = Path(ep).name.lower() if ep else ""
                    title_key = g["name"].lower().replace("minecraft — ", "").strip()
                    if (folder_key and folder_key in p["cmd_l"]) or (title_key and len(title_key) > 2 and title_key in p["cmd_l"]):
                        matched_mc = g
                        break
                target_mc = matched_mc or mc_games[0]
                gid = target_mc["id"]
                entry = detected_by_id.setdefault(gid, {
                    "id": gid,
                    "name": target_mc["name"],
                    "category": "minecraft",
                    "auto_trigger": target_mc.get("auto_trigger", True),
                    "pids": [],
                    "rss_mb": 0.0,
                })
                entry["pids"].append(p["pid"])
                entry["rss_mb"] = round(entry["rss_mb"] + p["rss_mb"], 1)

        # Auto-detect SEMUA game .exe (Wine / Proton / Lutris / Heroic)
        if self.config.get("auto_detect_any_exe", True):
            known_exes = {g.get("exe_name", "").lower() for g in self.games if g.get("exe_name")}
            for p in procs:
                info = self._extract_exe_info(p)
                if info is None:
                    continue
                exe_low, raw_path = info
                if _gb_is_junk_exe(raw_path, {x.lower() for x in self.config.get("ignored_exes", DEFAULT_IGNORED_EXES)}):
                    continue
                if exe_low in known_exes:
                    continue
                nice_name = nice_exe_label(raw_path)
                if self.config.get("auto_add_detected_exe", True):
                    new_game = {
                        "id": f"auto-{uuid.uuid4().hex[:8]}",
                        "name": nice_name,
                        "category": "exe",
                        "source": "auto_exe",
                        "exe_name": exe_low,
                        "exec_path": raw_path if Path(raw_path).exists() else "",
                        "launch_cmd": "",
                        "match_patterns": [exe_low],
                        "auto_trigger": True,
                        "use_gamemode": True,
                        "play_count": 1,
                        "last_played": int(time.time()),
                    }
                    self.games.append(new_game)
                    known_exes.add(exe_low)
                    changed_library = True
                    gid = new_game["id"]
                    self._log(_trf("Auto-sorted new .exe game: {nice_name} ({exe_low})", nice_name=nice_name, exe_low=exe_low))
                else:
                    gid = f"ephemeral-{exe_low}"

                entry = detected_by_id.setdefault(gid, {
                    "id": gid,
                    "name": nice_name,
                    "category": "exe",
                    "auto_trigger": True,
                    "pids": [],
                    "rss_mb": 0.0,
                })
                entry["pids"].append(p["pid"])
                entry["rss_mb"] = round(entry["rss_mb"] + p["rss_mb"], 1)

        if changed_library:
            self._save_games()

        return list(detected_by_id.values())

    def _get_free_mem_mb(self) -> float:
        for line in read_text("/proc/meminfo").splitlines():
            if line.startswith("MemAvailable:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    return int(parts[1]) / 1024.0
        return 0.0

    def _is_protected(self, proc: dict[str, Any], game_pids: set[int]) -> bool:
        if proc["pid"] in game_pids or proc["pid"] <= 2:
            return True
        prot = {x.lower() for x in self.config.get("protected_names", DEFAULT_PROTECTED)}
        if proc["comm_l"] in prot:
            return True
        for name in prot:
            if name in ("inir", "quickshell", "mikrotik_autologin", "game-booster") and name in proc["cmd_l"]:
                return True
        return False

    def _set_power_profile(self, target: str) -> None:
        self._cached_pp_ts = 0.0
        if not self.power_profiles_available:
            if self.helper_ok:
                gov = "performance" if target == "performance" else ("powersave" if target == "power-saver" else "schedutil")
                self._call_helper("cpu-governor", gov)
            return
        if target in self.power_profiles_available:
            run_cmd(["powerprofilesctl", "set", target])
        elif target == "performance" and "balanced" in self.power_profiles_available:
            run_cmd(["powerprofilesctl", "set", "balanced"])
            if self.helper_ok:
                self._call_helper("cpu-governor", "performance")

    def _apply_game_boost(self, game_pids: set[int], procs: list[dict[str, Any]]) -> None:
        if self.saved_state["power_profile"] is None:
            self.saved_state["power_profile"] = self._get_power_profile()
        if self.config.get("power_profile_boost", True):
            self._set_power_profile("performance")
            self._log(_tr("Power profile -> performance (CPU burst ready)"))

        if self.config.get("drop_caches_on_game", True) and self.helper_ok and self.saved_state["freed_cache_mb"] == 0.0:
            before = self._get_free_mem_mb()
            if self._call_helper("drop-caches"):
                time.sleep(0.15)
                after = self._get_free_mem_mb()
                freed = max(0.0, round(after - before, 1))
                self.saved_state["freed_cache_mb"] = freed
                self._log(_trf("HDD page cache cleared (+{freed} MB RAM freed)", freed=freed))

        if self.config.get("zram_tune_enabled", True) and self.has_zram and self.helper_ok and not self.saved_state["zram_tuned"]:
            orig_sw = read_text("/proc/sys/vm/swappiness", "60")
            orig_pc = read_text("/proc/sys/vm/page-cluster", "0")
            if self._call_helper("zram-tune", "on"):
                self.saved_state["orig_swappiness"] = orig_sw
                self.saved_state["orig_page_cluster"] = orig_pc
                self.saved_state["zram_tuned"] = True
                self._log("ZRAM dioptimalkan (swappiness=150, page-cluster=0)")

        if self.config.get("gpu_freq_boost", True) and self.helper_ok and not self.saved_state["gpu_boosted"]:
            if self._call_helper("gpu-boost", "on"):
                self.saved_state["gpu_boosted"] = True
                self._log(_tr("Intel i915 GPU clock floor raised to gaming mode"))

        for svc in self.config.get("stop_user_services", []):
            svc = svc.strip()
            if not svc or svc in self.saved_state["stopped_services"]:
                continue
            rc, out, _ = run_cmd(["systemctl", "--user", "is-active", svc])
            if rc == 0 and out == "active":
                run_cmd(["systemctl", "--user", "stop", svc])
                self.saved_state["stopped_services"].append(svc)
                self._log(f"Service dihentikan sementara: {svc}")

        self._tune_processes_for_game(procs, game_pids)

        if self.config.get("niri_fullscreen_on_game", False) and shutil.which("niri"):
            run_cmd(["niri", "msg", "action", "fullscreen-window"])

        self._save_state_file()

    def _tune_processes_for_game(self, procs: list[dict[str, Any]], game_pids: set[int]) -> None:
        hogs = {x.lower() for x in self.config.get("bg_hog_names", DEFAULT_BG_HOGS)}
        can_renice_back = self.helper_ok or os.geteuid() == 0

        if self.config.get("renice_bg_enabled", True) and can_renice_back:
            for p in procs:
                pid = p["pid"]
                if self._is_protected(p, game_pids):
                    continue
                is_hog = p["comm_l"] in hogs or any(h in p["comm_l"] for h in ("firefox", "chromium", "discord", "codium", "vesktop"))
                if is_hog and str(pid) not in self.saved_state["reniced_pids"]:
                    try:
                        orig = os.getpriority(os.PRIO_PROCESS, pid)
                    except OSError:
                        continue
                    if orig < 12 and self._call_helper("renice", str(pid), "12"):
                        self.saved_state["reniced_pids"][str(pid)] = orig
                        if self._call_helper("ionice", str(pid), "3", "0"):
                            if pid not in self.saved_state["ioniced_pids"]:
                                self.saved_state["ioniced_pids"].append(pid)

        if self.config.get("boost_game_priority", True) and can_renice_back:
            for pid in game_pids:
                if str(pid) not in self.saved_state["boosted_game_pids"]:
                    try:
                        orig = os.getpriority(os.PRIO_PROCESS, pid)
                    except OSError:
                        continue
                    if self._call_helper("renice", str(pid), "-5"):
                        self.saved_state["boosted_game_pids"][str(pid)] = orig
                    if self._call_helper("ionice", str(pid), "2", "0"):
                        if pid not in self.saved_state["ioniced_pids"]:
                            self.saved_state["ioniced_pids"].append(pid)

    def _rollback_locked(self) -> None:
        for pid_str, orig_nice in list(self.saved_state["reniced_pids"].items()):
            pid = int(pid_str)
            if Path(f"/proc/{pid}").exists():
                self._call_helper("renice", str(pid), str(orig_nice))
        self.saved_state["reniced_pids"].clear()

        for pid_str, orig_nice in list(self.saved_state["boosted_game_pids"].items()):
            pid = int(pid_str)
            if Path(f"/proc/{pid}").exists():
                self._call_helper("renice", str(pid), str(orig_nice))
        self.saved_state["boosted_game_pids"].clear()

        for pid in list(self.saved_state["ioniced_pids"]):
            if Path(f"/proc/{pid}").exists():
                self._call_helper("ionice", str(pid), "2", "4")
        self.saved_state["ioniced_pids"].clear()

        if self.saved_state["gpu_boosted"]:
            self._call_helper("gpu-boost", "off")
            self.saved_state["gpu_boosted"] = False

        if self.saved_state["zram_tuned"]:
            sw = str(self.saved_state["orig_swappiness"] or "60")
            pc = str(self.saved_state["orig_page_cluster"] or "0")
            self._call_helper("zram-tune", "off", sw, pc)
            self.saved_state["zram_tuned"] = False
            self.saved_state["orig_swappiness"] = None
            self.saved_state["orig_page_cluster"] = None

        for svc in list(self.saved_state["stopped_services"]):
            run_cmd(["systemctl", "--user", "start", svc])
        self.saved_state["stopped_services"].clear()

        if self.saved_state["power_profile"] is not None:
            orig_pp = self.saved_state["power_profile"]
            if orig_pp != "n/a":
                self._set_power_profile(orig_pp)
            self.saved_state["power_profile"] = None

        self.saved_state["freed_cache_mb"] = 0.0
        STATE_FILE.unlink(missing_ok=True)

    def set_mode_locked(self, target_mode: str, manual: bool = False, reason: str = "") -> None:
        if target_mode == self.mode and not manual:
            return
        prev = self.mode

        if prev == "game" and target_mode != "game":
            self._rollback_locked()
            self._log(_tr("Game Mode rollback complete — system back to normal."))

        if target_mode == "game":
            procs = self._iter_processes()
            game_pids = {pid for g in self.running_games for pid in g["pids"]}
            self.mode = "game"
            self.auto_active = not manual
            self._apply_game_boost(game_pids, procs)
            msg = _trf("Game Mode ACTIVE ({reason})", reason=reason) if reason else _tr("Game Mode ACTIVE")
            self._notify(_tr("GameTools Active"), msg)
        elif target_mode == "coding":
            self.mode = "coding"
            self.auto_active = False
            self._set_power_profile("balanced")
            self._log("Berpindah ke Mode Coding & Server (Balanced)")
            self._notify("GameTools", _tr("Coding & Server mode active"))
        elif target_mode == "media":
            self.mode = "media"
            self.auto_active = False
            self._set_power_profile("power-saver")
            self._log(_tr("Switching to Media / Power-Saver mode"))
            self._notify("GameTools", _tr("Media mode (cool & quiet) active"))
        else:
            self.mode = "idle"
            self.auto_active = False
            self.active_game_id = None
            if prev != "idle":
                self._set_power_profile("balanced")
                self._log(_tr("Returning to Balanced (Normal) mode"))
                self._notify("GameTools", _tr("Returned to Balanced mode"))

    def scan_games_locked(self) -> tuple[int, int]:
        t0 = time.monotonic()
        added = 0
        removed = 0
        ignored = {x.lower() for x in self.config.get("ignored_exes", DEFAULT_IGNORED_EXES)}
        steam_skip = ("proton ", "steam linux runtime", "steamworks common", "steamworks shared", "steam client")

        def norm_key(p: str) -> str:
            return os.path.normcase(os.path.abspath(p)).lower()

        # 1. Bersihkan entri non-game, duplikat launcher, & selaraskan kategori linux -> native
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
                self._log(f"Pembersihan: -{removed} entri non-game/duplikat dibuang.")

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

        # 3. Minecraft (PolyMC / PrismLauncher — native, Flatpak, & InstanceDir kustom)
        mc_dirs = _gb_discover_mc_instances(Path.home())
        for cmd_prefix, tag, inst_root in mc_dirs:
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
                    "launch_cmd": f"{cmd_prefix} -l {shlex.quote(cfg.parent.name)}",
                    "match_patterns": ["net.minecraft", "knotclient", "fabric-loader"],
                    "auto_trigger": True,
                    "use_gamemode": True,
                    "play_count": 0,
                    "last_played": 0,
                })

        # 3b. Game Linux lainnya (.desktop Categories=Game, Flatpak, AppImage/.x86_64)
        for lg in _gb_scan_linux_desktop_games(Path.home()):
            add_unique(lg)
        for lg in _gb_scan_linux_native_bins(Path.home()):
            add_unique(lg)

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
                    self._log(_trf("Skipping Steam folder without valid .exe: {cname}", cname=cname))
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
                    self._log(_trf("Skipping Games folder without valid .exe: {cname}", cname=cname))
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

        if added > 0 or removed > 0 or order_changed or meta_changed:
            self._save_games()

        elapsed = time.monotonic() - t0
        self._log(
            _trf("Accurate scan complete ({elapsed:.1f}s): +{added} new, -{removed} removed (total {total}).", elapsed=elapsed, added=added, removed=removed, total=len(self.games))
        )
        return added, len(self.games)

    def launch_game_locked(self, gid: str) -> tuple[bool, str]:
        game = next((g for g in self.games if g["id"] == gid), None)
        if game is None:
            return False, _tr("Game not found.")

        cmd_str = (game.get("launch_cmd") or "").strip()
        exec_path = (game.get("exec_path") or "").strip()
        cwd: str | None = None

        if cmd_str:
            args = shlex.split(cmd_str)
        elif exec_path:
            ep = Path(os.path.expanduser(exec_path))
            if not ep.exists():
                return False, _trf("File not found: {ep}", ep=ep)
            cwd = str(ep.parent)
            if ep.suffix.lower() == ".exe":
                if shutil.which("wine") is None:
                    return False, _tr("Wine is not installed to run this .exe file.")
                args = ["wine", str(ep)]
            else:
                args = [str(ep)]
        else:
            return False, _tr("This game has no command or executable configured yet.")

        env = os.environ.copy()
        if self.config.get("mesa_glthread", False):
            env["mesa_glthread"] = "true"

        use_gm = game.get("use_gamemode", True) and self.config.get("use_gamemoderun", True) and self.gamemoded_ok
        if use_gm and args[0] not in ("steam", "gamemoderun"):
            args = ["gamemoderun", *args]

        game["play_count"] = int(game.get("play_count", 0)) + 1
        game["last_played"] = int(time.time())
        self._save_games()

        if game.get("auto_trigger", True) and self.mode != "game":
            self.active_game_id = gid
            self.set_mode_locked("game", manual=False, reason=game["name"])

        try:
            subprocess.Popen(
                args, cwd=cwd, env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
            self._log(_trf("Launching game: {name}", name=game["name"]))
            return True, _trf("Launching {name}", name=game["name"])
        except OSError as exc:
            return False, _trf("Failed to launch: {exc}", exc=exc)

    def monitor_loop(self) -> None:
        while not self.stop_event.is_set():
            interval = max(1.0, float(self.config.get("scan_interval_sec", 2.0)))
            try:
                procs = self._iter_processes()
                with self.lock:
                    self.running_games = self._detect_running_games(procs)
                    now = time.monotonic()
                    auto_candidates = [g for g in self.running_games if g.get("auto_trigger", True)]

                    if auto_candidates:
                        self.last_game_seen_ts = now
                        primary = auto_candidates[0]
                        self.active_game_id = primary["id"]
                        if self.config.get("auto_mode_enabled", True) and self.mode != "game":
                            self.set_mode_locked("game", manual=False, reason=primary["name"])
                        elif self.mode == "game":
                            game_pids = {pid for g in self.running_games for pid in g["pids"]}
                            self._tune_processes_for_game(procs, game_pids)
                    else:
                        if self.mode == "game" and self.auto_active:
                            grace = max(2, int(self.config.get("exit_grace_sec", 8)))
                            if self.last_game_seen_ts > 0 and (now - self.last_game_seen_ts) >= grace:
                                self.set_mode_locked("idle", manual=False)
                        if not self.running_games and self.mode != "game":
                            self.active_game_id = None

                    pp = self._get_power_profile()
                    self.metrics = self.monitor.sample(pp, self.has_zram)
            except Exception as exc:
                self._log(f"Error loop monitor: {exc}")

            self.stop_event.wait(interval)

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any]:
        cmd = req.get("cmd", "")
        with self.lock:
            if cmd == "ping":
                return {"ok": True}

            if cmd == "status":
                active_game = next(
                    (g for g in self.running_games if g["id"] == self.active_game_id),
                    self.running_games[0] if self.running_games else None,
                )
                return {
                    "ok": True,
                    "mode": self.mode,
                    "auto_active": self.auto_active,
                    "active_game": active_game,
                    "running_games": self.running_games,
                    "metrics": self.metrics,
                    "boost_report": {
                        "tuned_bg_count": len(self.saved_state["reniced_pids"]),
                        "boosted_game_pids": len(self.saved_state["boosted_game_pids"]),
                        "freed_cache_mb": self.saved_state["freed_cache_mb"],
                        "gpu_boosted": self.saved_state["gpu_boosted"],
                        "zram_tuned": self.saved_state["zram_tuned"],
                        "helper_ok": self.helper_ok,
                        "gamemoded_ok": self.gamemoded_ok,
                        "power_profiles_available": self.power_profiles_available,
                        "last_actions": list(self.last_actions),
                    },
                    "config": self.config,
                    "games_version": self.games_version,
                }

            if cmd == "list_games":
                return {"ok": True, "games": self.games, "games_version": self.games_version}

            if cmd == "set_mode":
                target = str(req.get("mode", "idle"))
                if target not in ("idle", "game", "coding", "media"):
                    return {"ok": False, "error": _tr("Invalid mode")}
                self.set_mode_locked(target, manual=bool(req.get("manual", True)), reason="Manual Switch")
                return {"ok": True, "mode": self.mode}

            if cmd == "toggle_game":
                if self.mode == "game":
                    self.set_mode_locked("idle", manual=True)
                else:
                    self.set_mode_locked("game", manual=True, reason="Manual Toggle")
                return {"ok": True, "mode": self.mode}

            if cmd == "update_config":
                patch = req.get("patch", {})
                if isinstance(patch, dict):
                    self.config.update(patch)
                    self._save_config()
                    self._log(_tr("Booster settings updated."))
                return {"ok": True, "config": self.config}

            if cmd == "add_game":
                g = req.get("game", {})
                if not isinstance(g, dict) or not g.get("name"):
                    return {"ok": False, "error": _tr("Game name is required.")}
                exe_name = (g.get("exe_name") or "").strip().lower()
                exec_path = (g.get("exec_path") or "").strip()
                if not exe_name and exec_path.lower().endswith(".exe"):
                    exe_name = Path(exec_path).name.lower()
                patterns = [p.strip() for p in g.get("match_patterns", []) if p.strip()]
                if exe_name and exe_name not in patterns:
                    patterns.append(exe_name)
                if not patterns:
                    patterns.append(g["name"].lower())
                item = {
                    "id": g.get("id") or f"usr-{uuid.uuid4().hex[:8]}",
                    "name": str(g["name"]).strip(),
                    "category": str(g.get("category") or ("exe" if exe_name else "custom")),
                    "source": "manual",
                    "exe_name": exe_name,
                    "exec_path": exec_path,
                    "launch_cmd": str(g.get("launch_cmd") or "").strip(),
                    "match_patterns": patterns,
                    "auto_trigger": bool(g.get("auto_trigger", True)),
                    "use_gamemode": bool(g.get("use_gamemode", True)),
                    "play_count": int(g.get("play_count", 0)),
                    "last_played": int(g.get("last_played", 0)),
                }
                self.games.append(item)
                self._save_games()
                self._log(_trf("Game added manually: {name}", name=item["name"]))
                return {"ok": True, "game": item}

            if cmd == "update_game":
                gid = req.get("id")
                patch = req.get("patch", {})
                for g in self.games:
                    if g["id"] == gid and isinstance(patch, dict):
                        g.update(patch)
                        self._save_games()
                        return {"ok": True}
                return {"ok": False, "error": _tr("Game not found")}

            if cmd == "remove_game":
                gid = req.get("id")
                before = len(self.games)
                self.games = [g for g in self.games if g["id"] != gid]
                if len(self.games) < before:
                    self._save_games()
                    self._log(_trf("Game removed from library ({gid}).", gid=gid))
                    return {"ok": True}
                return {"ok": False, "error": _tr("Game not found")}

            if cmd == "scan_games":
                added, total = self.scan_games_locked()
                return {"ok": True, "added": added, "total": total}

            if cmd == "launch_game":
                ok, msg = self.launch_game_locked(str(req.get("id", "")))
                return {"ok": ok, "msg": msg}

            if cmd == "kill_game":
                gid = str(req.get("id", ""))
                target = next((g for g in self.running_games if g["id"] == gid), None)
                killed = 0
                if target:
                    for pid in target["pids"]:
                        try:
                            os.kill(pid, signal.SIGTERM)
                            killed += 1
                        except OSError:
                            pass
                    self._log(_trf("Sending SIGTERM to {name} ({killed} process(es)).", name=target["name"], killed=killed))
                return {"ok": True, "killed": killed}

            if cmd == "rollback":
                self.set_mode_locked("idle", manual=True)
                self._rollback_locked()
                self.helper_ok = self._check_helper()
                self._log(_tr("All system settings restored to defaults."))
                return {"ok": True}

            return {"ok": False, "error": _trf("Unknown command: {cmd}", cmd=cmd)}

    def _client_worker(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(5.0)
            chunks: list[bytes] = []
            while True:
                data = conn.recv(65536)
                if not data:
                    break
                chunks.append(data)
                if b"\n" in data:
                    break
            raw = b"".join(chunks).split(b"\n", 1)[0].decode("utf-8", errors="ignore").strip()
            if not raw:
                return
            resp = self.handle_request(json.loads(raw))
        except Exception as exc:
            resp = {"ok": False, "error": str(exc)}
        try:
            conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
        except OSError:
            pass
        finally:
            conn.close()

    def serve(self) -> None:
        if SOCKET_PATH.exists():
            SOCKET_PATH.unlink()

        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(SOCKET_PATH))
        os.chmod(SOCKET_PATH, 0o600)
        srv.listen(16)
        srv.settimeout(0.5)

        def _handle_stop(_sig: int, _frame: Any) -> None:
            self.stop_event.set()

        signal.signal(signal.SIGTERM, _handle_stop)
        signal.signal(signal.SIGINT, _handle_stop)

        def _startup_scan() -> None:
            time.sleep(0.5)
            if not self.stop_event.is_set():
                with self.lock:
                    self.scan_games_locked()

        threading.Thread(target=_startup_scan, daemon=True).start()

        threading.Thread(target=self.monitor_loop, daemon=True).start()

        try:
            while not self.stop_event.is_set():
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                threading.Thread(target=self._client_worker, args=(conn,), daemon=True).start()
        finally:
            self.stop_event.set()
            with self.lock:
                if self.mode == "game":
                    self._rollback_locked()
            srv.close()
            SOCKET_PATH.unlink(missing_ok=True)


# === GB_PRO_DAEMON_START ===
def _gbp_install_daemon_hooks() -> None:
    import json as _json
    import os as _os
    import platform as _pf
    import re as _re
    import shutil as _sh
    import signal as _sig
    import subprocess as _sp
    import threading as _th
    import time as _time
    from pathlib import Path as _P

    cfg_dir = _P.home() / ".config/game-booster"
    pro_cfg_path = cfg_dir / "pro_config.json"
    main_cfg_path = cfg_dir / "config.json"
    helper_bin = "/usr/lib/game-booster/helper.py"
    heavy_svcs = (
        "wa-bot.service",
        "bot-tunnel.service",
        "cachy-remote.service",
        "cachy-tunnel.service",
    )
    flatpak_targets = (
        "org.polymc.PolyMC",
        "org.prismlauncher.PrismLauncher",
        "org.vinegarhq.Sober",
    )

    state_lock = _th.Lock()
    runtime = {
        "in_game": False,
        "paused_svcs": [],
        "thermal_state": "normal",
        "hot_ticks": 0,
        "cool_ticks": 0,
        "boosted_games": [],
        "demoted_bg": 0,
        "gpu_floor_mhz": None,
        "sudo_pro_ok": True,
        "last_error": "",
        "oc_cache": {},
        "oc_cache_ts": 0.0,
        "calibrated": False,
    }

    def _run(cmd: list[str], timeout: int = 5) -> tuple[int, str, str]:
        try:
            r = _sp.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
            return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()
        except (OSError, _sp.SubprocessError) as exc:
            return 1, "", str(exc)

    def _notify(title: str, body: str) -> None:
        try:
            if not _load_cfg().get("notify_on_game", True):
                return
            nb = _sh.which("notify-send")
            if nb:
                _sp.Popen(
                    [nb, "-a", "GameTools", "-t", "3500", title, body],
                    stdout=_sp.DEVNULL,
                    stderr=_sp.DEVNULL,
                )
        except OSError:
            pass

    def _installed_flatpaks() -> list[str]:
        if not _sh.which("flatpak"):
            return []
        rc, out, _ = _run(["flatpak", "list", "--app", "--columns=application"], timeout=4)
        if rc != 0:
            return []
        inst = {ln.strip() for ln in out.splitlines() if ln.strip()}
        return [a for a in flatpak_targets if a in inst]

    def _check_crocus() -> bool:
        for app in flatpak_targets:
            ov = _P.home() / f".local/share/flatpak/overrides/{app}"
            if ov.is_file():
                try:
                    t = ov.read_text(encoding="utf-8", errors="ignore")
                    if "MESA_LOADER_DRIVER_OVERRIDE=crocus" in t:
                        return True
                except OSError:
                    pass
        return False

    def _read_first_line(path: str) -> str:
        try:
            return _P(path).read_text(encoding="utf-8", errors="ignore").strip()
        except OSError:
            return "-"

    def _read_int(path: _P) -> int | None:
        try:
            raw = path.read_text(encoding="utf-8", errors="ignore").strip()
            return int(raw) if raw.isdigit() else None
        except OSError:
            return None

    def _read_khz_mhz(path: _P) -> int | None:
        v = _read_int(path)
        return round(v / 1000) if v is not None else None

    def _read_cpu_model_local() -> str:
        txt = _read_first_line("/proc/cpuinfo")
        if txt != "-":
            try:
                raw = _P("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore")
                for ln in raw.splitlines():
                    if ln.lower().startswith("model name") and ":" in ln:
                        return " ".join(ln.split(":", 1)[1].split())
            except OSError:
                pass
        return _pf.processor() or _tr("Unknown CPU")

    def _read_cpu_clocks() -> dict:
        out = {
            "supported": False,
            "model": _read_cpu_model_local(),
            "hw_min": 0,
            "hw_max": 0,
            "min": None,
            "cur": None,
            "max": None,
            "avail_mhz": [],
            "driver": "-",
            "epb": None,
            "no_turbo": None,
            "boost": None,
        }
        d0 = _P("/sys/devices/system/cpu/cpu0/cpufreq")
        if d0.is_dir():
            raw_av = _read_first_line(str(d0 / "scaling_available_frequencies"))
            av_khz = sorted({int(x) for x in raw_av.split() if x.isdigit()}) if raw_av != "-" else []
            hm = _read_khz_mhz(d0 / "cpuinfo_min_freq") or (round(av_khz[0] / 1000) if av_khz else 0)
            hx = _read_khz_mhz(d0 / "cpuinfo_max_freq") or (round(av_khz[-1] / 1000) if av_khz else 0)
            if hm > 0 and hx >= hm:
                out["supported"] = True
                out["hw_min"] = hm
                out["hw_max"] = hx
                out["avail_mhz"] = sorted({round(k / 1000) for k in av_khz})
            out["min"] = _read_khz_mhz(d0 / "scaling_min_freq")
            out["cur"] = _read_khz_mhz(d0 / "scaling_cur_freq")
            out["max"] = _read_khz_mhz(d0 / "scaling_max_freq")
            out["driver"] = _read_first_line(str(d0 / "scaling_driver"))
        epb0 = _P("/sys/devices/system/cpu/cpu0/power/energy_perf_bias")
        if epb0.is_file():
            out["epb"] = _read_first_line(str(epb0))
        nt = _P("/sys/devices/system/cpu/intel_pstate/no_turbo")
        if nt.is_file():
            out["no_turbo"] = _read_first_line(str(nt))
        bt = _P("/sys/devices/system/cpu/cpufreq/boost")
        if bt.is_file():
            out["boost"] = _read_first_line(str(bt))
        return out

    def _detect_gpu_name_local(card_dir: _P | None, fallback: str) -> str:
        if card_dir is not None and (card_dir / "device/uevent").is_file():
            uev = _P(card_dir / "device/uevent").read_text(encoding="utf-8", errors="ignore")
            slot = ""
            for ln in uev.splitlines():
                if ln.startswith("PCI_SLOT_NAME="):
                    slot = ln.split("=", 1)[1].strip()
                    break
            if slot and _sh.which("lspci"):
                rc, out, _ = _run(["lspci", "-s", slot], timeout=2)
                if rc == 0 and ":" in out:
                    desc = out.split(":", 2)[-1].strip()
                    if desc:
                        return desc
        return fallback

    def _read_gpu_clocks() -> dict:
        out = {
            "supported": False,
            "vendor": "unsupported",
            "model": _tr("GPU Not Detected"),
            "min": None,
            "cur": None,
            "act": None,
            "max": None,
            "boost": None,
            "rp0": 0,
            "rpn": 0,
            "steps_mhz": [0],
        }
        for base in sorted(_P("/sys/class/drm").glob("card[0-9]*")):
            if "-" in base.name:
                continue
            for pfx, sub in (("rps_", base / "gt/gt0"), ("gt_", base)):
                if (sub / f"{pfx}min_freq_mhz").is_file():
                    rp0 = _read_int(sub / f"{pfx}RP0_freq_mhz") or _read_int(sub / f"{pfx}max_freq_mhz") or 0
                    rpn = _read_int(sub / f"{pfx}RPn_freq_mhz") or _read_int(sub / f"{pfx}min_freq_mhz") or 0
                    if rp0 > 0 and rpn > 0 and rp0 >= rpn:
                        step = 50 if (rp0 - rpn) <= 1200 else 100
                        steps = [0] + list(range(rpn, rp0 + 1, step))
                        if rp0 not in steps:
                            steps.append(rp0)
                        out.update({
                            "supported": True,
                            "vendor": "intel_i915",
                            "model": _detect_gpu_name_local(base, "Intel Integrated Graphics"),
                            "rp0": rp0,
                            "rpn": rpn,
                            "steps_mhz": sorted(set(steps)),
                        })
                        for k, fn in (
                            ("min", "min"), ("cur", "cur"), ("act", "act"),
                            ("max", "max"), ("boost", "boost"),
                        ):
                            val = _read_int(sub / f"{pfx}{fn}_freq_mhz")
                            if val is not None:
                                out[k] = val
                        return out

        for card in sorted(_P("/sys/class/drm").glob("card[0-9]*")):
            if "-" in card.name:
                continue
            sclk = card / "device/pp_dpm_sclk"
            if sclk.is_file():
                raw = sclk.read_text(encoding="utf-8", errors="ignore")
                states = []
                for ln in raw.splitlines():
                    m = _re.match(r"^\s*(\d+)\s*:\s*(\d+)\s*mhz(\s*\*)?", ln, _re.I)
                    if m:
                        states.append((int(m.group(2)), bool(m.group(3))))
                if states:
                    mhz_list = sorted({m for m, _ in states})
                    cur_m = next((m for m, act in states if act), mhz_list[0])
                    rpn, rp0 = mhz_list[0], mhz_list[-1]
                    out.update({
                        "supported": True,
                        "vendor": "amdgpu",
                        "model": _detect_gpu_name_local(card, "AMD Radeon Graphics"),
                        "min": rpn, "cur": cur_m, "act": cur_m, "max": rp0, "boost": rp0,
                        "rp0": rp0, "rpn": rpn, "steps_mhz": [0] + mhz_list,
                    })
                    return out

        if _sh.which("nvidia-smi"):
            rc, nout, _ = _run(
                ["nvidia-smi", "--query-gpu=name,clocks.min.graphics,clocks.max.graphics,clocks.current.graphics", "--format=csv,noheader,nounits"],
                timeout=3,
            )
            if rc == 0 and nout:
                parts = [p.strip() for p in nout.splitlines()[0].split(",")]
                if len(parts) >= 4 and parts[1].isdigit() and parts[2].isdigit():
                    rpn, rp0 = int(parts[1]), int(parts[2])
                    cur_m = int(parts[3]) if parts[3].isdigit() else rpn
                    step = max(100, ((rp0 - rpn) // 6 // 50) * 50) if rp0 > rpn else 100
                    steps = [0] + list(range(rpn, rp0 + 1, step))
                    if rp0 not in steps:
                        steps.append(rp0)
                    out.update({
                        "supported": True,
                        "vendor": "nvidia",
                        "model": parts[0] or "NVIDIA GPU",
                        "min": rpn, "cur": cur_m, "act": cur_m, "max": rp0, "boost": rp0,
                        "rp0": rp0, "rpn": rpn, "steps_mhz": sorted(set(steps)),
                    })
                    return out

        for card in sorted(_P("/sys/class/drm").glob("card[0-9]*")):
            if "-" not in card.name and (card / "device/uevent").is_file():
                out["model"] = _detect_gpu_name_local(card, "GPU Standar")
                break
        return out

    def _read_oc_caps_cached(force: bool = False) -> dict:
        now = _time.monotonic()
        cache = runtime["oc_cache"]
        ttl = 30.0 if (not cache or cache.get("_fallback")) else 300.0
        if not force and cache and now - runtime["oc_cache_ts"] < ttl:
            return cache
        rc, out, _ = _run(["sudo", "-n", helper_bin, "oc-info"], timeout=4)
        if rc == 0 and out:
            try:
                data = _json.loads(out.splitlines()[-1])
                if isinstance(data, dict) and data.get("ok"):
                    runtime["oc_cache"] = data
                    runtime["oc_cache_ts"] = now
                    return data
            except ValueError:
                pass
        cpu_c = _read_cpu_clocks()
        gpu_c = _read_gpu_clocks()
        hw_sig = f"{cpu_c['model']}|{cpu_c['hw_min']}-{cpu_c['hw_max']}|{gpu_c['model']}|{gpu_c['rpn']}-{gpu_c['rp0']}"
        fallback = {
            "ok": True,
            "_fallback": True,
            "hw_sig": hw_sig,
            "cpu": {
                "supported": cpu_c["supported"],
                "model": cpu_c["model"],
                "hw_min_mhz": cpu_c["hw_min"],
                "hw_max_mhz": cpu_c["hw_max"],
                "avail_mhz": cpu_c["avail_mhz"],
                "driver": cpu_c["driver"],
            },
            "gpu": gpu_c,
            "rapl": runtime["oc_cache"].get("rapl", {}),
        }
        runtime["oc_cache"] = fallback
        runtime["oc_cache_ts"] = now
        return fallback

    def _pick_balanced_gpu_mhz(gpu_c: dict) -> int:
        if not gpu_c.get("supported"):
            return 0
        steps = [s for s in (gpu_c.get("steps_mhz") or []) if s > 0]
        if not steps:
            return 0
        rpn = int(gpu_c.get("rpn") or steps[0])
        rp0 = int(gpu_c.get("rp0") or steps[-1])
        ideal = rpn + round((rp0 - rpn) * 0.65)
        return min(steps, key=lambda s: abs(s - ideal))

    def _normalize_cpu_pair(min_mhz: int, max_mhz: int, cpu_c: dict | None = None) -> tuple[int, int]:
        clks = cpu_c or _read_cpu_clocks()
        if not clks.get("supported"):
            return 0, 0
        hmin = int(clks.get("hw_min") or clks.get("hw_min_mhz") or 0)
        hmax = int(clks.get("hw_max") or clks.get("hw_max_mhz") or 0)
        if hmin <= 0 or hmax < hmin:
            return 0, 0
        avail = clks.get("avail_mhz") or []
        mn = 0 if int(min_mhz) <= 0 else max(hmin, min(int(min_mhz), hmax))
        mx = 0 if int(max_mhz) <= 0 else max(hmin, min(int(max_mhz), hmax))
        if mn > 0 and avail:
            mn = min(avail, key=lambda x: abs(x - mn))
        if mx > 0 and avail:
            mx = min(avail, key=lambda x: abs(x - mx))
        if mn > 0 and mx > 0 and mn > mx:
            mn = mx
        return mn, mx

    def _defaults(caps: dict | None = None) -> dict:
        c = caps or _read_oc_caps_cached(force=True)
        gpu_c = c.get("gpu") or _read_gpu_clocks()
        gpu_boost = bool(gpu_c.get("supported", False))
        if main_cfg_path.is_file():
            try:
                mc = _json.loads(main_cfg_path.read_text(encoding="utf-8"))
                if isinstance(mc, dict) and "gpu_freq_boost" in mc:
                    gpu_boost = bool(mc["gpu_freq_boost"]) and bool(gpu_c.get("supported", False))
            except (OSError, ValueError):
                pass
        def_gpu_mhz = _pick_balanced_gpu_mhz(gpu_c) if gpu_boost else 0
        return {
            "calibrated_hw_sig": c.get("hw_sig", ""),
            "gpu_force_render": _check_crocus(),
            "wine_force_opengl": False,
            "gpu_freq_boost": gpu_boost and def_gpu_mhz > 0,
            "gpu_target_mhz": def_gpu_mhz,
            "cpu_freq_enabled": False,
            "cpu_min_mhz": 0,
            "cpu_max_mhz": 0,
            "apply_cpu_on_idle": False,
            "oc_sustained_boost": False,
            "power_balance_profile": "custom",
            "force_perf_enabled": True,
            "boost_game_threads": True,
            "pause_ananicy_on_game": True,
            "demote_bg_apps": True,
            "pause_localsearch": True,
            "pause_heavy_user_services": False,
            "thermal_guard_enabled": True,
            "thermal_limit_c": 82,
            "keep_running_on_close": True,
            "lower_gui_priority": True,
            "notify_on_game": True,
        }

    def _sanitize_main_config() -> None:
        if not main_cfg_path.is_file():
            return
        try:
            mc = _json.loads(main_cfg_path.read_text(encoding="utf-8"))
            if isinstance(mc, dict):
                changed = False
                for k in ("drop_caches_on_game", "zram_tune_enabled"):
                    if mc.get(k) is True:
                        mc[k] = False
                        changed = True
                if changed:
                    mtmp = main_cfg_path.with_suffix(".tmp")
                    mtmp.write_text(_json.dumps(mc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    mtmp.replace(main_cfg_path)
        except (OSError, ValueError):
            pass

    def _load_cfg(self_obj=None) -> dict:
        caps = _read_oc_caps_cached()
        cur_sig = caps.get("hw_sig", "")
        base = _defaults(caps)
        if pro_cfg_path.is_file():
            try:
                raw = _json.loads(pro_cfg_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    base.update({k: raw[k] for k in base if k in raw})
            except (OSError, ValueError):
                pass
        else:
            _save_cfg(base, self_obj)

        # Auto-kalibrasi ulang jika pertama install atau pindah ke laptop/PC lain
        if not runtime["calibrated"] or (cur_sig and base.get("calibrated_hw_sig") != cur_sig):
            cpu_c = caps.get("cpu") or {}
            gpu_c = caps.get("gpu") or {}
            if not cpu_c.get("supported"):
                base["cpu_freq_enabled"] = False
                base["cpu_min_mhz"] = 0
                base["cpu_max_mhz"] = 0
            elif base.get("cpu_min_mhz", 0) > 0 or base.get("cpu_max_mhz", 0) > 0:
                mn, mx = _normalize_cpu_pair(int(base["cpu_min_mhz"]), int(base["cpu_max_mhz"]), cpu_c)
                base["cpu_min_mhz"], base["cpu_max_mhz"] = mn, mx

            if not gpu_c.get("supported"):
                base["gpu_freq_boost"] = False
                base["gpu_target_mhz"] = 0
            else:
                steps = [s for s in (gpu_c.get("steps_mhz") or []) if s > 0]
                tm = int(base.get("gpu_target_mhz", 0) or 0)
                if tm > 0 and steps:
                    base["gpu_target_mhz"] = min(steps, key=lambda s: abs(s - tm))
                elif base.get("gpu_freq_boost") and steps:
                    base["gpu_target_mhz"] = _pick_balanced_gpu_mhz(gpu_c)

            if cur_sig:
                base["calibrated_hw_sig"] = cur_sig
            runtime["calibrated"] = True
            _save_cfg(base, self_obj)
        return base

    def _save_cfg(cfg: dict, self_obj=None) -> None:
        try:
            cfg_dir.mkdir(parents=True, exist_ok=True)
            tmp = pro_cfg_path.with_suffix(".tmp")
            tmp.write_text(_json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            tmp.replace(pro_cfg_path)
        except OSError:
            pass
        if main_cfg_path.is_file():
            try:
                mc = _json.loads(main_cfg_path.read_text(encoding="utf-8"))
                if isinstance(mc, dict) and mc.get("gpu_freq_boost") != bool(cfg.get("gpu_freq_boost")):
                    mc["gpu_freq_boost"] = bool(cfg.get("gpu_freq_boost"))
                    mtmp = main_cfg_path.with_suffix(".tmp")
                    mtmp.write_text(_json.dumps(mc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    mtmp.replace(main_cfg_path)
            except (OSError, ValueError):
                pass
        if self_obj is not None:
            sc = getattr(self_obj, "config", None)
            if isinstance(sc, dict):
                sc["gpu_freq_boost"] = bool(cfg.get("gpu_freq_boost"))

    def _set_flatpak_crocus(enable: bool) -> tuple[bool, list[str]]:
        apps = _installed_flatpaks()
        if not apps:
            return False, []
        ok_all = True
        for app in apps:
            if enable:
                cmd = [
                    "flatpak", "override", "--user",
                    "--env=MESA_LOADER_DRIVER_OVERRIDE=crocus",
                    "--env=LIBGL_ALWAYS_SOFTWARE=0",
                    app,
                ]
            else:
                cmd = [
                    "flatpak", "override", "--user",
                    "--unset-env=MESA_LOADER_DRIVER_OVERRIDE",
                    "--unset-env=LIBGL_ALWAYS_SOFTWARE",
                    app,
                ]
            rc, _, _ = _run(cmd, timeout=6)
            if rc != 0:
                ok_all = False
        return ok_all, apps

    def _set_wine_opengl(enable: bool) -> None:
        if enable:
            _run(["systemctl", "--user", "set-environment", "PROTON_USE_WINED3D=1"], timeout=4)
        else:
            _run(["systemctl", "--user", "unset-environment", "PROTON_USE_WINED3D"], timeout=4)

    def _read_cpu_temp() -> float | None:
        best: float | None = None
        for hw in sorted(_P("/sys/class/hwmon").glob("hwmon*")):
            try:
                nm = (hw / "name").read_text(encoding="utf-8").strip().lower()
            except OSError:
                continue
            if nm in ("coretemp", "k10temp", "zenpower"):
                for tf in sorted(hw.glob("temp*_input")):
                    try:
                        v = int(tf.read_text(encoding="utf-8").strip()) / 1000.0
                        if 10.0 <= v <= 120.0:
                            best = v if best is None else max(best, v)
                    except (OSError, ValueError):
                        pass
        if best is not None:
            return best
        for tz in sorted(_P("/sys/class/thermal").glob("thermal_zone*")):
            try:
                tname = (tz / "type").read_text(encoding="utf-8").strip().lower()
                v = int((tz / "temp").read_text(encoding="utf-8").strip()) / 1000.0
                if 10.0 <= v <= 120.0:
                    if tname == "x86_pkg_temp":
                        return v
                    best = v if best is None else max(best, v)
            except (OSError, ValueError):
                pass
        return best

    def _legacy_pids() -> list[int]:
        me = _os.getpid()
        found: list[int] = []
        for nm in _os.listdir("/proc"):
            if not nm.isdigit():
                continue
            pid = int(nm)
            if pid == me:
                continue
            try:
                raw = _P(f"/proc/{pid}/cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
            except OSError:
                continue
            if ".local/share/niri-gamemode/daemon.py" in raw:
                found.append(pid)
        return found

    def _kill_legacy() -> int:
        pids = _legacy_pids()
        for pid in pids:
            try:
                _os.kill(pid, _sig.SIGTERM)
            except OSError:
                pass
        if pids:
            _time.sleep(0.4)
            for pid in pids:
                try:
                    _os.kill(pid, _sig.SIGKILL)
                except OSError:
                    pass
        return len(pids)

    def _pause_user_services(cfg: dict) -> None:
        targets: list[str] = []
        if cfg.get("pause_localsearch", True):
            targets.append("localsearch-3.service")
        if cfg.get("pause_heavy_user_services", False):
            targets.extend(heavy_svcs)
        for svc in targets:
            if svc in runtime["paused_svcs"]:
                continue
            rc, _, _ = _run(["systemctl", "--user", "is-active", "--quiet", svc], timeout=3)
            if rc == 0:
                _run(["systemctl", "--user", "stop", svc], timeout=6)
                runtime["paused_svcs"].append(svc)
        if not cfg.get("pause_localsearch", True) and "localsearch-3.service" in runtime["paused_svcs"]:
            _run(["systemctl", "--user", "start", "localsearch-3.service"], timeout=6)
            runtime["paused_svcs"].remove("localsearch-3.service")
        if not cfg.get("pause_heavy_user_services", False):
            for svc in heavy_svcs:
                if svc in runtime["paused_svcs"]:
                    _run(["systemctl", "--user", "start", svc], timeout=6)
                    runtime["paused_svcs"].remove(svc)

    def _restore_user_services() -> None:
        for svc in list(runtime["paused_svcs"]):
            _run(["systemctl", "--user", "start", svc], timeout=6)
        runtime["paused_svcs"] = []

    def _effective_gpu_mhz(cfg: dict) -> int:
        if not cfg.get("gpu_freq_boost", False):
            return 0
        gpu_c = _read_gpu_clocks()
        if not gpu_c.get("supported"):
            return 0
        target = int(cfg.get("gpu_target_mhz", 0) or 0)
        ts = runtime["thermal_state"]
        if ts == "capped_dynamic":
            return 0
        if ts == "capped_450":
            mid = _pick_balanced_gpu_mhz(gpu_c)
            if mid > 0 and target > mid:
                return mid
        return target

    def _effective_cpu_mhz(cfg: dict) -> tuple[int, int]:
        if not cfg.get("cpu_freq_enabled", False):
            return 0, 0
        if runtime["thermal_state"] == "capped_dynamic":
            return 0, 0
        return _normalize_cpu_pair(int(cfg.get("cpu_min_mhz", 0) or 0), int(cfg.get("cpu_max_mhz", 0) or 0))

    def _apply_cpu_cap_direct(min_mhz: int, max_mhz: int) -> None:
        rc, _, err = _run(["sudo", "-n", helper_bin, "cpu-freq-cap", str(min_mhz), str(max_mhz)], timeout=5)
        if rc == 0:
            runtime["sudo_pro_ok"] = True
            runtime["last_error"] = ""
        else:
            low_err = err.lower()
            if "password" in low_err or "not allowed" in low_err:
                runtime["sudo_pro_ok"] = False
                runtime["last_error"] = _tr("Sudoers permission required for cpu-freq-cap")
            else:
                runtime["last_error"] = err[:120]

    def _enter_game(self_obj, is_transition: bool = False) -> None:
        with state_lock:
            cfg = _load_cfg(self_obj)
            gmhz = _effective_gpu_mhz(cfg)
            cmin, cmax = _effective_cpu_mhz(cfg)
            pa = "1" if cfg.get("pause_ananicy_on_game", True) else "0"
            bt = "1" if cfg.get("boost_game_threads", True) else "0"
            db = "1" if cfg.get("demote_bg_apps", True) else "0"
            sw = "1" if cfg.get("force_perf_enabled", True) else "0"
            cg = "1" if cfg.get("force_perf_enabled", True) else "0"
            oc = "1" if (cfg.get("oc_sustained_boost", False) and runtime["thermal_state"] == "normal") else "0"

            rc, out, err = _run(
                [
                    "sudo", "-n", helper_bin, "force-perf", "on",
                    str(gmhz), pa, bt, db, sw, cg, str(cmin), str(cmax), oc,
                ],
                timeout=8,
            )
            if rc == 0 and out:
                runtime["sudo_pro_ok"] = True
                runtime["last_error"] = ""
                try:
                    info = _json.loads(out.splitlines()[-1])
                    runtime["boosted_games"] = info.get("boosted_games", [])
                    runtime["demoted_bg"] = int(info.get("demoted_bg", 0))
                    runtime["gpu_floor_mhz"] = info.get("gpu_floor_mhz")
                except ValueError:
                    pass
            else:
                low_err = err.lower()
                if "password" in low_err or "not allowed" in low_err:
                    runtime["sudo_pro_ok"] = False
                    runtime["last_error"] = _tr("Sudoers permission required for force-perf")
                else:
                    runtime["last_error"] = err[:120]
                _run(["sudo", "-n", helper_bin, "gpu-boost", "on" if gmhz > 0 else "off"], timeout=5)

            _pause_user_services(cfg)
            was = runtime["in_game"]
            runtime["in_game"] = True
            runtime["last_enter_ts"] = _time.monotonic()
            if self_obj is not None and hasattr(self_obj, "_cached_pp_ts"):
                self_obj._cached_pp_ts = 0.0
            if is_transition and not was:
                runtime["oc_cache_ts"] = 0.0
                runtime["gamemoded_cache_ts"] = 0.0
                pwr = _read_power_supply()
                gm = _detect_gamemoded_status()
                runtime["power_source"] = pwr["source"]
                runtime["gamemoded_conflict"] = bool(gm["conflict"])
                warn_parts: list[str] = []
                if pwr["on_battery"]:
                    pct_txt = f" ({pwr['battery_pct']}%)" if pwr["battery_pct"] is not None else ""
                    warn_parts.append(_trf("Battery Mode{pct_txt}: plug in charger to prevent PL1/MHz throttling", pct_txt=pct_txt))
                if gm["conflict"]:
                    warn_parts.append(_tr("gamemoded is running concurrently (governor/nice conflict risk)"))
                if warn_parts and self_obj is not None and hasattr(self_obj, "_log"):
                    self_obj._log(_tr("Warning: ") + " | ".join(warn_parts))
                ct = f"{cmin or 'auto'}-{cmax or 'max'}" if cfg.get("cpu_freq_enabled") else "auto"
                oc_txt = " • MaxBoost ON" if oc == "1" else ""
                body = _trf("CPU: {ct} MHz • GPU floor: {gmhz} MHz{oc_txt}.", ct=ct, gmhz=(gmhz if gmhz > 0 else _tr("Dynamic")), oc_txt=oc_txt)
                if warn_parts:
                    body += "\n" + " • ".join(warn_parts)
                _notify(_tr("GameTools Active"), body)

    def _exit_game(self_obj, is_transition: bool = False) -> None:
        with state_lock:
            was = runtime["in_game"]
            cfg = _load_cfg(self_obj)
            rc, _, err = _run(["sudo", "-n", helper_bin, "force-perf", "off"], timeout=8)
            if rc != 0:
                _run(["sudo", "-n", helper_bin, "gpu-boost", "off"], timeout=5)
                if "password" in err.lower():
                    runtime["sudo_pro_ok"] = False
            if not cfg.get("apply_cpu_on_idle", False):
                _apply_cpu_cap_direct(0, 0)
            target_pp = runtime.pop("saved_pp", None)
            if self_obj is not None:
                pp_avail = list(getattr(self_obj, "power_profiles_available", []) or [])
                if not target_pp and hasattr(self_obj, "saved_state"):
                    ss_pp = (self_obj.saved_state or {}).get("power_profile")
                    if ss_pp in ("balanced", "power-saver"):
                        target_pp = ss_pp
                if target_pp in ("balanced", "power-saver") and target_pp in pp_avail:
                    if hasattr(self_obj, "_get_power_profile") and hasattr(self_obj, "_set_power_profile"):
                        if self_obj._get_power_profile(force=True) != target_pp:
                            self_obj._set_power_profile(target_pp)
                if hasattr(self_obj, "_cached_pp_ts"):
                    self_obj._cached_pp_ts = 0.0
            _restore_user_services()
            if is_transition or was:
                runtime["oc_cache_ts"] = 0.0
            runtime["gamemoded_conflict"] = False
            runtime["power_source"] = None
            runtime["gpu_floor_mhz"] = None
            runtime["last_enter_ts"] = 0.0
            runtime["in_game"] = False
            runtime["thermal_state"] = "normal"
            runtime["hot_ticks"] = 0
            runtime["cool_ticks"] = 0
            runtime["boosted_games"] = []
            runtime["demoted_bg"] = 0
            runtime["gpu_floor_mhz"] = None
            runtime["oc_cache_ts"] = 0.0
            if is_transition and was:
                _notify("GameTools Normal", _tr("CPU, GPU, RAPL, EPB, ananicy & services restored."))

    def _thermal_tick(cfg: dict) -> None:
        if not cfg.get("thermal_guard_enabled", True):
            runtime["hot_ticks"] = 0
            runtime["cool_ticks"] = 0
            return
        temp = _read_cpu_temp()
        if temp is None:
            return
        lim = float(cfg.get("thermal_limit_c", 82))
        gpu_c = _read_gpu_clocks()
        mid_gpu = _pick_balanced_gpu_mhz(gpu_c)
        target = int(cfg.get("gpu_target_mhz", 0) or 0) if cfg.get("gpu_freq_boost", False) else 0

        if temp >= lim + 4.0 and runtime["thermal_state"] != "capped_dynamic":
            runtime["hot_ticks"] += 1
            runtime["cool_ticks"] = 0
            if runtime["hot_ticks"] >= 2:
                _run(["sudo", "-n", helper_bin, "rapl-cap", "off"], timeout=4)
                _run(["sudo", "-n", helper_bin, "gpu-temp-cap", "0"], timeout=4)
                _run(["sudo", "-n", helper_bin, "cpu-freq-cap", "0", "0"], timeout=4)
                runtime["thermal_state"] = "capped_dynamic"
                runtime["hot_ticks"] = 0
                _notify(_tr("Thermal Guard Active"), _trf("Temp {temp:.0f}°C — CPU/GPU/RAPL released to dynamic.", temp=temp))
        elif temp >= lim and runtime["thermal_state"] == "normal":
            runtime["hot_ticks"] += 1
            runtime["cool_ticks"] = 0
            if runtime["hot_ticks"] >= 2:
                _run(["sudo", "-n", helper_bin, "rapl-cap", "off"], timeout=4)
                if mid_gpu > 0 and target > mid_gpu:
                    _run(["sudo", "-n", helper_bin, "gpu-temp-cap", str(mid_gpu)], timeout=4)
                runtime["thermal_state"] = "capped_450"
                runtime["hot_ticks"] = 0
                _notify(_tr("Thermal Guard Active"), _trf("Temp {temp:.0f}°C — RAPL restored & GPU lowered.", temp=temp))
        elif temp <= lim - 9.0 and runtime["thermal_state"] != "normal":
            runtime["cool_ticks"] += 1
            runtime["hot_ticks"] = 0
            if runtime["cool_ticks"] >= 3:
                runtime["thermal_state"] = "normal"
                runtime["cool_ticks"] = 0
                _enter_game(None, is_transition=False)
                _notify(_tr("Thermal Guard Recovered"), _trf("Temp {temp:.0f}°C — gaming profile restored.", temp=temp))
        else:
            runtime["hot_ticks"] = 0
            runtime["cool_ticks"] = 0

    def _read_power_supply() -> dict:
        base = _P("/sys/class/power_supply")
        has_battery = False
        has_mains = False
        ac_online: bool | None = None
        battery_pct: int | None = None
        battery_status = ""
        if base.is_dir():
            for entry in sorted(base.iterdir()):
                if not entry.is_dir():
                    continue
                if _read_first_line(str(entry / "scope")).lower() == "device":
                    continue
                ptype = _read_first_line(str(entry / "type")).lower()
                if ptype in ("mains", "usb", "usb_c", "usb_pd", "usb_cdp", "usb_dcp", "usb_aca"):
                    has_mains = True
                    raw_on = _read_first_line(str(entry / "online"))
                    if raw_on == "1":
                        ac_online = True
                    elif raw_on == "0" and ac_online is None:
                        ac_online = False
                elif ptype == "battery":
                    has_battery = True
                    raw_cap = _read_first_line(str(entry / "capacity"))
                    if raw_cap.isdigit() and battery_pct is None:
                        battery_pct = int(raw_cap)
                    st = _read_first_line(str(entry / "status"))
                    if st and not battery_status:
                        battery_status = st
        if ac_online is None and has_battery and battery_status:
            ac_online = battery_status.lower() in ("charging", "full", "not charging")
        source = "desktop"
        if has_battery or has_mains:
            if ac_online is True:
                source = "ac"
            elif ac_online is False:
                source = "battery"
            else:
                source = "unknown"
        return {
            "source": source,
            "ac_online": ac_online,
            "on_battery": (source == "battery"),
            "has_battery": has_battery,
            "battery_pct": battery_pct,
            "battery_status": battery_status,
        }

    def _detect_gamemoded_status() -> dict:
        import shutil as _sh
        now = _time.monotonic()
        cached = runtime.get("gamemoded_cache")
        if cached and now - runtime.get("gamemoded_cache_ts", 0.0) < 5.0:
            return cached
        daemon_running = False
        try:
            for ent in _P("/proc").iterdir():
                if not ent.name.isdigit():
                    continue
                try:
                    comm = (ent / "comm").read_text(encoding="utf-8", errors="ignore").strip()
                except OSError:
                    continue
                if comm == "gamemoded":
                    daemon_running = True
                    break
        except OSError:
            pass
        state = "off"
        if daemon_running:
            gm_bin = _sh.which("gamemoded")
            if gm_bin:
                rc, out, _ = _run([gm_bin, "-s"], timeout=2)
                low = (out or "").strip().lower()
                if rc == 0 and "is active" in low and "inactive" not in low:
                    state = "active"
                else:
                    state = "standby"
            else:
                state = "standby"
        info = {
            "daemon_running": daemon_running,
            "state": state,
            "conflict": (state == "active"),
        }
        runtime["gamemoded_cache"] = info
        runtime["gamemoded_cache_ts"] = now
        return info

    def _build_status(self_obj=None) -> dict:
        cfg = _load_cfg(self_obj)
        caps = _read_oc_caps_cached()
        rc_an, _, _ = _run(["systemctl", "is-active", "--quiet", "ananicy-cpp"], timeout=2)
        rc_ls, _, _ = _run(["systemctl", "--user", "is-active", "--quiet", "localsearch-3.service"], timeout=2)
        rc_au, _, _ = _run(["systemctl", "--user", "is-enabled", "--quiet", "game-booster.service"], timeout=2)
        pwr = _read_power_supply()
        gm = _detect_gamemoded_status()
        ppc_avail = list(getattr(self_obj, "power_profiles_available", []) or []) if self_obj is not None else []
        warnings: list[str] = []
        if pwr["on_battery"]:
            pct_txt = f" ({pwr['battery_pct']}%)" if pwr["battery_pct"] is not None else ""
            warnings.append(_trf("Battery Mode{pct_txt}: plug in charger to prevent PL1 & MHz throttling.", pct_txt=pct_txt))
        if gm["conflict"]:
            warnings.append(_tr("Conflict detected: gamemoded is running concurrently with GameTools."))
        return {
            "ok": True,
            "cfg": cfg,
            "live": {
                "power": pwr,
                "gamemoded": gm,
                "power_profiles_available": ppc_avail,
                "warnings": warnings,
                "cpu": _read_cpu_clocks(),
                "gpu": _read_gpu_clocks(),
                "rapl": caps.get("rapl") or {},
                "cpu_gov": _read_first_line("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"),
                "swappiness": _read_first_line("/proc/sys/vm/swappiness"),
                "cpu_temp": _read_cpu_temp(),
                "ananicy_active": rc_an == 0,
                "localsearch_active": rc_ls == 0,
                "daemon_autostart": rc_au == 0,
                "flatpak_crocus": _check_crocus(),
                "flatpak_apps": _installed_flatpaks(),
                "legacy_pids": _legacy_pids(),
                "in_game": runtime["in_game"],
                "thermal_state": runtime["thermal_state"],
                "boosted_games": runtime["boosted_games"],
                "demoted_bg": runtime["demoted_bg"],
                "sudo_pro_ok": runtime["sudo_pro_ok"],
                "last_error": runtime["last_error"],
            },
        }

    def _needs_perf_reapply(cfg: dict) -> bool:
        if runtime["thermal_state"] != "normal":
            return False
        if cfg.get("force_perf_enabled", True) or cfg.get("oc_sustained_boost", False):
            gov = _read_first_line("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
            if gov and gov != "performance":
                return True
        if cfg.get("cpu_freq_enabled", False):
            cmin = int(cfg.get("cpu_min_mhz", 0) or 0)
            cmax = int(cfg.get("cpu_max_mhz", 0) or 0)
            if cmin > 0 or cmax > 0:
                s_hmin = _read_first_line("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_min_freq")
                s_hmax = _read_first_line("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq")
                s_cmin = _read_first_line("/sys/devices/system/cpu/cpu0/cpufreq/scaling_min_freq")
                s_cmax = _read_first_line("/sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq")
                hmin = int(s_hmin) // 1000 if s_hmin.isdigit() else 0
                hmax = int(s_hmax) // 1000 if s_hmax.isdigit() else 0
                cur_mn = int(s_cmin) // 1000 if s_cmin.isdigit() else None
                cur_mx = int(s_cmax) // 1000 if s_cmax.isdigit() else None
                exp_min = max(hmin, min(cmin, hmax)) if (cmin > 0 and hmax > 0) else hmin
                exp_max = max(hmin, min(cmax, hmax)) if (cmax > 0 and hmax > 0) else hmax
                if exp_max > 0 and exp_min > exp_max:
                    exp_min = exp_max
                if exp_min > 0 and cur_mn is not None and abs(cur_mn - exp_min) > 100:
                    return True
                if exp_max > 0 and cur_mx is not None and abs(cur_mx - exp_max) > 100:
                    return True
        if cfg.get("gpu_freq_boost", False):
            gtgt = int(runtime.get("gpu_floor_mhz") or cfg.get("gpu_target_mhz", 0) or 0)
            gcache = (runtime["oc_cache"].get("gpu") or {})
            if gtgt > 0 and gcache.get("vendor") == "intel_i915" and gcache.get("dir"):
                gpfx = gcache.get("prefix") or "gt_"
                s_gmin = _read_first_line(f"{gcache['dir']}/{gpfx}min_freq_mhz")
                if s_gmin.isdigit() and abs(int(s_gmin) - gtgt) > 10:
                    return True
        return False

    def _watchdog(self_obj) -> None:
        _sanitize_main_config()
        _load_cfg(self_obj)
        last_mode = None
        last_reapply = 0.0
        while not self_obj.stop_event.is_set():
            cur_mode = getattr(self_obj, "mode", "idle")
            now = _time.monotonic()
            if cur_mode == "game" and last_mode != "game":
                if not runtime["in_game"] and now - runtime.get("last_enter_ts", 0.0) >= 3.0:
                    _enter_game(self_obj, is_transition=True)
                last_reapply = now
            elif cur_mode != "game" and last_mode == "game":
                if runtime["in_game"]:
                    _exit_game(self_obj, is_transition=True)
            elif cur_mode == "game":
                cfg = _load_cfg(self_obj)
                _thermal_tick(cfg)
                pwr = _read_power_supply()
                prev_ps = runtime.get("power_source")
                if prev_ps == "ac" and pwr["source"] == "battery":
                    _notify(_tr("GameTools — Battery Mode"), _tr("Charger unplugged! PL1 & MHz may be throttled on battery."))
                    if hasattr(self_obj, "_log"):
                        self_obj._log(_tr("Warning: charger unplugged while Game Mode is active."))
                runtime["power_source"] = pwr["source"]
                gm = _detect_gamemoded_status()
                if not runtime.get("gamemoded_conflict") and gm["conflict"]:
                    _notify(_tr("GameTools — gamemoded Conflict"), _tr("gamemoded is running concurrently. Disable gamemoderun to avoid governor & nice conflicts."))
                    if hasattr(self_obj, "_log"):
                        self_obj._log(_tr("Warning: gamemoded detected running concurrently."))
                runtime["gamemoded_conflict"] = bool(gm["conflict"])
                if runtime["thermal_state"] == "normal":
                    if now - last_reapply >= 15.0 and _needs_perf_reapply(cfg):
                        _enter_game(self_obj, is_transition=False)
                        last_reapply = now
                    elif now - last_reapply >= 60.0 and (cfg.get("boost_game_threads", True) or cfg.get("demote_bg_apps", True)):
                        _enter_game(self_obj, is_transition=False)
                        last_reapply = now
            last_mode = cur_mode
            self_obj.stop_event.wait(2.0)

    orig_handle = GameBoosterDaemon.handle_request
    orig_serve = GameBoosterDaemon.serve
    orig_rollback = getattr(GameBoosterDaemon, "_rollback_locked", None)

    def _sync_cpu_if_needed(self_obj, cfg: dict) -> None:
        in_game = getattr(self_obj, "mode", "idle") == "game" or runtime["in_game"]
        if in_game or cfg.get("apply_cpu_on_idle", False):
            mn, mx = _effective_cpu_mhz(cfg)
            _apply_cpu_cap_direct(mn, mx)
        else:
            _apply_cpu_cap_direct(0, 0)

    def _wrapped_handle(self_obj, req):
        if isinstance(req, dict):
            cmd = req.get("cmd")
            if cmd == "pro_status":
                return _build_status(self_obj)
            if cmd == "pro_set_profile":
                prof = str(req.get("profile", "custom"))
                cfg = _load_cfg(self_obj)
                cpu_c = _read_cpu_clocks()
                gpu_c = _read_gpu_clocks()
                hmin = int(cpu_c.get("hw_min") or 0)
                hmax = int(cpu_c.get("hw_max") or 0)
                span = max(0, hmax - hmin)
                rpn = int(gpu_c.get("rpn") or 0)
                rp0 = int(gpu_c.get("rp0") or 0)
                gsteps = [s for s in (gpu_c.get("steps_mhz") or []) if s > 0]

                def _snap_g(target_g: int) -> int:
                    if not gpu_c.get("supported") or not gsteps:
                        return 0
                    return min(gsteps, key=lambda s: abs(s - target_g))

                if prof == "idle":
                    cfg.update({
                        "power_balance_profile": "idle",
                        "cpu_freq_enabled": False,
                        "cpu_min_mhz": 0,
                        "cpu_max_mhz": 0,
                        "apply_cpu_on_idle": False,
                        "gpu_freq_boost": False,
                        "gpu_target_mhz": 0,
                        "oc_sustained_boost": False,
                    })
                    _save_cfg(cfg, self_obj)
                    _th.Thread(target=_exit_game, args=(self_obj, False), daemon=True).start()
                    return _build_status(self_obj)

                if prof == "balanced":
                    mn, mx = _normalize_cpu_pair(hmin + round(span * 0.25), hmin + round(span * 0.65), cpu_c)
                    gm = _snap_g(rpn + round((rp0 - rpn) * 0.65))
                    cfg.update({
                        "power_balance_profile": "balanced",
                        "cpu_freq_enabled": bool(cpu_c.get("supported")),
                        "cpu_min_mhz": mn,
                        "cpu_max_mhz": mx,
                        "gpu_freq_boost": gm > 0,
                        "gpu_target_mhz": gm,
                        "oc_sustained_boost": True,
                    })
                elif prof == "cpu_focus":
                    mn, mx = _normalize_cpu_pair(hmin + round(span * 0.55), hmax, cpu_c)
                    gm = _snap_g(rpn + round((rp0 - rpn) * 0.45))
                    cfg.update({
                        "power_balance_profile": "cpu_focus",
                        "cpu_freq_enabled": bool(cpu_c.get("supported")),
                        "cpu_min_mhz": mn,
                        "cpu_max_mhz": mx,
                        "gpu_freq_boost": gm > 0,
                        "gpu_target_mhz": gm,
                        "oc_sustained_boost": True,
                    })
                elif prof == "gpu_focus":
                    mn, mx = _normalize_cpu_pair(hmin, hmin + round(span * 0.40), cpu_c)
                    gm = _snap_g(rp0)
                    cfg.update({
                        "power_balance_profile": "gpu_focus",
                        "cpu_freq_enabled": bool(cpu_c.get("supported")),
                        "cpu_min_mhz": mn,
                        "cpu_max_mhz": mx,
                        "gpu_freq_boost": gm > 0,
                        "gpu_target_mhz": gm,
                        "oc_sustained_boost": True,
                    })
                elif prof == "max_spec":
                    mn, mx = _normalize_cpu_pair(hmax, hmax, cpu_c)
                    gm = _snap_g(rp0)
                    cfg.update({
                        "power_balance_profile": "max_spec",
                        "cpu_freq_enabled": bool(cpu_c.get("supported")),
                        "cpu_min_mhz": mn,
                        "cpu_max_mhz": mx,
                        "gpu_freq_boost": gm > 0,
                        "gpu_target_mhz": gm,
                        "oc_sustained_boost": True,
                    })
                else:
                    return {"ok": False, "error": f"Unknown profile: {prof}"}

                _save_cfg(cfg, self_obj)
                if getattr(self_obj, "mode", "idle") == "game" or runtime["in_game"]:
                    runtime["thermal_state"] = "normal"
                    _th.Thread(target=_enter_game, args=(self_obj, False), daemon=True).start()
                else:
                    _th.Thread(target=_sync_cpu_if_needed, args=(self_obj, cfg), daemon=True).start()
                return _build_status(self_obj)

            if cmd == "pro_set_cpu_freq":
                cfg = _load_cfg(self_obj)
                try:
                    raw_min = int(req.get("min_mhz", 0) or 0)
                    raw_max = int(req.get("max_mhz", 0) or 0)
                except (TypeError, ValueError):
                    return {"ok": False, "error": _tr("Invalid MHz value")}
                mn, mx = _normalize_cpu_pair(raw_min, raw_max)
                cfg["cpu_min_mhz"] = mn
                cfg["cpu_max_mhz"] = mx
                cfg["cpu_freq_enabled"] = (mn > 0 or mx > 0)
                cfg["power_balance_profile"] = "custom"
                _save_cfg(cfg, self_obj)
                _sync_cpu_if_needed(self_obj, cfg)
                return _build_status(self_obj)

            if cmd == "pro_set":
                key = str(req.get("key", ""))
                val = req.get("value")
                cfg = _load_cfg(self_obj)
                if key not in cfg:
                    return {"ok": False, "error": f"Unknown key: {key}"}
                if key == "gpu_target_mhz":
                    gpu_c = _read_gpu_clocks()
                    steps = gpu_c.get("steps_mhz") or [0]
                    iv = int(val) if str(val).isdigit() else 0
                    if iv > 0 and len(steps) > 1:
                        iv = min([s for s in steps if s > 0], key=lambda s: abs(s - iv))
                    elif iv <= 0:
                        iv = 0
                    cfg["gpu_target_mhz"] = iv
                    cfg["gpu_freq_boost"] = iv > 0
                    cfg["power_balance_profile"] = "custom"
                elif key in ("cpu_min_mhz", "cpu_max_mhz"):
                    try:
                        iv = max(0, int(val))
                    except (TypeError, ValueError):
                        return {"ok": False, "error": "Invalid CPU MHz"}
                    cfg[key] = iv
                    mn, mx = _normalize_cpu_pair(int(cfg.get("cpu_min_mhz", 0)), int(cfg.get("cpu_max_mhz", 0)))
                    cfg["cpu_min_mhz"], cfg["cpu_max_mhz"] = mn, mx
                    cfg["power_balance_profile"] = "custom"
                elif key == "thermal_limit_c":
                    cfg["thermal_limit_c"] = max(70, min(92, int(val)))
                elif key == "power_balance_profile":
                    cfg[key] = str(val)
                else:
                    cfg[key] = bool(val)
                    if key == "gpu_freq_boost":
                        gpu_c = _read_gpu_clocks()
                        if cfg[key] and int(cfg.get("gpu_target_mhz", 0)) == 0:
                            cfg["gpu_target_mhz"] = _pick_balanced_gpu_mhz(gpu_c)
                        elif not cfg[key]:
                            cfg["gpu_target_mhz"] = 0
                _save_cfg(cfg, self_obj)

                if key == "gpu_force_render":
                    _set_flatpak_crocus(bool(cfg["gpu_force_render"]))
                elif key == "wine_force_opengl":
                    _set_wine_opengl(bool(cfg["wine_force_opengl"]))
                elif key in ("cpu_freq_enabled", "apply_cpu_on_idle"):
                    _th.Thread(target=_sync_cpu_if_needed, args=(self_obj, cfg), daemon=True).start()
                elif getattr(self_obj, "mode", "idle") == "game" or runtime["in_game"]:
                    runtime["thermal_state"] = "normal"
                    _th.Thread(target=_enter_game, args=(self_obj, False), daemon=True).start()
                return _build_status(self_obj)

            if cmd == "pro_apply_now":
                _enter_game(self_obj, is_transition=False)
                return _build_status(self_obj)
            if cmd == "pro_revert_now":
                _exit_game(self_obj, is_transition=True)
                if getattr(self_obj, "mode", "idle") == "game":
                    orig_handle(self_obj, {"cmd": "rollback"})
                return _build_status(self_obj)
            if cmd == "pro_kill_legacy":
                return {"ok": True, "killed": _kill_legacy()}
            if cmd == "pro_daemon_autostart":
                en = bool(req.get("enable", True))
                rc, _, err = _run(
                    ["systemctl", "--user", "enable" if en else "disable", "game-booster.service"],
                    timeout=5,
                )
                return {"ok": rc == 0, "enabled": en, "error": err}

        prev_mode = getattr(self_obj, "mode", "idle")
        pre_pp = None
        req_cmd = req.get("cmd") if isinstance(req, dict) else None
        if prev_mode != "game" and req_cmd in ("set_mode", "toggle_game", "launch_game") and getattr(self_obj, "power_profiles_available", None) and hasattr(self_obj, "_get_power_profile"):
            pre_pp = self_obj._get_power_profile(force=True)
        resp = orig_handle(self_obj, req)
        new_mode = getattr(self_obj, "mode", "idle")
        if new_mode != prev_mode:
            if new_mode == "game":
                if pre_pp in ("balanced", "power-saver", "performance"):
                    runtime["saved_pp"] = pre_pp
                def _delayed_enter() -> None:
                    _time.sleep(0.25)
                    if getattr(self_obj, "mode", "idle") == "game":
                        _enter_game(self_obj, is_transition=True)
                _th.Thread(target=_delayed_enter, daemon=True).start()
            elif prev_mode == "game":
                _th.Thread(target=_exit_game, args=(self_obj, True), daemon=True).start()
        return resp

    def _wrapped_rollback(self_obj):
        try:
            if orig_rollback is not None:
                return orig_rollback(self_obj)
        finally:
            if runtime["in_game"]:
                _exit_game(self_obj, is_transition=False)

    def _wrapped_serve(self_obj):
        _th.Thread(target=_watchdog, args=(self_obj,), daemon=True).start()
        try:
            return orig_serve(self_obj)
        finally:
            if runtime["in_game"]:
                _exit_game(self_obj, is_transition=False)

    GameBoosterDaemon.handle_request = _wrapped_handle
    GameBoosterDaemon.serve = _wrapped_serve
    if orig_rollback is not None:
        GameBoosterDaemon._rollback_locked = _wrapped_rollback


_gbp_install_daemon_hooks()
# === GB_PRO_DAEMON_END ===


if __name__ == "__main__":
    GameBoosterDaemon().serve()
