#!/usr/bin/env bash
set -euo pipefail

if [[ $EUID -eq 0 ]]; then
    echo "Jangan jalankan sebagai root! Jalankan sebagai user biasa: bash $0"
    exit 1
fi

BUILD_DIR="${HOME}/game-booster-pkg"
rm -rf "${BUILD_DIR}"
mkdir -p "${BUILD_DIR}"

echo "==> [1/6] Menulis daemon.py ..."
cat <<'DAEMON_EOF' > "${BUILD_DIR}/daemon.py"
#!/usr/bin/env python3
"""
Game Booster Daemon (CachyOS Linux + Niri Wayland + Intel i915 + ZRAM/HDD)
Ringan, Python stdlib murni (<15 MB RAM).
"""

from __future__ import annotations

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
        self._log("Game Booster daemon siap. Deep Boost Helper: " + ("AKTIF" if self.helper_ok else "nonaktif (mode aman)"))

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
                    self._log("Memulihkan state sesi sebelumnya (rollback aman)...")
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
                ["notify-send", "-a", "Game Booster", "-i", "game-booster", title, body],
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
                    self._log(f"Auto-sortir game .exe baru: {nice_name} ({exe_low})")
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
            self._log("Power profile -> performance (CPU burst siap)")

        if self.config.get("drop_caches_on_game", True) and self.helper_ok and self.saved_state["freed_cache_mb"] == 0.0:
            before = self._get_free_mem_mb()
            if self._call_helper("drop-caches"):
                time.sleep(0.15)
                after = self._get_free_mem_mb()
                freed = max(0.0, round(after - before, 1))
                self.saved_state["freed_cache_mb"] = freed
                self._log(f"Page cache HDD dibersihkan (+{freed} MB RAM lega)")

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
                self._log("GPU Intel i915 clock floor dinaikkan ke mode gaming")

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
            self._log("Rollback Game Mode selesai — sistem kembali normal.")

        if target_mode == "game":
            procs = self._iter_processes()
            game_pids = {pid for g in self.running_games for pid in g["pids"]}
            self.mode = "game"
            self.auto_active = not manual
            self._apply_game_boost(game_pids, procs)
            msg = f"Game Mode AKTIF ({reason})" if reason else "Game Mode AKTIF"
            self._notify("Game Booster Aktif", msg)
        elif target_mode == "coding":
            self.mode = "coding"
            self.auto_active = False
            self._set_power_profile("balanced")
            self._log("Berpindah ke Mode Coding & Server (Balanced)")
            self._notify("Game Booster", "Mode Coding & Server aktif")
        elif target_mode == "media":
            self.mode = "media"
            self.auto_active = False
            self._set_power_profile("power-saver")
            self._log("Berpindah ke Mode Nonton / Hemat Daya")
            self._notify("Game Booster", "Mode Nonton (adem & senyap) aktif")
        else:
            self.mode = "idle"
            self.auto_active = False
            self.active_game_id = None
            if prev != "idle":
                self._set_power_profile("balanced")
                self._log("Kembali ke Mode Balanced (Normal)")
                self._notify("Game Booster", "Kembali ke Mode Balanced")

    def scan_games_locked(self) -> tuple[int, int]:
        added = 0
        existing_keys = {
            (g.get("category", ""), g.get("exe_name", "").lower(), g.get("name", "").lower())
            for g in self.games
        }
        existing_names = {g.get("name", "").lower() for g in self.games}

        def add_unique(game: dict[str, Any]) -> None:
            nonlocal added
            key = (game["category"], game.get("exe_name", "").lower(), game["name"].lower())
            if key in existing_keys or game["name"].lower() in existing_names:
                return
            self.games.append(game)
            existing_keys.add(key)
            existing_names.add(game["name"].lower())
            added += 1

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

        for launcher_name, inst_root in [
            ("polymc", Path.home() / ".local/share/PolyMC/instances"),
            ("prismlauncher", Path.home() / ".local/share/PrismLauncher/instances"),
        ]:
            if inst_root.exists():
                for cfg in inst_root.glob("*/instance.cfg"):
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

        steamapps_dirs: set[Path] = set()
        for root in (Path.home() / ".local/share/Steam", Path.home() / ".steam/steam"):
            sa = root / "steamapps"
            if sa.exists():
                steamapps_dirs.add(sa)
                vdf = read_text(sa / "libraryfolders.vdf")
                for m in re.finditer(r'"path"\s+"([^"]+)"', vdf):
                    extra = Path(m.group(1)) / "steamapps"
                    if extra.exists():
                        steamapps_dirs.add(extra)

        ignored = {x.lower() for x in self.config.get("ignored_exes", DEFAULT_IGNORED_EXES)}
        for sa in steamapps_dirs:
            for acf in sa.glob("appmanifest_*.acf"):
                txt = read_text(acf)
                m_id = re.search(r'"appid"\s+"(\d+)"', txt)
                m_name = re.search(r'"name"\s+"([^"]+)"', txt)
                m_dir = re.search(r'"installdir"\s+"([^"]+)"', txt)
                if not (m_id and m_name):
                    continue
                appid, name = m_id.group(1), m_name.group(1)
                if any(skip in name.lower() for skip in ("proton ", "steam linux runtime", "steamworks common")):
                    continue
                install_dir = sa / "common" / (m_dir.group(1) if m_dir else name)
                exe_name = ""
                if install_dir.exists():
                    exes = [e for e in install_dir.glob("*.exe") if e.name.lower() not in ignored]
                    if exes:
                        exes.sort(key=lambda e: e.stat().st_size, reverse=True)
                        exe_name = exes[0].name.lower()
                patterns = [f"steamapps/common/{m_dir.group(1).lower()}"] if m_dir else [name.lower()]
                if exe_name:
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

        for raw_dir in self.config.get("scan_dirs", []):
            base = Path(os.path.expanduser(raw_dir))
            if not base.exists():
                continue
            for root_str, dirs, files in os.walk(base):
                root_p = Path(root_str)
                if len(root_p.relative_to(base).parts) > 3:
                    dirs[:] = []
                    continue
                if any(s in root_str.lower() for s in ("windows/system32", "windows/syswow64", "windows/winsxs")):
                    dirs[:] = []
                    continue
                for fname in files:
                    if not fname.lower().endswith(".exe"):
                        continue
                    fl = fname.lower()
                    if fl in ignored or fl.startswith(("unins", "vcredist", "vc_redist", "setup", "dxsetup")):
                        continue
                    full = root_p / fname
                    try:
                        if full.stat().st_size < 200 * 1024:
                            continue
                    except OSError:
                        continue
                    add_unique({
                        "id": f"exe-{uuid.uuid4().hex[:8]}",
                        "name": nice_exe_label(fname),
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
                    })

        if added > 0:
            self._save_games()
            self._log(f"Pemindaian selesai: +{added} game baru (total {len(self.games)}).")
        return added, len(self.games)

    def launch_game_locked(self, gid: str) -> tuple[bool, str]:
        game = next((g for g in self.games if g["id"] == gid), None)
        if game is None:
            return False, "Game tidak ditemukan."

        cmd_str = (game.get("launch_cmd") or "").strip()
        exec_path = (game.get("exec_path") or "").strip()
        cwd: str | None = None

        if cmd_str:
            args = shlex.split(cmd_str)
        elif exec_path:
            ep = Path(os.path.expanduser(exec_path))
            if not ep.exists():
                return False, f"File tidak ditemukan: {ep}"
            cwd = str(ep.parent)
            if ep.suffix.lower() == ".exe":
                if shutil.which("wine") is None:
                    return False, "Wine tidak terinstal untuk menjalankan file .exe ini."
                args = ["wine", str(ep)]
            else:
                args = [str(ep)]
        else:
            return False, "Game ini belum memiliki perintah atau file executable."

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
            self._log(f"Menjalankan game: {game['name']}")
            return True, f"Menjalankan {game['name']}"
        except OSError as exc:
            return False, f"Gagal menjalankan: {exc}"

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
                    return {"ok": False, "error": "Mode tidak valid"}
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
                    self._log("Pengaturan Booster diperbarui.")
                return {"ok": True, "config": self.config}

            if cmd == "add_game":
                g = req.get("game", {})
                if not isinstance(g, dict) or not g.get("name"):
                    return {"ok": False, "error": "Nama game wajib diisi."}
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
                self._log(f"Game ditambahkan manual: {item['name']}")
                return {"ok": True, "game": item}

            if cmd == "update_game":
                gid = req.get("id")
                patch = req.get("patch", {})
                for g in self.games:
                    if g["id"] == gid and isinstance(patch, dict):
                        g.update(patch)
                        self._save_games()
                        return {"ok": True}
                return {"ok": False, "error": "Game tidak ditemukan"}

            if cmd == "remove_game":
                gid = req.get("id")
                before = len(self.games)
                self.games = [g for g in self.games if g["id"] != gid]
                if len(self.games) < before:
                    self._save_games()
                    self._log(f"Game dihapus dari daftar ({gid}).")
                    return {"ok": True}
                return {"ok": False, "error": "Game tidak ditemukan"}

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
                    self._log(f"Mengirim SIGTERM ke {target['name']} ({killed} proses).")
                return {"ok": True, "killed": killed}

            if cmd == "rollback":
                self.set_mode_locked("idle", manual=True)
                self._rollback_locked()
                self.helper_ok = self._check_helper()
                self._log("Semua pengaturan sistem dikembalikan ke default.")
                return {"ok": True}

            return {"ok": False, "error": f"Perintah tidak dikenal: {cmd}"}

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

        if not self.games:
            with self.lock:
                self.scan_games_locked()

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


if __name__ == "__main__":
    GameBoosterDaemon().serve()
DAEMON_EOF

echo "==> [2/6] Menulis ui.py (Game Booster GUI GTK4) ..."
cat <<'UI_EOF' > "${BUILD_DIR}/ui.py"
#!/usr/bin/env python3
"""
Game Booster UI — Native GTK4 + Libadwaita + Cairo untuk CachyOS Linux (Niri Wayland).
"""

from __future__ import annotations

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
        return {"ok": False, "error": "Daemon belum berjalan"}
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
        super().__init__(transient_for=parent, modal=True, title="Tambah Game / .exe")
        self.set_default_size(480, 440)
        self.on_submit = on_submit

        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        box.set_margin_start(16)
        box.set_margin_end(16)

        grp = Adw.PreferencesGroup(title="Detail Game", description="Pilih file .exe / binary / perintah launcher.")
        self.name_row = Adw.EntryRow(title="Nama Game")
        self.path_row = Adw.EntryRow(title="Path Executable (.exe / .sh / binary)")
        self.cmd_row = Adw.EntryRow(title="Launch Command (opsional, timpa path)")
        self.pat_row = Adw.EntryRow(title="Kata Kunci Deteksi Proses (pisahkan koma)")

        self.cat_drop = Gtk.DropDown.new_from_strings(["exe", "minecraft", "roblox", "steam", "native", "custom"])
        cat_row = Adw.ActionRow(title="Kategori")
        cat_row.add_suffix(self.cat_drop)

        self.auto_row = Adw.SwitchRow(title="Aktifkan Mode Game Otomatis")
        self.auto_row.set_active(True)
        self.gm_row = Adw.SwitchRow(title="Gunakan gamemoderun saat dijalankan")
        self.gm_row.set_active(True)

        browse_btn = Gtk.Button(label="Pilih File...")
        browse_btn.connect("clicked", self._on_browse)
        self.path_row.add_suffix(browse_btn)

        for w in (self.name_row, self.path_row, self.cmd_row, self.pat_row, cat_row, self.auto_row, self.gm_row):
            grp.add(w)
        box.append(grp)

        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, halign=Gtk.Align.END)
        cancel_btn = Gtk.Button(label="Batal")
        cancel_btn.connect("clicked", lambda *_: self.close())
        save_btn = Gtk.Button(label="Simpan Game")
        save_btn.add_css_class("suggested-action")
        save_btn.connect("clicked", self._on_save)
        btns.append(cancel_btn)
        btns.append(save_btn)
        box.append(btns)

        scroll.set_child(box)
        self.set_child(scroll)

    def _on_browse(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileDialog(title="Pilih File Game / .exe")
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
        super().__init__(application=app, title="Game Booster")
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
                GLib.idle_add(self._set_toast, f"Scan selesai: +{res['added']} game baru (total {res['total']})")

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
        rollback_btn.set_tooltip_text("Kembalikan semua pengaturan ke normal")
        rollback_btn.connect("clicked", lambda *_: self._async_cmd({"cmd": "rollback"}))
        header.pack_end(rollback_btn)

        toolbar_view.add_top_bar(header)
        self.view_stack.add_titled_with_icon(self._build_tab_switch(), "switch", "Game Switch", "applications-games-symbolic")
        self.view_stack.add_titled_with_icon(self._build_tab_library(), "library", "Sortir Game", "view-list-symbolic")
        self.view_stack.add_titled_with_icon(self._build_tab_booster(), "booster", "Game Booster", "preferences-system-symbolic")
        self.view_stack.add_titled_with_icon(self._build_tab_system(), "system", "Sistem & Niri", "utilities-terminal-symbolic")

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
        self.hero_title = Gtk.Label(label="Game Booster — Balanced", xalign=0)
        self.hero_title.add_css_class("gm-title-lg")
        self.hero_sub = Gtk.Label(label="Menunggu deteksi game terdaftar atau file .exe Wine/Proton...", xalign=0, wrap=True)
        self.hero_sub.add_css_class("gm-dim")
        hero_text.append(self.hero_title)
        hero_text.append(self.hero_sub)

        self.quick_toggle_btn = Gtk.Button(label="Aktifkan Game Mode")
        self.quick_toggle_btn.add_css_class("suggested-action")
        self.quick_toggle_btn.set_valign(Gtk.Align.CENTER)
        self.quick_toggle_btn.connect("clicked", lambda *_: self._async_cmd({"cmd": "toggle_game"}))

        self.hero_card.append(hero_text)
        self.hero_card.append(self.quick_toggle_btn)
        root.append(self.hero_card)

        gauges_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, homogeneous=True)
        self.cpu_gauge = HardwareGauge("CPU • CELERON", "#22d3ee")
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
            ("idle", "Balanced\nNormal Harian"),
            ("coding", "Coding & Server\nEditor + Service"),
            ("media", "Nonton / Adem\nPower-Saver"),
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
        self.stat_cache = make_stat("Cache HDD Lega")
        self.stat_gpu_clk = make_stat("GPU Boost")
        self.stat_helper = make_stat("Deep Boost")
        root.append(stats_card)

        run_hdr = Gtk.Label(label="PROSES GAME TERDETEKSI SEKARANG", xalign=0)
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
        self.search_entry = Gtk.SearchEntry(placeholder_text="Cari nama game atau file .exe...", hexpand=True)
        self.search_entry.connect("search-changed", self._on_search_changed)

        self.sort_drop = Gtk.DropDown.new_from_strings([
            "Terakhir Dimainkan", "Nama (A–Z)", "Paling Sering", "Kategori / .exe Dulu",
        ])
        self.sort_drop.connect("notify::selected", self._on_sort_changed)

        scan_btn = Gtk.Button(label="Scan Ulang")
        scan_btn.set_tooltip_text("Scan Steam, PolyMC/Prism, Roblox Sober, dan folder .exe")
        scan_btn.connect("clicked", lambda *_: self._async_cmd({"cmd": "scan_games"}, refresh_games=True))

        add_btn = Gtk.Button(label="+ Tambah Game")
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
            ("all", "Semua"), ("exe", ".exe (Wine/Proton)"),
            ("minecraft", "Minecraft"), ("roblox", "Roblox"),
            ("steam", "Steam"), ("custom", "Custom"),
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

        self.lib_count_lbl.set_text(f"Menampilkan {len(items)} dari {len(self._games_cache)} game (termasuk auto-detect .exe)")

        if not items:
            empty = Gtk.Label(label="Belum ada game cocok. Klik 'Scan Ulang' atau '+ Tambah Game'.", xalign=0)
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
            auto_sw.set_tooltip_text("Otomatis masuk Game Mode saat game ini terbuka")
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
            del_btn.set_tooltip_text("Hapus dari daftar")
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
            row = Adw.SwitchRow(title=title, subtitle=subtitle)
            row.connect("notify::active", lambda r, _p, k=key: self._on_cfg_toggle(k, r.get_active()))
            self.cfg_switches[key] = row
            grp.add(row)

        g1 = Adw.PreferencesGroup(title="Deteksi Otomatis")
        make_switch(g1, "auto_mode_enabled", "Mode Game Otomatis", "Aktifkan booster seketika saat game terdeteksi.")
        make_switch(g1, "auto_detect_any_exe", "Deteksi Semua File .exe (Wine/Proton)", "Otomatis kenali game Windows baru di luar helper sistem Wine.")
        make_switch(g1, "auto_add_detected_exe", "Auto-Sortir .exe Baru ke Library", "Masukkan game .exe baru langsung ke tab Sortir Game.")
        make_switch(g1, "niri_fullscreen_on_game", "Auto Fullscreen Niri", "Kirim aksi fullscreen-window ke jendela aktif saat Game Mode mulai.")
        make_switch(g1, "notifications_enabled", "Notifikasi Desktop", "Tampilkan pemberitahuan saat berpindah mode.")
        root.append(g1)

        g2 = Adw.PreferencesGroup(title="Optimasi CPU, GPU &amp; RAM/HDD (CachyOS)")
        make_switch(g2, "power_profile_boost", "Boost Power Profile (CPU)", "Beralih ke performance (atau balanced jika CPU terbatas).")
        make_switch(g2, "renice_bg_enabled", "Tahan Proses Latar Belakang Berat", "Set nice +12 &amp; HDD idle I/O untuk browser/Electron saat main (butuh Deep Boost).")
        make_switch(g2, "boost_game_priority", "Prioritaskan Proses Game", "Set nice -5 &amp; prioritas I/O tinggi untuk proses game (butuh Deep Boost).")
        make_switch(g2, "gpu_freq_boost", "Kunci Clock GPU Intel i915", "Naikkan gt_min_freq_mhz saat game agar FPS lebih stabil (butuh Deep Boost).")
        make_switch(g2, "drop_caches_on_game", "Bersihkan Page Cache HDD Sekali", "Lakukan sync + drop_caches sebelum game jalan agar RAM lega (butuh Deep Boost).")
        make_switch(g2, "zram_tune_enabled", "Optimasi ZRAM (swappiness=150)", "Kompres RAM dingin lebih cepat ke ZRAM untuk ruang tekstur game (butuh Deep Boost).")
        make_switch(g2, "use_gamemoderun", "Gunakan gamemoderun Saat Launch", "Otomatis membungkus peluncuran game dengan GameMode.")
        make_switch(g2, "mesa_glthread", "Aktifkan mesa_glthread=true", "Berguna untuk game OpenGL (seperti Minecraft) pada Intel HD 500.")
        root.append(g2)

        g3 = Adw.PreferencesGroup(
            title="Daftar Proses &amp; Folder Scan",
            description="Pisahkan dengan koma. Niri, iNiR, PipeWire, Tailscale, dan Game Booster selalu dilindungi.",
        )
        self.hogs_row = Adw.EntryRow(title="Background Hogs")
        self.dirs_row = Adw.EntryRow(title="Folder Scan .exe")
        self.svcs_row = Adw.EntryRow(title="Stop User Service (opsional)")
        save_lists_btn = Gtk.Button(label="Simpan Daftar")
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
        self._set_toast("Daftar proses & folder scan disimpan.")

    def _build_tab_system(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        clamp = Adw.Clamp(maximum_size=900)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(16)
        root.set_margin_bottom(22)
        root.set_margin_start(16)
        root.set_margin_end(16)

        self.sys_helper_lbl = Gtk.Label(label="Status sistem: memeriksa...", xalign=0, wrap=True)
        self.sys_helper_lbl.add_css_class("gm-card")
        root.append(self.sys_helper_lbl)

        snippet = (
            "// Masukkan 2 baris ini ke dalam blok binds { ... } di ~/.config/niri/config.kdl\n"
            "Mod+G { spawn \"/usr/bin/game-booster-ctl\" \"toggle\"; }\n"
            "Mod+Shift+G { spawn \"/usr/bin/game-booster\"; }\n\n"
            "// Window rule mengambang (ditambahkan otomatis oleh game-booster-ctl integrate-niri)\n"
            "window-rule {\n"
            "    match app-id=\"id.yuda.GameBooster\"\n"
            "    open-floating true\n"
            "    default-column-width { fixed 960; }\n"
            "    default-window-height { fixed 690; }\n"
            "}"
        )
        g_niri = Adw.PreferencesGroup(title="Integrasi Keybind &amp; Floating Window Niri")
        lbl_snip = Gtk.Label(label=snippet, xalign=0, wrap=True, selectable=True)
        lbl_snip.add_css_class("gm-log")
        copy_btn = Gtk.Button(label="Salin Konfigurasi Niri")
        copy_btn.connect("clicked", lambda *_: self._copy_text(snippet, "Konfigurasi Niri disalin!"))
        g_niri.add(lbl_snip)
        root.append(g_niri)
        root.append(copy_btn)

        boost_cmd = (
            "sudo game-booster-setup-boost enable\n"
            "systemctl --user restart game-booster.service"
        )
        g_help = Adw.PreferencesGroup(
            title="Aktifkan Deep Boost (Opsional: GPU i915, Renice, I/O HDD, ZRAM &amp; Cache)",
            description="Jalankan di terminal fish untuk mengaktifkan helper root berizin terbatas:",
        )
        lbl_help = Gtk.Label(label=boost_cmd, xalign=0, selectable=True)
        lbl_help.add_css_class("gm-log")
        g_help.add(lbl_help)
        root.append(g_help)

        rm_cmd = "sudo pacman -Rns game-booster"
        g_rm = Adw.PreferencesGroup(
            title="Hapus Software (Uninstall Bersih)",
            description="Jalankan di terminal fish jika suatu saat ingin menghapus Game Booster:",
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
            self.hero_title.set_text("Daemon Game Booster Tidak Terhubung")
            self.hero_sub.set_text(st.get("error", "Menghubungkan ulang..."))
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
            tag = "Otomatis" if st.get("auto_active") else "Manual"
            self.hero_title.set_text(f"Game Mode Aktif ({tag}) — {gname}")
            self.hero_sub.set_text("CPU, RAM/ZRAM, dan GPU difokuskan untuk game. Keluar game akan mengembalikan sistem otomatis.")
            self.quick_toggle_btn.set_label("Matikan Game Mode")
        elif mode == "coding":
            self.status_pill.set_text("CODING & SERVER")
            self.status_pill.add_css_class("gm-pill-coding")
            self.hero_card.remove_css_class("gm-card-active")
            self.hero_title.set_text("Mode Coding & Server")
            self.hero_sub.set_text("Balanced profile untuk terminal, VSCodium, dan service latar belakang tetap stabil.")
            self.quick_toggle_btn.set_label("Aktifkan Game Mode")
        elif mode == "media":
            self.status_pill.set_text("MEDIA / HEMAT")
            self.status_pill.add_css_class("gm-pill-media")
            self.hero_card.remove_css_class("gm-card-active")
            self.hero_title.set_text("Mode Nonton / Hemat Daya")
            self.hero_sub.set_text("Power-saver aktif agar laptop adem & senyap saat memutar video.")
            self.quick_toggle_btn.set_label("Aktifkan Game Mode")
        else:
            self.status_pill.set_text("BALANCED")
            self.status_pill.add_css_class("gm-pill-idle")
            self.hero_card.remove_css_class("gm-card-active")
            self.hero_title.set_text("Game Booster — Siaga Otomatis")
            self.hero_sub.set_text("Membuka game terdaftar atau file .exe Wine/Proton akan memicu Game Mode seketika.")
            self.quick_toggle_btn.set_label("Aktifkan Game Mode")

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

        self.stat_bg_tuned.set_text(f"{br['tuned_bg_count']} proses")
        self.stat_cache.set_text(f"+{br['freed_cache_mb']:.0f} MB")
        self.stat_gpu_clk.set_text("AKTIF" if br["gpu_boosted"] else "Normal")
        self.stat_helper.set_text("AKTIF" if br["helper_ok"] else "Nonaktif")

        run_sig = tuple(sorted(f"{g['id']}:{int(g['rss_mb'])}" for g in running))
        new_run_ids = {g["id"] for g in running}
        if run_sig != self._running_sig:
            self._running_sig = run_sig
            while (ch := self.running_box.get_first_child()) is not None:
                self.running_box.remove(ch)
            if not running:
                lbl = Gtk.Label(label="Belum ada proses game yang sedang berjalan.", xalign=0)
                lbl.add_css_class("gm-dim")
                self.running_box.append(lbl)
            else:
                for g in running:
                    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                    txt = Gtk.Label(
                        label=f"{g['name']}  •  {g['category'].upper()}  •  RAM {g['rss_mb']:.0f} MB  •  PID {', '.join(map(str, g['pids'][:3]))}",
                        xalign=0, hexpand=True,
                    )
                    kbtn = Gtk.Button(label="Tutup Game")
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
            f"Power Profiles tersedia: {', '.join(br['power_profiles_available']) or 'tidak terdeteksi'}\n"
            f"GameMode (gamemoderun): {'TERSEDIA' if br['gamemoded_ok'] else 'Belum terpasang'}\n"
            f"ZRAM terdeteksi: {'YA' if m['has_zram'] else 'Tidak'}\n"
            f"Deep Boost Helper: {'AKTIF (Renice / GPU / ZRAM / Cache full reversible)' if br['helper_ok'] else 'BELUM AKTIF — jalankan perintah Deep Boost di bawah'}"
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
UI_EOF

echo "==> [3/6] Menulis helper.py, game-booster-ctl & game-booster-setup-boost ..."
cat <<'HELPER_EOF' > "${BUILD_DIR}/helper.py"
#!/usr/bin/env python3
"""Root-only minimal helper dengan strict validation untuk Game Booster."""

import os
import subprocess
import sys
from pathlib import Path


def read_int(path: Path) -> int | None:
    try:
        t = path.read_text().strip()
        return int(t) if t.isdigit() else None
    except OSError:
        return None


def find_intel_gt_dir() -> Path | None:
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
        if "-" in card.name:
            continue
        if (card / "gt_min_freq_mhz").exists() and (card / "gt_RP0_freq_mhz").exists():
            return card
        gt0 = card / "gt" / "gt0"
        if (gt0 / "rps_min_freq_mhz").exists() and (gt0 / "rps_RP0_freq_mhz").exists():
            return gt0
    return None


def cmd_gpu_boost(state: str) -> int:
    gt = find_intel_gt_dir()
    if gt is None:
        return 1
    is_rps = (gt / "rps_min_freq_mhz").exists()
    f_min = gt / ("rps_min_freq_mhz" if is_rps else "gt_min_freq_mhz")
    f_rp0 = gt / ("rps_RP0_freq_mhz" if is_rps else "gt_RP0_freq_mhz")
    f_rpn = gt / ("rps_RPn_freq_mhz" if is_rps else "gt_RPn_freq_mhz")
    f_max = gt / ("rps_max_freq_mhz" if is_rps else "gt_max_freq_mhz")

    rp0 = read_int(f_rp0)
    rpn = read_int(f_rpn)
    cur_max = read_int(f_max) or rp0
    if rp0 is None or rpn is None:
        return 1
    target = min(rp0, cur_max) if state == "on" else rpn
    if not (rpn <= target <= rp0):
        return 1
    f_min.write_text(str(target), encoding="utf-8")
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        return 2
    action = sys.argv[1]

    if action == "ping":
        print("ok")
        return 0

    if action == "renice" and len(sys.argv) == 4:
        pid, val = int(sys.argv[2]), int(sys.argv[3])
        if pid <= 2 or not (-10 <= val <= 19):
            return 2
        os.setpriority(os.PRIO_PROCESS, pid, val)
        return 0

    if action == "ionice" and len(sys.argv) == 5:
        pid, cls, lvl = int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
        if pid <= 2 or cls not in (1, 2, 3) or not (0 <= lvl <= 7):
            return 2
        return subprocess.run(
            ["ionice", "-c", str(cls), "-n", str(lvl), "-p", str(pid)], check=False
        ).returncode

    if action == "gpu-boost" and len(sys.argv) == 3 and sys.argv[2] in ("on", "off"):
        return cmd_gpu_boost(sys.argv[2])

    if action == "drop-caches":
        os.sync()
        Path("/proc/sys/vm/drop_caches").write_text("3\n", encoding="utf-8")
        return 0

    if action == "zram-tune" and len(sys.argv) >= 3:
        if sys.argv[2] == "on":
            Path("/proc/sys/vm/swappiness").write_text("150\n", encoding="utf-8")
            Path("/proc/sys/vm/page-cluster").write_text("0\n", encoding="utf-8")
            return 0
        if sys.argv[2] == "off" and len(sys.argv) == 5:
            sw, pc = int(sys.argv[3]), int(sys.argv[4])
            if not (0 <= sw <= 200 and 0 <= pc <= 3):
                return 2
            Path("/proc/sys/vm/swappiness").write_text(f"{sw}\n", encoding="utf-8")
            Path("/proc/sys/vm/page-cluster").write_text(f"{pc}\n", encoding="utf-8")
            return 0

    if action == "cpu-governor" and len(sys.argv) == 3:
        gov = sys.argv[2]
        if gov not in ("performance", "schedutil", "powersave", "ondemand"):
            return 2
        for path in Path("/sys/devices/system/cpu").glob("cpu[0-9]*/cpufreq/scaling_governor"):
            try:
                path.write_text(f"{gov}\n", encoding="utf-8")
            except OSError:
                pass
        return 0

    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError):
        sys.exit(1)
HELPER_EOF

cat <<'CTL_EOF' > "${BUILD_DIR}/game-booster-ctl"
#!/usr/bin/env python3
"""CLI ringan untuk mengontrol Game Booster di CachyOS Niri."""

import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/game-booster-{os.getuid()}")
SOCKET_PATH = RUNTIME_DIR / "game-booster.sock"


def send(payload: dict) -> dict:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(4.0)
    try:
        s.connect(str(SOCKET_PATH))
        s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        chunks = []
        while True:
            d = s.recv(65536)
            if not d:
                break
            chunks.append(d)
            if b"\n" in d:
                break
        return json.loads(b"".join(chunks).decode("utf-8"))
    finally:
        s.close()


def integrate_niri() -> None:
    cfg = Path.home() / ".config" / "niri" / "config.kdl"
    if not cfg.exists():
        print(f"File {cfg} tidak ditemukan — integrasi Niri dilewati.")
        return
    txt = cfg.read_text(encoding="utf-8", errors="ignore")
    if "id.yuda.GameBooster" in txt:
        print("Window rule Game Booster sudah ada di ~/.config/niri/config.kdl.")
    else:
        bak = cfg.with_name("config.kdl.bak.gamebooster")
        bak.write_text(txt, encoding="utf-8")
        rule = (
            "\n// --- Game Booster Floating Window ---\n"
            "window-rule {\n"
            '    match app-id="id.yuda.GameBooster"\n'
            "    open-floating true\n"
            "    default-column-width { fixed 960; }\n"
            "    default-window-height { fixed 690; }\n"
            "}\n"
        )
        cfg.write_text(txt.rstrip() + "\n" + rule, encoding="utf-8")
        if shutil.which("niri"):
            rc = subprocess.run(["niri", "validate"], capture_output=True, text=True, check=False)
            if rc.returncode != 0:
                cfg.write_text(bak.read_text(encoding="utf-8"), encoding="utf-8")
                print("Validasi Niri gagal; config dikembalikan dari backup.")
                if rc.stderr.strip():
                    print(rc.stderr.strip())
            else:
                subprocess.run(["niri", "msg", "action", "load-config-file"], check=False)
                print(f"Window rule Game Booster ditambahkan & Niri di-reload (backup: {bak.name}).")
        else:
            print(f"Window rule ditambahkan (backup: {bak.name}).")
    print("\nOpsional — masukkan 2 baris ini ke blok binds { ... } Niri/iNiR:")
    print('    Mod+G { spawn "/usr/bin/game-booster-ctl" "toggle"; }')
    print('    Mod+Shift+G { spawn "/usr/bin/game-booster"; }')


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "integrate-niri":
        integrate_niri()
        return
    if cmd == "gui":
        subprocess.Popen(["/usr/bin/game-booster"], start_new_session=True)
        return
    if cmd == "toggle":
        res = send({"cmd": "toggle_game"})
        print(f"Mode sekarang: {res.get('mode', '?').upper()}")
    elif cmd in ("game", "on"):
        res = send({"cmd": "set_mode", "mode": "game", "manual": True})
        print("Game Mode:", "AKTIF" if res.get("ok") else res.get("error"))
    elif cmd in ("idle", "balanced", "off"):
        res = send({"cmd": "set_mode", "mode": "idle", "manual": True})
        print("Balanced Mode:", "AKTIF" if res.get("ok") else res.get("error"))
    elif cmd == "coding":
        res = send({"cmd": "set_mode", "mode": "coding", "manual": True})
        print("Coding Mode:", "AKTIF" if res.get("ok") else res.get("error"))
    elif cmd == "media":
        res = send({"cmd": "set_mode", "mode": "media", "manual": True})
        print("Media Mode:", "AKTIF" if res.get("ok") else res.get("error"))
    elif cmd == "scan":
        res = send({"cmd": "scan_games"})
        print(f"Scan selesai: +{res.get('added', 0)} game baru (total {res.get('total', 0)})")
    elif cmd == "rollback":
        send({"cmd": "rollback"})
        print("Rollback selesai.")
    elif cmd == "json":
        print(json.dumps(send({"cmd": "status"}), ensure_ascii=False))
    elif cmd == "status":
        st = send({"cmd": "status"})
        if not st.get("ok"):
            print("Daemon error:", st.get("error"))
            sys.exit(1)
        m = st["metrics"]
        ag = st["active_game"]["name"] if st.get("active_game") else "-"
        print(
            f"Mode: {st['mode'].upper()} | Game: {ag} | "
            f"CPU: {m['cpu_pct']}% ({m['cpu_mhz']}MHz, {m['cpu_temp']}°C) | "
            f"RAM: {m['ram_used_gb']}/{m['ram_total_gb']}GB | "
            f"GPU: {m['gpu_pct']}% ({m['gpu_cur_mhz']}/{m['gpu_max_mhz']}MHz)"
        )
    else:
        print("Pakai: game-booster-ctl [status|json|gui|toggle|game|idle|coding|media|scan|rollback|integrate-niri]")


if __name__ == "__main__":
    main()
CTL_EOF

cat <<'SETUP_EOF' > "${BUILD_DIR}/game-booster-setup-boost"
#!/usr/bin/env bash
set -euo pipefail

ACTION="${1:-status}"
SUDOERS_FILE="/etc/sudoers.d/game-booster"
HELPER="/usr/lib/game-booster/helper.py"

case "$ACTION" in
    enable)
        if [[ $EUID -ne 0 ]]; then
            echo "Jalankan dengan sudo: sudo game-booster-setup-boost enable"
            exit 1
        fi
        TARGET_USER="${SUDO_USER:-}"
        if [[ -z "$TARGET_USER" || "$TARGET_USER" == "root" ]]; then
            echo "Jalankan lewat sudo dari user biasa, bukan langsung dari root."
            exit 1
        fi
        if [[ ! -f "$HELPER" ]]; then
            echo "Helper tidak ditemukan di ${HELPER}."
            exit 1
        fi
        printf '%s ALL=(root) NOPASSWD: %s\n' "$TARGET_USER" "$HELPER" > "$SUDOERS_FILE"
        chmod 0440 "$SUDOERS_FILE"
        if ! visudo -cf "$SUDOERS_FILE"; then
            rm -f "$SUDOERS_FILE"
            echo "Validasi sudoers gagal, dibatalkan."
            exit 1
        fi
        echo "Deep Boost aktif untuk user '${TARGET_USER}'."
        echo "Jalankan sebagai user biasa: systemctl --user restart game-booster.service"
        ;;
    disable)
        if [[ $EUID -ne 0 ]]; then
            echo "Jalankan dengan sudo: sudo game-booster-setup-boost disable"
            exit 1
        fi
        rm -f "$SUDOERS_FILE"
        echo "Deep Boost dinonaktifkan."
        echo "Jalankan sebagai user biasa: systemctl --user restart game-booster.service"
        ;;
    status)
        if [[ -f "$SUDOERS_FILE" ]]; then
            echo "Deep Boost: KONFIGURASI ADA (${SUDOERS_FILE})"
        else
            echo "Deep Boost: BELUM AKTIF (jalankan: sudo game-booster-setup-boost enable)"
        fi
        ;;
    *)
        echo "Pakai: game-booster-setup-boost [enable|disable|status]"
        exit 2
        ;;
esac
SETUP_EOF

echo "==> [4/6] Menulis aset ikon, .desktop, service & PKGBUILD ..."
cat <<'SVG_EOF' > "${BUILD_DIR}/game-booster.svg"
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#0f172a"/>
      <stop offset="100%" stop-color="#1e293b"/>
    </linearGradient>
    <linearGradient id="accent" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#10b981"/>
      <stop offset="100%" stop-color="#06b6d4"/>
    </linearGradient>
  </defs>
  <rect x="6" y="6" width="116" height="116" rx="28" fill="url(#bg)" stroke="#334155" stroke-width="3"/>
  <path d="M64 18 L100 32 V62 C100 84 84 102 64 110 C44 102 28 84 28 62 V32 Z" fill="#0b1220" stroke="url(#accent)" stroke-width="5"/>
  <path d="M70 36 L46 68 H62 L58 92 L82 60 H66 Z" fill="url(#accent)"/>
</svg>
SVG_EOF

cat <<'DESKTOP_EOF' > "${BUILD_DIR}/game-booster.desktop"
[Desktop Entry]
Name=Game Booster
GenericName=Game Mode Switcher
Comment=Auto .exe Game Mode, Hardware Monitor & Optimizer untuk CachyOS Niri
Exec=/usr/bin/game-booster
Icon=game-booster
Terminal=false
Type=Application
Categories=Game;Utility;System;
Keywords=game;booster;gamemode;fps;exe;niri;
StartupWMClass=id.yuda.GameBooster
DESKTOP_EOF

cat <<'SVC_EOF' > "${BUILD_DIR}/game-booster.service"
[Unit]
Description=Game Booster Daemon (CachyOS Niri)
After=graphical-session.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 /usr/lib/game-booster/daemon.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
SVC_EOF

cat <<'PKG_EOF' > "${BUILD_DIR}/PKGBUILD"
pkgname=game-booster
pkgver=1.0.0
pkgrel=2
pkgdesc="Game Booster & Auto .exe Session Switcher ringan untuk CachyOS Linux (Niri Wayland)"
arch=('any')
license=('MIT')
depends=(
    'python'
    'python-gobject'
    'gtk4'
    'libadwaita'
    'python-cairo'
    'libnotify'
    'power-profiles-daemon'
    'gamemode'
    'util-linux'
)
source=(
    'daemon.py'
    'ui.py'
    'helper.py'
    'game-booster-ctl'
    'game-booster-setup-boost'
    'game-booster.service'
    'game-booster.desktop'
    'game-booster.svg'
)
sha256sums=('SKIP' 'SKIP' 'SKIP' 'SKIP' 'SKIP' 'SKIP' 'SKIP' 'SKIP')

package() {
    install -Dm755 "${srcdir}/daemon.py" "${pkgdir}/usr/lib/game-booster/daemon.py"
    install -Dm755 "${srcdir}/ui.py" "${pkgdir}/usr/lib/game-booster/ui.py"
    install -Dm755 "${srcdir}/helper.py" "${pkgdir}/usr/lib/game-booster/helper.py"
    install -Dm755 "${srcdir}/game-booster-ctl" "${pkgdir}/usr/bin/game-booster-ctl"
    install -Dm755 "${srcdir}/game-booster-setup-boost" "${pkgdir}/usr/bin/game-booster-setup-boost"
    ln -sf /usr/lib/game-booster/ui.py "${pkgdir}/usr/bin/game-booster"
    install -Dm644 "${srcdir}/game-booster.service" "${pkgdir}/usr/lib/systemd/user/game-booster.service"
    install -Dm644 "${srcdir}/game-booster.desktop" "${pkgdir}/usr/share/applications/game-booster.desktop"
    install -Dm644 "${srcdir}/game-booster.svg" "${pkgdir}/usr/share/icons/hicolor/scalable/apps/game-booster.svg"
}
PKG_EOF

chmod +x "${BUILD_DIR}/daemon.py" "${BUILD_DIR}/ui.py" "${BUILD_DIR}/helper.py" \
         "${BUILD_DIR}/game-booster-ctl" "${BUILD_DIR}/game-booster-setup-boost"

echo "==> [5/6] Membangun & memasang paket Arch/CachyOS 'game-booster' ..."
# Bersihkan service lama jika sebelumnya pernah memakai nama niri-gamemode
if systemctl --user list-unit-files niri-gamemode.service >/dev/null 2>&1; then
    systemctl --user disable --now niri-gamemode.service >/dev/null 2>&1 || true
fi

cd "${BUILD_DIR}"
makepkg -fsic

echo "==> [6/6] Mengaktifkan daemon, integrasi window-rule Niri & scan game awal ..."
systemctl --user daemon-reload
systemctl --user enable --now game-booster.service
sleep 1
game-booster-ctl integrate-niri || true
game-booster-ctl scan || true

echo ""
echo "================================================================"
echo "  SELESAI! Software 'Game Booster' berhasil terpasang!"
echo "================================================================"
echo "  Buka aplikasi  : game-booster (atau cari 'Game Booster' di launcher)"
echo "  Cek status CLI : game-booster-ctl status"
echo "  Aktif DeepBoost: sudo game-booster-setup-boost enable && systemctl --user restart game-booster.service"
echo "  Uninstall      : sudo pacman -Rns game-booster"
echo "  File paket     : ${BUILD_DIR}/game-booster-1.0.0-1-any.pkg.tar.zst"
echo "================================================================"
