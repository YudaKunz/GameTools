"""Game Booster Pro v1.2.0 — Windows 10/11 Native Edition (Auto Hardware Spec Detection)
Copyright (c) 2026 Yuda Dev Software (Pembuat: Yuda)
Licensed under the MIT License. See LICENSE file.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

if sys.platform != "win32":
    raise SystemExit(
        "File ini khusus OS Windows 10/11 (Win32 API).\n"
        "Di CachyOS Linux, jalankan perintah: game-booster"
    )

import winreg

APP_NAME = "Game Booster Pro"
APP_VERSION = "1.2.0"
APP_DEV = "Yuda Dev Software"
APP_AUTHOR = "Yuda"
APP_COPYRIGHT = "© 2026 Yuda Dev Software"

LICENSE_TEXT = """MIT License

Copyright (c) 2026 Yuda Dev Software (Pembuat: Yuda)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE."""

CREATE_NO_WINDOW = 0x08000000

SUB_PROCESSOR = "54533251-82be-4824-96c1-47b60b740d00"
PROCTHROTTLEMIN = "893dee8e-2bef-41e0-89c6-b55d0929964c"
PROCTHROTTLEMAX = "bc5038f7-23e0-4960-96da-33abaf5935ec"
PROCFREQMAX = "75b0ae3f-bce0-45a7-8c89-c9611c25e100"
HIGH_PERF_SCHEME = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
GUID_RE = re.compile(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")

TH32CS_SNAPPROCESS = 0x00000002
PROCESS_SET_INFORMATION = 0x0200
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
IDLE_PRIORITY_CLASS = 0x00000040
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
NORMAL_PRIORITY_CLASS = 0x00000020
ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
HIGH_PRIORITY_CLASS = 0x00000080
INVALID_HANDLE = ctypes.c_void_p(-1).value

PRIORITY_LABELS = {
    IDLE_PRIORITY_CLASS: "Idle",
    BELOW_NORMAL_PRIORITY_CLASS: "BelowNormal",
    NORMAL_PRIORITY_CLASS: "Normal",
    ABOVE_NORMAL_PRIORITY_CLASS: "AboveNormal",
    HIGH_PRIORITY_CLASS: "High",
}

GAME_EXES = {
    "javaw.exe",
    "java.exe",
    "robloxplayerbeta.exe",
    "minecraft.windows.exe",
    "dnplayer.exe",
    "ld9boxheadless.exe",
    "buckshot roulette.exe",
}
BG_EXES = {
    "firefox.exe",
    "chrome.exe",
    "msedge.exe",
    "brave.exe",
    "vscodium.exe",
    "code.exe",
    "discord.exe",
}

APP_DIR = Path(os.environ.get("APPDATA", Path.home())) / "YudaDevGameBooster"
CFG_FILE = APP_DIR / "config.json"
STATE_FILE = APP_DIR / "active_state.json"

DEFAULT_CFG = {
    "calibrated_hw_sig": "",
    "auto_boost": True,
    "cpu_freq_enabled": False,
    "cpu_min_mhz": 0,
    "cpu_max_mhz": 0,
    "gpu_clock_lock_mhz": 0,
    "switch_high_perf": True,
    "boost_game_priority": True,
    "demote_bg_apps": True,
    "enable_win_game_mode": True,
    "gpu_high_perf_registry": True,
    "pause_admin_services": False,
}


class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_uint32),
        ("dwMemoryLoad", ctypes.c_uint32),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class PROCESSOR_POWER_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("Number", ctypes.c_uint32),
        ("MaxMhz", ctypes.c_uint32),
        ("CurrentMhz", ctypes.c_uint32),
        ("MhzLimit", ctypes.c_uint32),
        ("MaxIdleState", ctypes.c_uint32),
        ("CurrentIdleState", ctypes.c_uint32),
    ]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_uint32),
        ("cntUsage", ctypes.c_uint32),
        ("th32ProcessID", ctypes.c_uint32),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", ctypes.c_uint32),
        ("cntThreads", ctypes.c_uint32),
        ("th32ParentProcessID", ctypes.c_uint32),
        ("pcPriClassBase", ctypes.c_int32),
        ("dwFlags", ctypes.c_uint32),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


_k32 = ctypes.windll.kernel32
_powr = ctypes.windll.powrprof
_shell = ctypes.windll.shell32

_k32.GetSystemTimes.argtypes = [ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME)]
_k32.GetSystemTimes.restype = ctypes.c_int
_k32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
_k32.GlobalMemoryStatusEx.restype = ctypes.c_int
_k32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
_k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
_k32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
_k32.Process32FirstW.restype = ctypes.c_int
_k32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
_k32.Process32NextW.restype = ctypes.c_int
_k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
_k32.OpenProcess.restype = ctypes.c_void_p
_k32.CloseHandle.argtypes = [ctypes.c_void_p]
_k32.CloseHandle.restype = ctypes.c_int
_k32.GetPriorityClass.argtypes = [ctypes.c_void_p]
_k32.GetPriorityClass.restype = ctypes.c_uint32
_k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
_k32.SetPriorityClass.restype = ctypes.c_int
_k32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
_k32.QueryFullProcessImageNameW.restype = ctypes.c_int
_powr.CallNtPowerInformation.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32]
_powr.CallNtPowerInformation.restype = ctypes.c_long
_shell.IsUserAnAdmin.argtypes = []
_shell.IsUserAnAdmin.restype = ctypes.c_int


def is_admin() -> bool:
    try:
        return bool(_shell.IsUserAnAdmin())
    except OSError:
        return False


def run_cmd(args: list[str], timeout: int = 8) -> tuple[int, str]:
    try:
        r = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
        return r.returncode, (r.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def reg_get(root, subkey: str, name: str):
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ) as k:
            val, rtype = winreg.QueryValueEx(k, name)
            return val, rtype
    except OSError:
        return None, None


def reg_set(root, subkey: str, name: str, value, rtype: int) -> bool:
    try:
        with winreg.CreateKeyEx(root, subkey, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, rtype, value)
        return True
    except OSError:
        return False


def reg_del(root, subkey: str, name: str) -> None:
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except OSError:
        pass


def _ft_int(ft: FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def read_cpu_times() -> tuple[int, int]:
    idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
    if not _k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        return 0, 0
    total = _ft_int(kernel) + _ft_int(user)
    return total, _ft_int(idle)


def read_cpu_mhz() -> dict[str, int]:
    ncpu = max(1, os.cpu_count() or 1)
    arr = (PROCESSOR_POWER_INFORMATION * ncpu)()
    st = _powr.CallNtPowerInformation(11, None, 0, ctypes.byref(arr), ctypes.sizeof(arr))
    if st != 0:
        return {"cur": 0, "limit": 0, "max": 2400}
    cur = round(sum(x.CurrentMhz for x in arr) / ncpu)
    mx = max((x.MaxMhz for x in arr), default=2400)
    lim = max((x.MhzLimit for x in arr), default=mx)
    return {"cur": cur, "limit": lim, "max": mx}


def detect_hardware_specs() -> dict:
    cpu_name, _ = reg_get(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString")
    cpu_model = " ".join(str(cpu_name or "CPU Windows").split())
    mhz = read_cpu_mhz()
    hw_max = max(800, int(mhz.get("max") or 2400))
    hw_min = max(400, min(hw_max, (round(hw_max * 0.25) // 100) * 100 or 400))

    gpu_model = "GPU Standar Windows"
    disp_class = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    for idx in ("0000", "0001", "0002", "0003"):
        desc, _ = reg_get(winreg.HKEY_LOCAL_MACHINE, f"{disp_class}\\{idx}", "DriverDesc")
        if desc and "basic display" not in str(desc).lower():
            gpu_model = str(desc).strip()
            break

    gpu_lock_supported = False
    gpu_rpn, gpu_rp0 = 0, 0
    gpu_steps = [0]
    if shutil.which("nvidia-smi"):
        rc, out = run_cmd(
            ["nvidia-smi", "--query-gpu=name,clocks.min.graphics,clocks.max.graphics", "--format=csv,noheader,nounits"],
            timeout=4,
        )
        if rc == 0 and out:
            parts = [p.strip() for p in out.splitlines()[0].split(",")]
            if len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit():
                gpu_model = parts[0] or gpu_model
                gpu_rpn, gpu_rp0 = int(parts[1]), int(parts[2])
                if gpu_rp0 > gpu_rpn > 0:
                    gpu_lock_supported = True
                    step = max(100, ((gpu_rp0 - gpu_rpn) // 6 // 50) * 50)
                    st_list = [0] + list(range(gpu_rpn, gpu_rp0 + 1, step))
                    if gpu_rp0 not in st_list:
                        st_list.append(gpu_rp0)
                    gpu_steps = sorted(set(st_list))

    hw_sig = f"{cpu_model}|{hw_min}-{hw_max}|{gpu_model}|{gpu_rpn}-{gpu_rp0}"
    return {
        "hw_sig": hw_sig,
        "cpu_model": cpu_model,
        "cpu_hw_min": hw_min,
        "cpu_hw_max": hw_max,
        "gpu_model": gpu_model,
        "gpu_lock_supported": gpu_lock_supported,
        "gpu_rpn": gpu_rpn,
        "gpu_rp0": gpu_rp0,
        "gpu_steps": gpu_steps,
    }


def _snap_win_mhz(val: int, hmin: int, hmax: int) -> int:
    clamped = max(hmin, min(int(val), hmax))
    step = 100 if (hmax - hmin) >= 1200 else 50
    snapped = hmin + round((clamped - hmin) / step) * step
    return max(hmin, min(snapped, hmax))


def build_dynamic_cpu_presets(hmin: int, hmax: int) -> list[tuple[str, int | None, int | None]]:
    span = max(0, hmax - hmin)
    p1_hi = _snap_win_mhz(hmin + round(span * 0.20), hmin, hmax)
    p2_hi = _snap_win_mhz(hmin + round(span * 0.40), hmin, hmax)
    p3_lo = _snap_win_mhz(hmin + round(span * 0.25), hmin, hmax)
    p3_hi = _snap_win_mhz(hmin + round(span * 0.65), hmin, hmax)
    p4_lo = _snap_win_mhz(hmin + round(span * 0.45), hmin, hmax)
    p4_hi = _snap_win_mhz(hmin + round(span * 0.85), hmin, hmax)
    p5_lo = _snap_win_mhz(hmin + round(span * 0.65), hmin, hmax)
    p5_hi = _snap_win_mhz(hmin + round(span * 0.95), hmin, hmax)
    return [
        (f"Dinamis ({hmin}-{hmax} MHz • Default OS)", 0, 0),
        (f"Sangat Rendah / Dingin ({hmin}-{p1_hi} MHz)", hmin, p1_hi),
        (f"Rendah Hemat Daya ({hmin}-{p2_hi} MHz)", hmin, p2_hi),
        (f"Seimbang ({p3_lo}-{p3_hi} MHz)", p3_lo, p3_hi),
        (f"Tinggi Gaming ({p4_lo}-{p4_hi} MHz)", p4_lo, p4_hi),
        (f"Performa Tinggi ({p5_lo}-{p5_hi} MHz)", p5_lo, p5_hi),
        (f"Maksimal Penuh ({hmax}-{hmax} MHz)", hmax, hmax),
        ("Kustom (Angka Sendiri)", None, None),
    ]


def read_ram_gb() -> dict[str, float]:
    ms = MEMORYSTATUSEX()
    ms.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not _k32.GlobalMemoryStatusEx(ctypes.byref(ms)):
        return {"used": 0.0, "total": 0.0, "pct": 0.0}
    tot = ms.ullTotalPhys / (1024**3)
    avail = ms.ullAvailPhys / (1024**3)
    used = max(0.0, tot - avail)
    pct = (used / tot * 100.0) if tot > 0 else 0.0
    return {"used": used, "total": tot, "pct": pct}


def get_exe_path(pid: int) -> str | None:
    h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
    if not h:
        return None
    try:
        buf_len = ctypes.c_uint32(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(buf_len)):
            return buf.value
        return None
    finally:
        _k32.CloseHandle(h)


def list_target_procs() -> tuple[list[dict], list[dict]]:
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE or not snap:
        return [], []
    games, bgs = [], []
    me = os.getpid()
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = _k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            pid = int(pe.th32ProcessID)
            exe = pe.szExeFile.lower()
            if pid > 4 and pid != me:
                if exe in GAME_EXES or exe in BG_EXES:
                    prio = NORMAL_PRIORITY_CLASS
                    h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
                    if h:
                        try:
                            val = int(_k32.GetPriorityClass(h))
                            if val:
                                prio = val
                        finally:
                            _k32.CloseHandle(h)
                    item = {"pid": pid, "exe": pe.szExeFile, "prio": prio}
                    (games if exe in GAME_EXES else bgs).append(item)
            ok = _k32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        _k32.CloseHandle(snap)
    return games, bgs


def set_proc_priority(pid: int, prio_class: int) -> bool:
    h = _k32.OpenProcess(PROCESS_SET_INFORMATION | PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
    if not h:
        return False
    try:
        return bool(_k32.SetPriorityClass(h, prio_class))
    finally:
        _k32.CloseHandle(h)


def get_active_scheme() -> str | None:
    rc, out = run_cmd(["powercfg", "/getactivescheme"])
    if rc != 0:
        return None
    m = GUID_RE.search(out)
    return m.group(1) if m else None


def has_power_scheme(guid: str) -> bool:
    rc, out = run_cmd(["powercfg", "/list"])
    return rc == 0 and guid.lower() in out.lower()


def query_proc_setting(setting_guid: str) -> tuple[int, int] | None:
    rc, out = run_cmd(["powercfg", "/q", "SCHEME_CURRENT", SUB_PROCESSOR, setting_guid])
    if rc != 0:
        return None
    hex_vals = re.findall(r"0x([0-9a-fA-F]{8})", out)
    if len(hex_vals) < 2:
        return None
    return int(hex_vals[-2], 16), int(hex_vals[-1], 16)


def set_proc_setting(setting_guid: str, ac_val: int, dc_val: int | None = None) -> None:
    dval = ac_val if dc_val is None else dc_val
    run_cmd(["powercfg", "/setacvalueindex", "SCHEME_CURRENT", SUB_PROCESSOR, setting_guid, str(int(ac_val))])
    run_cmd(["powercfg", "/setdcvalueindex", "SCHEME_CURRENT", SUB_PROCESSOR, setting_guid, str(int(dval))])


def apply_powercfg_active() -> None:
    run_cmd(["powercfg", "/setactive", "SCHEME_CURRENT"])


def service_is_running(name: str) -> bool:
    rc, out = run_cmd(["sc", "query", name], timeout=4)
    return rc == 0 and bool(re.search(r":\s*4\s+\S+", out))


def load_cfg(hw: dict) -> dict:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    cfg = dict(DEFAULT_CFG)
    if CFG_FILE.is_file():
        try:
            raw = json.loads(CFG_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update({k: raw[k] for k in cfg if k in raw})
        except (OSError, ValueError):
            pass

    if cfg.get("calibrated_hw_sig") != hw["hw_sig"]:
        hmin, hmax = hw["cpu_hw_min"], hw["cpu_hw_max"]
        if cfg["cpu_min_mhz"] > 0:
            cfg["cpu_min_mhz"] = max(hmin, min(int(cfg["cpu_min_mhz"]), hmax))
        if cfg["cpu_max_mhz"] > 0:
            cfg["cpu_max_mhz"] = max(max(hmin, cfg["cpu_min_mhz"]), min(int(cfg["cpu_max_mhz"]), hmax))
        if not hw["gpu_lock_supported"]:
            cfg["gpu_clock_lock_mhz"] = 0
        elif cfg["gpu_clock_lock_mhz"] > 0:
            steps = [s for s in hw["gpu_steps"] if s > 0]
            cfg["gpu_clock_lock_mhz"] = min(steps, key=lambda s: abs(s - int(cfg["gpu_clock_lock_mhz"]))) if steps else 0
        cfg["calibrated_hw_sig"] = hw["hw_sig"]
        save_cfg(cfg)
    return cfg


def save_cfg(cfg: dict) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CFG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(CFG_FILE)


class GpuSensorThread(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.pct: float | None = None
        self.source = "Memuat..."
        self._proc: subprocess.Popen | None = None

    def stop(self) -> None:
        self.stop_event.set()
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except OSError:
                pass

    def read(self) -> tuple[float | None, str]:
        with self.lock:
            return self.pct, self.source

    def run(self) -> None:
        try:
            self._proc = subprocess.Popen(
                ["typeperf", r"\GPU Engine(*_engtype_3D)\Utilization Percentage", "-si", "2"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                creationflags=CREATE_NO_WINDOW,
            )
            got_data = False
            while not self.stop_event.is_set():
                line = self._proc.stdout.readline() if self._proc.stdout else ""
                if not line:
                    break
                s = line.strip()
                if not s or "PDH-CSV" in s or not s.startswith('"'):
                    continue
                parts = [p.strip().strip('"') for p in s.split(",")]
                if len(parts) < 2:
                    continue
                total = 0.0
                valid = False
                for p in parts[1:]:
                    try:
                        total += float(p)
                        valid = True
                    except ValueError:
                        pass
                if valid:
                    got_data = True
                    with self.lock:
                        self.pct = max(0.0, min(100.0, total))
                        self.source = "Windows 3D Engine (typeperf)"
            if got_data:
                return
        except OSError:
            pass

        ps_cmd = (
            "(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine "
            "| Where-Object { $_.Name -like '*engtype_3D' } "
            "| Measure-Object -Property UtilizationPercentage -Sum).Sum"
        )
        while not self.stop_event.is_set():
            rc, out = run_cmd(["powershell", "-NoProfile", "-Command", ps_cmd], timeout=6)
            if rc == 0 and out:
                try:
                    val = float(out.splitlines()[-1].strip().replace(",", "."))
                    with self.lock:
                        self.pct = max(0.0, min(100.0, val))
                        self.source = "Windows 3D Engine (CIM)"
                except ValueError:
                    with self.lock:
                        self.pct = None
                        self.source = "Tidak tersedia"
            else:
                with self.lock:
                    self.pct = None
                    self.source = "Tidak tersedia"
            self.stop_event.wait(4.0)


class BoostEngine:
    def __init__(self, log_fn, hw: dict) -> None:
        self.lock = threading.Lock()
        self.active = False
        self.admin = is_admin()
        self.log = log_fn
        self.hw = hw
        self.hw_min_mhz = hw["cpu_hw_min"]
        self.hw_max_mhz = hw["cpu_hw_max"]

    def recover_if_dirty(self) -> None:
        if STATE_FILE.is_file():
            self.log("Menemukan state boost sisa sebelumnya — melakukan rollback otomatis...")
            self.revert()

    def apply(self, cfg: dict, games: list[dict], bgs: list[dict]) -> None:
        with self.lock:
            saved = {}
            if STATE_FILE.is_file():
                try:
                    saved = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    saved = {}
            if not saved:
                saved = {
                    "orig_scheme": get_active_scheme(),
                    "proc_min": query_proc_setting(PROCTHROTTLEMIN),
                    "proc_max": query_proc_setting(PROCTHROTTLEMAX),
                    "proc_freq_max": query_proc_setting(PROCFREQMAX),
                    "game_mode": reg_get(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\GameBar", "AutoGameModeEnabled")[0],
                    "gpu_prefs": {},
                    "nvidia_locked": False,
                    "boosted_pids": {},
                    "demoted_pids": {},
                    "paused_services": [],
                }

            if cfg.get("switch_high_perf") and has_power_scheme(HIGH_PERF_SCHEME):
                run_cmd(["powercfg", "/setactive", HIGH_PERF_SCHEME])

            if cfg.get("cpu_freq_enabled"):
                mn = int(cfg.get("cpu_min_mhz", 0) or 0)
                mx = int(cfg.get("cpu_max_mhz", 0) or 0)
                pmin = 5 if mn <= 0 else max(5, min(100, round(mn * 100 / self.hw_max_mhz)))
                pmax = 100 if mx <= 0 else max(pmin, min(100, round(mx * 100 / self.hw_max_mhz)))
                set_proc_setting(PROCTHROTTLEMIN, pmin, pmin)
                set_proc_setting(PROCTHROTTLEMAX, pmax, pmax)
                freq_cap = 0 if (mx <= 0 or mx >= self.hw_max_mhz) else mx
                set_proc_setting(PROCFREQMAX, freq_cap, freq_cap)
                apply_powercfg_active()
            elif saved.get("proc_min") is not None:
                set_proc_setting(PROCTHROTTLEMIN, saved["proc_min"][0], saved["proc_min"][1])
                if saved.get("proc_max"):
                    set_proc_setting(PROCTHROTTLEMAX, saved["proc_max"][0], saved["proc_max"][1])
                if saved.get("proc_freq_max"):
                    set_proc_setting(PROCFREQMAX, saved["proc_freq_max"][0], saved["proc_freq_max"][1])
                apply_powercfg_active()

            gmhz = int(cfg.get("gpu_clock_lock_mhz", 0) or 0)
            if self.hw["gpu_lock_supported"] and gmhz > 0:
                rc, _ = run_cmd(["nvidia-smi", "-lgc", f"{gmhz},{self.hw['gpu_rp0']}"], timeout=4)
                if rc == 0:
                    saved["nvidia_locked"] = True
            elif saved.get("nvidia_locked") and shutil.which("nvidia-smi"):
                run_cmd(["nvidia-smi", "-rgc"], timeout=4)
                saved["nvidia_locked"] = False

            if cfg.get("enable_win_game_mode"):
                reg_set(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\GameBar", "AutoGameModeEnabled", 1, winreg.REG_DWORD)

            if cfg.get("boost_game_priority"):
                for g in games:
                    k = str(g["pid"])
                    if k not in saved["boosted_pids"]:
                        saved["boosted_pids"][k] = [g["exe"], g["prio"]]
                    set_proc_priority(g["pid"], HIGH_PRIORITY_CLASS)
            if cfg.get("gpu_high_perf_registry"):
                sub = r"Software\Microsoft\DirectX\UserGpuPreferences"
                for g in games:
                    exe_path = get_exe_path(g["pid"])
                    if exe_path and exe_path not in saved["gpu_prefs"]:
                        old_v, _ = reg_get(winreg.HKEY_CURRENT_USER, sub, exe_path)
                        saved["gpu_prefs"][exe_path] = old_v
                    if exe_path:
                        reg_set(winreg.HKEY_CURRENT_USER, sub, exe_path, "GpuPreference=2;", winreg.REG_SZ)

            if cfg.get("demote_bg_apps"):
                for b in bgs:
                    k = str(b["pid"])
                    if k not in saved["demoted_pids"]:
                        saved["demoted_pids"][k] = [b["exe"], b["prio"]]
                    set_proc_priority(b["pid"], BELOW_NORMAL_PRIORITY_CLASS)

            if cfg.get("pause_admin_services") and self.admin:
                for svc in ("WSearch", "SysMain"):
                    if svc not in saved["paused_services"] and service_is_running(svc):
                        rc, _ = run_cmd(["net", "stop", svc], timeout=12)
                        if rc == 0:
                            saved["paused_services"].append(svc)

            APP_DIR.mkdir(parents=True, exist_ok=True)
            tmp = STATE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(saved, indent=2), encoding="utf-8")
            tmp.replace(STATE_FILE)
            was_active = self.active
            self.active = True
            if not was_active:
                self.log(
                    f"Boost AKTIF | Games={len(games)} | BG diredam={len(bgs)} | "
                    f"CPU cap={'ON' if cfg.get('cpu_freq_enabled') else 'AUTO'}"
                )

    def revert(self) -> None:
        with self.lock:
            if not STATE_FILE.is_file():
                self.active = False
                return
            try:
                saved = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                saved = {}

            if saved.get("nvidia_locked") and shutil.which("nvidia-smi"):
                run_cmd(["nvidia-smi", "-rgc"], timeout=4)

            if saved.get("proc_min"):
                set_proc_setting(PROCTHROTTLEMIN, saved["proc_min"][0], saved["proc_min"][1])
            if saved.get("proc_max"):
                set_proc_setting(PROCTHROTTLEMAX, saved["proc_max"][0], saved["proc_max"][1])
            if saved.get("proc_freq_max"):
                set_proc_setting(PROCFREQMAX, saved["proc_freq_max"][0], saved["proc_freq_max"][1])
            apply_powercfg_active()

            if saved.get("orig_scheme"):
                run_cmd(["powercfg", "/setactive", saved["orig_scheme"]])

            gb_key = r"Software\Microsoft\GameBar"
            if saved.get("game_mode") is None:
                reg_del(winreg.HKEY_CURRENT_USER, gb_key, "AutoGameModeEnabled")
            else:
                reg_set(winreg.HKEY_CURRENT_USER, gb_key, "AutoGameModeEnabled", int(saved["game_mode"]), winreg.REG_DWORD)

            gpu_key = r"Software\Microsoft\DirectX\UserGpuPreferences"
            for exe_path, old_v in (saved.get("gpu_prefs") or {}).items():
                if old_v is None:
                    reg_del(winreg.HKEY_CURRENT_USER, gpu_key, exe_path)
                else:
                    reg_set(winreg.HKEY_CURRENT_USER, gpu_key, exe_path, str(old_v), winreg.REG_SZ)

            for bucket in ("boosted_pids", "demoted_pids"):
                for k, meta in (saved.get(bucket) or {}).items():
                    if k.isdigit() and isinstance(meta, list) and len(meta) == 2:
                        pid = int(k)
                        exe_path = get_exe_path(pid)
                        if exe_path and Path(exe_path).name.lower() == str(meta[0]).lower():
                            set_proc_priority(pid, int(meta[1]))

            if self.admin:
                for svc in saved.get("paused_services") or []:
                    run_cmd(["net", "start", svc], timeout=12)

            STATE_FILE.unlink(missing_ok=True)
            self.active = False
            self.log("Boost NONAKTIF — power plan, CPU/GPU MHz, registry & prioritas dikembalikan.")


class GameBoosterWinApp:
    def __init__(self) -> None:
        self.hw = detect_hardware_specs()
        self.cpu_presets = build_dynamic_cpu_presets(self.hw["cpu_hw_min"], self.hw["cpu_hw_max"])
        self.cfg = load_cfg(self.hw)
        self.stop_event = threading.Event()
        self.data_lock = threading.Lock()
        self.snapshot: dict = {
            "cpu_pct": 0.0,
            "cpu_cur": 0,
            "cpu_lim": 0,
            "cpu_max": self.hw["cpu_hw_max"],
            "ram_used": 0.0,
            "ram_tot": 0.0,
            "ram_pct": 0.0,
            "gpu_pct": None,
            "gpu_src": "Memuat...",
            "scheme": "-",
            "games": [],
            "bgs": [],
            "logs": [],
        }
        self.manual_boost = False
        self.gpu_sensor = GpuSensorThread()
        self.engine = BoostEngine(self.add_log, self.hw)

        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} v{APP_VERSION} — {APP_DEV}")
        self.root.geometry("700x590")
        self.root.minsize(640, 520)
        self.root.configure(bg="#11151d")
        self._build_style()
        self._build_ui()

        self.gpu_sensor.start()
        self.worker = threading.Thread(target=self._poll_loop, daemon=True)
        self.worker.start()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(900, self._ui_tick)

    def add_log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        with self.data_lock:
            self.snapshot["logs"].append(f"[{ts}] {msg}")
            self.snapshot["logs"] = self.snapshot["logs"][-40:]

    def _build_style(self) -> None:
        st = ttk.Style(self.root)
        st.theme_use("clam")
        st.configure(".", background="#11151d", foreground="#e6edf3", font=("Segoe UI", 9))
        st.configure("Card.TFrame", background="#1a2130")
        st.configure("CardTitle.TLabel", background="#1a2130", foreground="#8ea0bc", font=("Segoe UI", 9, "bold"))
        st.configure("CardVal.TLabel", background="#1a2130", foreground="#ffffff", font=("Segoe UI", 16, "bold"))
        st.configure("CardSub.TLabel", background="#1a2130", foreground="#9cb0cc", font=("Segoe UI", 8))
        st.configure("TNotebook", background="#11151d", borderwidth=0)
        st.configure("TNotebook.Tab", background="#1a2130", foreground="#c9d4e5", padding=(14, 7))
        st.map("TNotebook.Tab", background=[("selected", "#2a64d9")], foreground=[("selected", "#ffffff")])
        st.configure("Accent.TButton", background="#2a64d9", foreground="#ffffff", padding=(10, 6))
        st.map("Accent.TButton", background=[("active", "#3673ee")])
        st.configure("TCheckbutton", background="#11151d", foreground="#e6edf3")

    def _build_ui(self) -> None:
        hdr = tk.Frame(self.root, bg="#161d2b", padx=14, pady=10)
        hdr.pack(fill="x")
        tk.Label(
            hdr,
            text=f"{APP_NAME} v{APP_VERSION}",
            bg="#161d2b",
            fg="#ffffff",
            font=("Segoe UI", 12, "bold"),
        ).pack(side="left")
        priv = "ADMIN" if self.engine.admin else "USER (tanpa Admin)"
        tk.Label(
            hdr,
            text=f"by {APP_DEV}  •  {priv}",
            bg="#161d2b",
            fg="#7da6f7" if self.engine.admin else "#f0b75e",
            font=("Segoe UI", 9),
        ).pack(side="right")

        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=10, pady=8)

        # ---- Tab 1: Dashboard ----
        t_dash = ttk.Frame(nb, padding=10)
        nb.add(t_dash, text="Dashboard Realtime")

        cards = tk.Frame(t_dash, bg="#11151d")
        cards.pack(fill="x", pady=(0, 8))
        for i in range(3):
            cards.columnconfigure(i, weight=1)

        self.lbl_cpu = self._make_card(cards, 0, "CPU LOAD")
        self.lbl_ram = self._make_card(cards, 1, "RAM REAL")
        self.lbl_gpu = self._make_card(cards, 2, "GPU 3D LOAD")

        ctrl = tk.Frame(t_dash, bg="#1a2130", padx=12, pady=10)
        ctrl.pack(fill="x", pady=(0, 8))
        self.lbl_mode = tk.Label(
            ctrl,
            text="Status: IDLE (Sensor Realtime Aktif)",
            bg="#1a2130",
            fg="#9cb0cc",
            font=("Segoe UI", 10, "bold"),
        )
        self.lbl_mode.pack(side="left")
        self.btn_toggle = ttk.Button(ctrl, text="Aktifkan Boost Sekarang", style="Accent.TButton", command=self._toggle_manual)
        self.btn_toggle.pack(side="right")

        self.lbl_game = tk.Label(
            t_dash,
            text="Game aktif: (belum terdeteksi)",
            bg="#11151d",
            fg="#d0d9e8",
            anchor="w",
            font=("Segoe UI", 9),
        )
        self.lbl_game.pack(fill="x", pady=(0, 4))

        gpu_hw_note = (
            f"GPU: {self.hw['gpu_model']} ({self.hw['gpu_rpn']}-{self.hw['gpu_rp0']} MHz via nvidia-smi)"
            if self.hw["gpu_lock_supported"]
            else f"GPU: {self.hw['gpu_model']} (pakai High-Perf registry + kontrol daya CPU)"
        )
        self.lbl_note = tk.Label(
            t_dash,
            text=f"Hardware Terdeteksi: {self.hw['cpu_model']} ({self.hw['cpu_hw_min']}-{self.hw['cpu_hw_max']} MHz) • {gpu_hw_note}",
            bg="#11151d",
            fg="#7f91ad",
            anchor="w",
            wraplength=650,
            justify="left",
            font=("Segoe UI", 8),
        )
        self.lbl_note.pack(fill="x", pady=(0, 6))

        self.txt_log = tk.Text(
            t_dash,
            height=10,
            bg="#0c0f16",
            fg="#b7c7de",
            insertbackground="#ffffff",
            relief="flat",
            font=("Consolas", 9),
            state="disabled",
        )
        self.txt_log.pack(fill="both", expand=True)

        # ---- Tab 2: Pengaturan ----
        t_cfg = ttk.Frame(nb, padding=12)
        nb.add(t_cfg, text="Pengaturan CPU & GPU")

        hw_banner = tk.Frame(t_cfg, bg="#162033", padx=10, pady=7)
        hw_banner.pack(fill="x", pady=(0, 8))
        tk.Label(
            hw_banner,
            text=f"Spesifikasi Terdeteksi: {self.hw['cpu_model']} ({self.hw['cpu_hw_min']}–{self.hw['cpu_hw_max']} MHz)",
            bg="#162033",
            fg="#9ec1ff",
            font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w")
        tk.Label(
            hw_banner,
            text=gpu_hw_note,
            bg="#162033",
            fg="#b5c7e3",
            font=("Segoe UI", 8),
        ).pack(anchor="w")

        self.var_auto = tk.BooleanVar(value=self.cfg["auto_boost"])
        self.var_cpu_en = tk.BooleanVar(value=self.cfg["cpu_freq_enabled"])
        self.var_hp = tk.BooleanVar(value=self.cfg["switch_high_perf"])
        self.var_prio = tk.BooleanVar(value=self.cfg["boost_game_priority"])
        self.var_bg = tk.BooleanVar(value=self.cfg["demote_bg_apps"])
        self.var_gm = tk.BooleanVar(value=self.cfg["enable_win_game_mode"])
        self.var_gpureg = tk.BooleanVar(value=self.cfg["gpu_high_perf_registry"])
        self.var_svc = tk.BooleanVar(value=self.cfg["pause_admin_services"])

        ttk.Checkbutton(t_cfg, text="Auto-Boost otomatis saat game (.exe) berjalan", variable=self.var_auto, command=self._save_ui_cfg).pack(anchor="w", pady=2)
        ttk.Checkbutton(t_cfg, text="Aktifkan batas manual CPU MHz saat Boost (powercfg)", variable=self.var_cpu_en, command=self._save_ui_cfg).pack(anchor="w", pady=2)

        frow = tk.Frame(t_cfg, bg="#1a2130", padx=10, pady=8)
        frow.pack(fill="x", pady=6)
        tk.Label(frow, text="Preset CPU MHz:", bg="#1a2130", fg="#e6edf3").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.cmb_preset = ttk.Combobox(frow, values=[p[0] for p in self.cpu_presets], state="readonly", width=38)
        self.cmb_preset.grid(row=0, column=1, columnspan=5, sticky="w")
        preset_idx = 0
        if self.cfg.get("cpu_freq_enabled") and (self.cfg.get("cpu_min_mhz", 0) or self.cfg.get("cpu_max_mhz", 0)):
            c_mn = int(self.cfg.get("cpu_min_mhz", 0) or 0)
            c_mx = int(self.cfg.get("cpu_max_mhz", 0) or 0)
            preset_idx = len(self.cpu_presets) - 1
            for i_p, (_plbl, p_lo, p_hi) in enumerate(self.cpu_presets):
                if p_lo is not None and p_hi is not None and (p_lo, p_hi) == (c_mn, c_mx):
                    preset_idx = i_p
                    break
        self.cmb_preset.current(preset_idx)
        self.cmb_preset.bind("<<ComboboxSelected>>", self._on_preset_change)

        hwmin, hwmax = self.hw["cpu_hw_min"], self.hw["cpu_hw_max"]
        tk.Label(frow, text="Kustom Min / Max (MHz):", bg="#1a2130", fg="#e6edf3").grid(row=1, column=0, sticky="w", pady=(8, 0), padx=(0, 8))
        self.var_cmin = tk.StringVar(value=str(self.cfg["cpu_min_mhz"] or hwmin))
        self.var_cmax = tk.StringVar(value=str(self.cfg["cpu_max_mhz"] or hwmax))
        ttk.Spinbox(frow, from_=hwmin, to=hwmax, increment=100, textvariable=self.var_cmin, width=7).grid(row=1, column=1, pady=(8, 0))
        tk.Label(frow, text="-", bg="#1a2130", fg="#e6edf3").grid(row=1, column=2, padx=4, pady=(8, 0))
        ttk.Spinbox(frow, from_=hwmin, to=hwmax, increment=100, textvariable=self.var_cmax, width=7).grid(row=1, column=3, pady=(8, 0))
        ttk.Button(frow, text="Terapkan", style="Accent.TButton", command=self._apply_custom_cpu).grid(row=1, column=4, padx=(8, 0), pady=(8, 0))
        ttk.Button(frow, text="Reset", command=self._reset_cpu_cfg).grid(row=1, column=5, padx=(4, 0), pady=(8, 0))

        # Target Clock GPU (otomatis mengikuti nvidia-smi jika NVIDIA, atau info jika iGPU)
        tk.Label(frow, text="Target Clock GPU:", bg="#1a2130", fg="#e6edf3").grid(row=2, column=0, sticky="w", pady=(8, 0), padx=(0, 8))
        if self.hw["gpu_lock_supported"]:
            glabels = [
                f"Dinamis ({self.hw['gpu_rpn']}-{self.hw['gpu_rp0']} MHz)" if m == 0 else f"{m} MHz"
                for m in self.hw["gpu_steps"]
            ]
        else:
            glabels = ["Otomatis Driver (iGPU Windows tidak buka kunci MHz)"]
        self.cmb_gpu = ttk.Combobox(frow, values=glabels, state="readonly" if self.hw["gpu_lock_supported"] else "disabled", width=38)
        self.cmb_gpu.grid(row=2, column=1, columnspan=5, sticky="w", pady=(8, 0))
        cur_gm = int(self.cfg.get("gpu_clock_lock_mhz", 0) or 0)
        self.cmb_gpu.current(self.hw["gpu_steps"].index(cur_gm) if cur_gm in self.hw["gpu_steps"] else 0)
        self.cmb_gpu.bind("<<ComboboxSelected>>", self._on_gpu_clock_change)

        ttk.Checkbutton(t_cfg, text="Pindah ke Power Plan High Performance (jika tersedia)", variable=self.var_hp, command=self._save_ui_cfg).pack(anchor="w", pady=2)
        ttk.Checkbutton(t_cfg, text="Prioritas Tinggi thread game (HIGH_PRIORITY_CLASS)", variable=self.var_prio, command=self._save_ui_cfg).pack(anchor="w", pady=2)
        ttk.Checkbutton(t_cfg, text="Redam aplikasi latar (browser/editor -> BelowNormal)", variable=self.var_bg, command=self._save_ui_cfg).pack(anchor="w", pady=2)
        ttk.Checkbutton(t_cfg, text="Aktifkan Windows Game Mode (AutoGameModeEnabled=1)", variable=self.var_gm, command=self._save_ui_cfg).pack(anchor="w", pady=2)
        ttk.Checkbutton(t_cfg, text="Preferensi GPU High Performance di registry per-.exe game", variable=self.var_gpureg, command=self._save_ui_cfg).pack(anchor="w", pady=2)
        ttk.Checkbutton(t_cfg, text="Jeda sementara WSearch & SysMain saat Boost (butuh Admin)", variable=self.var_svc, command=self._save_ui_cfg).pack(anchor="w", pady=2)

        # ---- Tab 3: Tentang & Lisensi ----
        t_ab = ttk.Frame(nb, padding=12)
        nb.add(t_ab, text="Tentang & Lisensi")
        tk.Label(t_ab, text=f"{APP_NAME} v{APP_VERSION}", bg="#11151d", fg="#ffffff", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        tk.Label(
            t_ab,
            text=f"Developer: {APP_DEV}  •  Pembuat: {APP_AUTHOR}  •  {APP_COPYRIGHT}",
            bg="#11151d",
            fg="#7da6f7",
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", pady=(2, 6))
        tk.Label(
            t_ab,
            text="Utilitas optimasi CPU, GPU, RAM & prioritas game lintas OS (CachyOS Linux & Windows 10/11) "
                 "dengan auto-deteksi spesifikasi hardware, sensor realtime tanpa gimmick, dan rollback otomatis.",
            bg="#11151d",
            fg="#c7d3e6",
            wraplength=630,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))

        tv = tk.Text(t_ab, height=14, bg="#0c0f16", fg="#d2def0", relief="flat", wrap="word", font=("Consolas", 8))
        tv.insert("1.0", LICENSE_TEXT)
        tv.configure(state="disabled")
        tv.pack(fill="both", expand=True, pady=(0, 8))

        ttk.Button(t_ab, text="Salin Teks Lisensi", style="Accent.TButton", command=self._copy_license).pack(anchor="e")

    def _make_card(self, parent: tk.Frame, col: int, title: str) -> tuple[ttk.Label, ttk.Label]:
        f = ttk.Frame(parent, style="Card.TFrame", padding=12)
        f.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 6, 0))
        ttk.Label(f, text=title, style="CardTitle.TLabel").pack(anchor="w")
        val = ttk.Label(f, text="-", style="CardVal.TLabel")
        val.pack(anchor="w", pady=(2, 2))
        sub = ttk.Label(f, text="-", style="CardSub.TLabel")
        sub.pack(anchor="w")
        return val, sub

    def _save_ui_cfg(self) -> None:
        self.cfg["auto_boost"] = bool(self.var_auto.get())
        self.cfg["cpu_freq_enabled"] = bool(self.var_cpu_en.get())
        self.cfg["switch_high_perf"] = bool(self.var_hp.get())
        self.cfg["boost_game_priority"] = bool(self.var_prio.get())
        self.cfg["demote_bg_apps"] = bool(self.var_bg.get())
        self.cfg["enable_win_game_mode"] = bool(self.var_gm.get())
        self.cfg["gpu_high_perf_registry"] = bool(self.var_gpureg.get())
        self.cfg["pause_admin_services"] = bool(self.var_svc.get())
        save_cfg(self.cfg)

    def _on_gpu_clock_change(self, _ev) -> None:
        if not self.hw["gpu_lock_supported"]:
            return
        idx = self.cmb_gpu.current()
        if 0 <= idx < len(self.hw["gpu_steps"]):
            self.cfg["gpu_clock_lock_mhz"] = self.hw["gpu_steps"][idx]
            save_cfg(self.cfg)
            self.add_log(f"Target clock GPU disimpan: {self.cfg['gpu_clock_lock_mhz'] or 'Dinamis'} MHz")
            if self.engine.active:
                games, bgs = list_target_procs()
                threading.Thread(target=self.engine.apply, args=(dict(self.cfg), games, bgs), daemon=True).start()

    def _on_preset_change(self, _ev) -> None:
        idx = self.cmb_preset.current()
        if not (0 <= idx < len(self.cpu_presets)):
            return
        _lbl, pm, px = self.cpu_presets[idx]
        if pm is None or px is None:
            return
        if pm == 0 and px == 0:
            self._reset_cpu_cfg()
            return
        self.var_cmin.set(str(pm))
        self.var_cmax.set(str(px))
        self.cfg["cpu_min_mhz"], self.cfg["cpu_max_mhz"] = pm, px
        self.cfg["cpu_freq_enabled"] = True
        self.var_cpu_en.set(True)
        save_cfg(self.cfg)
        self.add_log(f"Preset CPU disimpan: {pm}-{px} MHz")

    def _apply_custom_cpu(self) -> None:
        try:
            mn = int(self.var_cmin.get())
            mx = int(self.var_cmax.get())
        except ValueError:
            messagebox.showerror("Input Salah", "Masukkan angka MHz yang valid.")
            return
        hwmin, hwmax = self.hw["cpu_hw_min"], self.hw["cpu_hw_max"]
        mn = max(hwmin, min(mn, hwmax))
        mx = max(mn, min(mx, hwmax))
        self.var_cmin.set(str(mn))
        self.var_cmax.set(str(mx))
        self.cfg["cpu_min_mhz"], self.cfg["cpu_max_mhz"] = mn, mx
        self.cfg["cpu_freq_enabled"] = True
        self.var_cpu_en.set(True)
        save_cfg(self.cfg)
        self.add_log(f"Target CPU MHz diterapkan: {mn}-{mx} MHz")
        if self.engine.active:
            games, bgs = list_target_procs()
            threading.Thread(target=self.engine.apply, args=(dict(self.cfg), games, bgs), daemon=True).start()

    def _reset_cpu_cfg(self) -> None:
        self.cfg["cpu_min_mhz"], self.cfg["cpu_max_mhz"] = 0, 0
        self.cfg["cpu_freq_enabled"] = False
        self.var_cpu_en.set(False)
        self.cmb_preset.current(0)
        save_cfg(self.cfg)
        self.add_log("Batas CPU MHz dikembalikan ke dinamis bawaan.")
        if self.engine.active:
            games, bgs = list_target_procs()
            threading.Thread(target=self.engine.apply, args=(dict(self.cfg), games, bgs), daemon=True).start()

    def _toggle_manual(self) -> None:
        self.manual_boost = not self.manual_boost
        if self.manual_boost:
            games, bgs = list_target_procs()
            threading.Thread(target=self.engine.apply, args=(dict(self.cfg), games, bgs), daemon=True).start()
        else:
            threading.Thread(target=self.engine.revert, daemon=True).start()

    def _copy_license(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(LICENSE_TEXT)
        self.add_log("Teks MIT License Yuda Dev Software disalin ke clipboard.")

    def _poll_loop(self) -> None:
        self.engine.recover_if_dirty()
        t1_tot, t1_idle = read_cpu_times()
        last_apply = 0.0
        while not self.stop_event.is_set():
            time.sleep(1.5)
            t2_tot, t2_idle = read_cpu_times()
            dt = max(1, t2_tot - t1_tot)
            cpu_pct = max(0.0, min(100.0, ((dt - (t2_idle - t1_idle)) / dt) * 100.0))
            t1_tot, t1_idle = t2_tot, t2_idle

            mhz = read_cpu_mhz()
            ram = read_ram_gb()
            gpct, gsrc = self.gpu_sensor.read()
            games, bgs = list_target_procs()
            scheme = get_active_scheme() or "-"

            want_boost = self.manual_boost or (self.cfg.get("auto_boost") and len(games) > 0)
            now = time.monotonic()
            if want_boost and (not self.engine.active or now - last_apply >= 6.0):
                self.engine.apply(dict(self.cfg), games, bgs)
                last_apply = now
            elif not want_boost and self.engine.active:
                self.engine.revert()

            with self.data_lock:
                self.snapshot.update({
                    "cpu_pct": cpu_pct,
                    "cpu_cur": mhz["cur"],
                    "cpu_lim": mhz["limit"],
                    "cpu_max": mhz["max"],
                    "ram_used": ram["used"],
                    "ram_tot": ram["total"],
                    "ram_pct": ram["pct"],
                    "gpu_pct": gpct,
                    "gpu_src": gsrc,
                    "scheme": scheme,
                    "games": games,
                    "bgs": bgs,
                })

    def _ui_tick(self) -> None:
        with self.data_lock:
            s = dict(self.snapshot)
            logs = list(self.snapshot["logs"])

        self.lbl_cpu[0].configure(text=f"{s['cpu_pct']:.1f}%")
        self.lbl_cpu[1].configure(text=f"{s['cpu_cur']}/{s['cpu_lim']}/{s['cpu_max']} MHz")
        self.lbl_ram[0].configure(text=f"{s['ram_used']:.2f} GB")
        self.lbl_ram[1].configure(text=f"dari {s['ram_tot']:.2f} GB ({s['ram_pct']:.0f}%)")
        if s["gpu_pct"] is None:
            self.lbl_gpu[0].configure(text="N/A")
        else:
            self.lbl_gpu[0].configure(text=f"{s['gpu_pct']:.1f}%")
        self.lbl_gpu[1].configure(text=s["gpu_src"])

        if self.engine.active:
            self.lbl_mode.configure(text="Status: BOOST AKTIF", fg="#5de39c")
            self.btn_toggle.configure(text="Matikan Boost & Rollback")
        else:
            self.lbl_mode.configure(text="Status: IDLE (Sensor Realtime Aktif)", fg="#9cb0cc")
            self.btn_toggle.configure(text="Aktifkan Boost Sekarang")

        if s["games"]:
            gt = ", ".join(f"{g['exe']} ({g['pid']}, {PRIORITY_LABELS.get(g['prio'], '?')})" for g in s["games"][:3])
            self.lbl_game.configure(text=f"Game aktif: {gt}")
        else:
            self.lbl_game.configure(text="Game aktif: (belum terdeteksi)")

        self.txt_log.configure(state="normal")
        self.txt_log.delete("1.0", "end")
        self.txt_log.insert("1.0", "\n".join(logs))
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

        if not self.stop_event.is_set():
            self.root.after(1000, self._ui_tick)

    def _on_close(self) -> None:
        self.stop_event.set()
        self.gpu_sensor.stop()
        if self.engine.active:
            self.engine.revert()
        self.root.destroy()

    def run(self) -> None:
        self.add_log(
            f"{APP_NAME} v{APP_VERSION} • CPU: {self.hw['cpu_model']} ({self.hw['cpu_hw_min']}-{self.hw['cpu_hw_max']} MHz)"
        )
        self.root.mainloop()


if __name__ == "__main__":
    GameBoosterWinApp().run()
