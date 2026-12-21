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



# === GB_PRO_HELPER_START ===
def _gbp_write(path: Path, value: str) -> bool:
    try:
        path.write_text(str(value).strip() + "\n", encoding="utf-8")
        return True
    except OSError:
        return False


def _gbp_read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return None


def _gbp_run(cmd: list[str], timeout: int = 4) -> tuple[int, str]:
    import subprocess as _sp
    try:
        r = _sp.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return r.returncode, (r.stdout or "").strip()
    except (OSError, _sp.SubprocessError):
        return 1, ""


def _gbp_caller_uid() -> int | None:
    import os as _os
    raw = _os.environ.get("SUDO_UID", "")
    return int(raw) if raw.isdigit() else None


def _gbp_cpu_dirs() -> list[Path]:
    dirs = [
        d for d in sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*/cpufreq"))
        if (d / "scaling_min_freq").is_file() and (d / "scaling_max_freq").is_file()
    ]
    return dirs


def _gbp_cpu_freq_info() -> dict:
    dirs = _gbp_cpu_dirs()
    info = {
        "hw_min_khz": 800000,
        "hw_max_khz": 2400000,
        "cur_min_khz": None,
        "cur_khz": None,
        "cur_max_khz": None,
        "avail_khz": [],
        "driver": "-",
        "pstate_status": "-",
    }
    pstate_st = _gbp_read(Path("/sys/devices/system/cpu/intel_pstate/status"))
    if pstate_st:
        info["pstate_status"] = pstate_st
    if not dirs:
        return info
    d0 = dirs[0]
    hw_min = read_int(d0 / "cpuinfo_min_freq")
    hw_max = read_int(d0 / "cpuinfo_max_freq")
    if hw_min:
        info["hw_min_khz"] = hw_min
    if hw_max:
        info["hw_max_khz"] = hw_max
    info["cur_min_khz"] = read_int(d0 / "scaling_min_freq")
    info["cur_khz"] = read_int(d0 / "scaling_cur_freq")
    info["cur_max_khz"] = read_int(d0 / "scaling_max_freq")
    info["driver"] = _gbp_read(d0 / "scaling_driver") or "-"
    raw_avail = _gbp_read(d0 / "scaling_available_frequencies")
    if raw_avail:
        vals = sorted({int(x) for x in raw_avail.split() if x.isdigit()})
        info["avail_khz"] = vals
    return info


def _gbp_snap_cpu_khz(req_mhz: int, hw_min_khz: int, hw_max_khz: int, avail_khz: list[int]) -> int:
    req_khz = max(hw_min_khz, min(int(req_mhz) * 1000, hw_max_khz))
    if avail_khz:
        return min(avail_khz, key=lambda x: abs(x - req_khz))
    return req_khz


def _gbp_write_bounds_safe(f_min: Path, f_max: Path, t_min: int, t_max: int) -> bool:
    cur_max = read_int(f_max)
    if cur_max is not None and t_min > cur_max:
        ok1 = _gbp_write(f_max, str(t_max))
        ok2 = _gbp_write(f_min, str(t_min))
    else:
        ok1 = _gbp_write(f_min, str(t_min))
        ok2 = _gbp_write(f_max, str(t_max))
    return ok1 and ok2


def _gbp_apply_cpu_freqs(min_mhz: int, max_mhz: int) -> dict:
    dirs = _gbp_cpu_dirs()
    if not dirs:
        return {"ok": False, "error": "cpufreq tidak tersedia"}
    info = _gbp_cpu_freq_info()
    hw_min = info["hw_min_khz"]
    hw_max = info["hw_max_khz"]
    avail = info["avail_khz"]

    t_min = hw_min if int(min_mhz) <= 0 else _gbp_snap_cpu_khz(min_mhz, hw_min, hw_max, avail)
    t_max = hw_max if int(max_mhz) <= 0 else _gbp_snap_cpu_khz(max_mhz, hw_min, hw_max, avail)
    if t_min > t_max:
        t_min = t_max

    ok_any = False
    for d in dirs:
        if _gbp_write_bounds_safe(d / "scaling_min_freq", d / "scaling_max_freq", t_min, t_max):
            ok_any = True

    pstate = Path("/sys/devices/system/cpu/intel_pstate")
    if info["pstate_status"] == "active" and (pstate / "min_perf_pct").is_file() and (pstate / "max_perf_pct").is_file():
        min_pct = max(1, min(100, round(t_min * 100 / max(1, hw_max))))
        max_pct = max(min_pct, min(100, round(t_max * 100 / max(1, hw_max))))
        _gbp_write_bounds_safe(pstate / "min_perf_pct", pstate / "max_perf_pct", min_pct, max_pct)

    after = _gbp_cpu_freq_info()
    return {
        "ok": ok_any,
        "cpu_min_mhz": round(after["cur_min_khz"] / 1000) if after["cur_min_khz"] else None,
        "cpu_cur_mhz": round(after["cur_khz"] / 1000) if after["cur_khz"] else None,
        "cpu_max_mhz": round(after["cur_max_khz"] / 1000) if after["cur_max_khz"] else None,
        "hw_min_mhz": round(hw_min / 1000),
        "hw_max_mhz": round(hw_max / 1000),
        "driver": after["driver"],
    }


def _gbp_restore_cpu_freqs(saved: dict) -> None:
    saved_min = saved.get("cpu_min") or {}
    saved_max = saved.get("cpu_max") or {}
    all_keys = sorted(set(saved_min.keys()) | set(saved_max.keys()))
    for d_str in all_keys:
        d = Path(d_str)
        f_min = d / "scaling_min_freq"
        f_max = d / "scaling_max_freq"
        if not (f_min.is_file() and f_max.is_file()):
            continue
        omin = saved_min.get(d_str)
        omax = saved_max.get(d_str)
        if omin is not None and omax is not None and str(omin).isdigit() and str(omax).isdigit():
            _gbp_write_bounds_safe(f_min, f_max, int(omin), int(omax))
        elif omin is not None and str(omin).isdigit():
            _gbp_write(f_min, str(omin))
        elif omax is not None and str(omax).isdigit():
            _gbp_write(f_max, str(omax))

    pstate = Path("/sys/devices/system/cpu/intel_pstate")
    pmin = saved.get("pstate_min_pct")
    pmax = saved.get("pstate_max_pct")
    if pmin is not None and pmax is not None and str(pmin).isdigit() and str(pmax).isdigit():
        if (pstate / "min_perf_pct").is_file() and (pstate / "max_perf_pct").is_file():
            _gbp_write_bounds_safe(pstate / "min_perf_pct", pstate / "max_perf_pct", int(pmin), int(pmax))


def cmd_cpu_freq_cap(min_mhz: int, max_mhz: int) -> int:
    import json as _json
    res = _gbp_apply_cpu_freqs(max(0, int(min_mhz)), max(0, int(max_mhz)))
    print(_json.dumps(res))
    return 0 if res.get("ok") else 1


def _gbp_find_pids(caller_uid: int | None = None) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    import os as _os
    game_comms = {
        "java", "javaw", "sober", "wine64-preloader",
        "wine-preloader", "wineserver", "gamescope",
    }
    shell_exclude = {
        "fish", "bash", "sh", "zsh", "grep", "rg", "python", "python3",
        "cat", "sed", "awk", "find", "ls", "codium", "vscodium", "code",
    }
    skip_words = (
        "game-booster", "niri-gamemode", "helper.py",
        "patch_gb_pro", "patch_cpu_freq", "patch_force_perf", "steamwebhelper", "discord",
    )
    bg_comms = {
        "firefox", "isolated web co", "webextensions", "web content",
        "chromium", "chrome", "brave", "vscodium", "codium", "code",
        "localsearch-3", "tracker-miner-f",
    }
    me = _os.getpid()
    games: list[tuple[int, str]] = []
    bgs: list[tuple[int, str]] = []
    for name in _os.listdir("/proc"):
        if not name.isdigit():
            continue
        pid = int(name)
        if pid <= 1 or pid == me:
            continue
        pdir = Path("/proc") / name
        if caller_uid is not None and caller_uid >= 1000:
            try:
                if pdir.stat().st_uid != caller_uid:
                    continue
            except OSError:
                continue
        comm = _gbp_read(pdir / "comm")
        if not comm:
            continue
        comm_low = comm.lower()
        try:
            raw_cmd = (pdir / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore").lower()
        except OSError:
            continue
        if any(s in raw_cmd for s in skip_words):
            continue
        is_game = comm_low in game_comms or (
            comm_low not in shell_exclude
            and (
                ".exe" in raw_cmd
                or "steamapps/common" in raw_cmd
                or "net.minecraft" in raw_cmd
                or "knotclient" in raw_cmd
                or "fabric-loader" in raw_cmd
            )
        )
        if is_game:
            games.append((pid, comm))
        elif comm_low in bg_comms:
            bgs.append((pid, comm))
    return games, bgs


def _gbp_set_pid_prio(pid: int, nice_val: int, io_class: int, io_prio: int = 0) -> None:
    import os as _os
    import shutil as _sh
    safe_nice = max(-11, min(19, int(nice_val)))
    tids: list[int] = [pid]
    try:
        tids = [int(t) for t in _os.listdir(f"/proc/{pid}/task") if t.isdigit()] or [pid]
    except OSError:
        pass
    for tid in tids:
        try:
            _os.setpriority(_os.PRIO_PROCESS, tid, safe_nice)
        except OSError:
            pass
    ionice_bin = _sh.which("ionice")
    if ionice_bin:
        base = [ionice_bin, "-c", str(io_class)]
        if io_class == 2:
            base += ["-n", str(max(0, min(7, io_prio)))]
        for i in range(0, len(tids), 40):
            _gbp_run(base + ["-p", *[str(t) for t in tids[i : i + 40]]], timeout=2)


def _gbp_apply_gpu_floor(req_mhz: int) -> int | None:
    gt = find_intel_gt_dir()
    if gt is None:
        return None
    is_rps = (gt / "rps_min_freq_mhz").exists()
    f_min = gt / ("rps_min_freq_mhz" if is_rps else "gt_min_freq_mhz")
    f_rp0 = gt / ("rps_RP0_freq_mhz" if is_rps else "gt_RP0_freq_mhz")
    f_rpn = gt / ("rps_RPn_freq_mhz" if is_rps else "gt_RPn_freq_mhz")
    f_max = gt / ("rps_max_freq_mhz" if is_rps else "gt_max_freq_mhz")
    rp0 = read_int(f_rp0)
    rpn = read_int(f_rpn)
    cur_max = read_int(f_max) or rp0
    if rp0 is None or rpn is None:
        return None
    if req_mhz <= 0:
        return rpn if _gbp_write(f_min, str(rpn)) else None
    cap = min(rp0, cur_max or rp0)
    snapped = (max(rpn, min(req_mhz, cap)) // 50) * 50
    target = max(rpn, min(snapped, cap))
    return target if _gbp_write(f_min, str(target)) else None


def cmd_gpu_temp_cap(mhz: int) -> int:
    import json as _json
    applied = _gbp_apply_gpu_floor(max(0, min(650, int(mhz))))
    print(_json.dumps({"ok": applied is not None, "gpu_floor_mhz": applied}))
    return 0 if applied is not None else 1


def cmd_boost_pid(pid: int, nice_val: int) -> int:
    if pid <= 1:
        return 2
    uid = _gbp_caller_uid()
    if uid is not None and uid >= 1000:
        try:
            if Path(f"/proc/{pid}").stat().st_uid != uid:
                return 1
        except OSError:
            return 1
    _gbp_set_pid_prio(pid, nice_val, 2, 0)
    return 0


def cmd_force_perf(
    state: str,
    gpu_mhz: int = 450,
    pause_ananicy: int = 1,
    boost_threads: int = 1,
    demote_bg: int = 1,
    set_swappiness: int = 1,
    set_cpu_gov: int = 1,
    cpu_min_mhz: int = 0,
    cpu_max_mhz: int = 0,
) -> int:
    import json as _json
    import os as _os
    import shutil as _sh

    state_file = Path("/run/game-booster-force.json")
    sysctl_bin = _sh.which("systemctl")
    ppc_bin = _sh.which("powerprofilesctl")
    swap_path = Path("/proc/sys/vm/swappiness")
    turbo_path = Path("/sys/devices/system/cpu/intel_pstate/no_turbo")
    pstate_dir = Path("/sys/devices/system/cpu/intel_pstate")
    caller_uid = _gbp_caller_uid()

    if state == "on":
        saved: dict = {}
        already_active = False
        if state_file.is_file():
            try:
                saved = _json.loads(state_file.read_text(encoding="utf-8"))
                already_active = isinstance(saved, dict)
            except (OSError, ValueError):
                saved = {}
                already_active = False

        if not already_active:
            saved = {
                "governors": {},
                "epps": {},
                "no_turbo": _gbp_read(turbo_path) if turbo_path.exists() else None,
                "swappiness": _gbp_read(swap_path),
                "gpu_min": {},
                "cpu_min": {},
                "cpu_max": {},
                "pstate_min_pct": _gbp_read(pstate_dir / "min_perf_pct") if (pstate_dir / "min_perf_pct").is_file() else None,
                "pstate_max_pct": _gbp_read(pstate_dir / "max_perf_pct") if (pstate_dir / "max_perf_pct").is_file() else None,
                "ananicy_was_active": False,
                "power_profile": None,
                "boosted": {},
                "demoted": {},
            }
            if sysctl_bin:
                rc, _ = _gbp_run([sysctl_bin, "is-active", "--quiet", "ananicy-cpp"])
                saved["ananicy_was_active"] = (rc == 0)
            if ppc_bin:
                rc, out = _gbp_run([ppc_bin, "get"])
                if rc == 0 and out:
                    saved["power_profile"] = out
            for gf in sorted(Path("/sys/devices/system/cpu").glob("cpu*/cpufreq/scaling_governor")):
                cur = _gbp_read(gf)
                if cur:
                    saved["governors"][str(gf)] = cur
            for ef in sorted(Path("/sys/devices/system/cpu").glob("cpu*/cpufreq/energy_performance_preference")):
                cur = _gbp_read(ef)
                if cur:
                    saved["epps"][str(ef)] = cur
            for d in _gbp_cpu_dirs():
                cmin = _gbp_read(d / "scaling_min_freq")
                cmax = _gbp_read(d / "scaling_max_freq")
                if cmin:
                    saved["cpu_min"][str(d)] = cmin
                if cmax:
                    saved["cpu_max"][str(d)] = cmax
            gt = find_intel_gt_dir()
            if gt is not None:
                is_rps = (gt / "rps_min_freq_mhz").exists()
                f_min = gt / ("rps_min_freq_mhz" if is_rps else "gt_min_freq_mhz")
                cur_min = _gbp_read(f_min)
                if cur_min:
                    saved["gpu_min"][str(f_min)] = cur_min
        else:
            for k in ("governors", "epps", "gpu_min", "cpu_min", "cpu_max", "boosted", "demoted"):
                saved.setdefault(k, {})

        # 1. ananicy-cpp
        if sysctl_bin and saved.get("ananicy_was_active"):
            rc, _ = _gbp_run([sysctl_bin, "is-active", "--quiet", "ananicy-cpp"])
            if pause_ananicy and rc == 0:
                _gbp_run([sysctl_bin, "stop", "ananicy-cpp"], timeout=5)
            elif not pause_ananicy and rc != 0:
                _gbp_run([sysctl_bin, "start", "ananicy-cpp"], timeout=5)

        # 2. CPU governor / EPP / Turbo / power profile
        if set_cpu_gov:
            if not already_active and ppc_bin:
                _gbp_run([ppc_bin, "set", "performance"], timeout=4)
            for gf in sorted(Path("/sys/devices/system/cpu").glob("cpu*/cpufreq/scaling_governor")):
                _gbp_write(gf, "performance")
            for ef in sorted(Path("/sys/devices/system/cpu").glob("cpu*/cpufreq/energy_performance_preference")):
                avail = _gbp_read(ef.parent / "energy_performance_available_preferences") or ""
                if "performance" in avail.split():
                    _gbp_write(ef, "performance")
            if turbo_path.exists():
                _gbp_write(turbo_path, "0")
        elif already_active:
            for gf, old_v in saved["governors"].items():
                _gbp_write(Path(gf), old_v)
            for ef, old_v in saved["epps"].items():
                _gbp_write(Path(ef), old_v)
            if saved.get("no_turbo") is not None and turbo_path.exists():
                _gbp_write(turbo_path, str(saved["no_turbo"]))
            if ppc_bin and saved.get("power_profile"):
                _gbp_run([ppc_bin, "set", saved["power_profile"]], timeout=4)

        # 3. Custom CPU Min/Max MHz (setelah governor agar tidak tertimpa)
        cpu_freq_res = None
        if cpu_min_mhz > 0 or cpu_max_mhz > 0:
            cpu_freq_res = _gbp_apply_cpu_freqs(cpu_min_mhz, cpu_max_mhz)
        elif already_active:
            _gbp_restore_cpu_freqs(saved)

        # 4. Swappiness
        if set_swappiness:
            _gbp_write(swap_path, "10")
        elif already_active and saved.get("swappiness") is not None:
            _gbp_write(swap_path, str(saved["swappiness"]))

        # 5. GPU clock floor
        applied_gpu = _gbp_apply_gpu_floor(gpu_mhz)

        # 6. Thread priority game & demote background
        games, bgs = _gbp_find_pids(caller_uid)
        if boost_threads:
            for pid, comm in games:
                key = str(pid)
                if key not in saved["boosted"]:
                    try:
                        old_ni = _os.getpriority(_os.PRIO_PROCESS, pid)
                    except OSError:
                        old_ni = 0
                    saved["boosted"][key] = [comm, old_ni]
                _gbp_set_pid_prio(pid, -10, 2, 0)
        elif already_active and saved["boosted"]:
            for key, meta in list(saved["boosted"].items()):
                if key.isdigit() and isinstance(meta, list) and len(meta) == 2:
                    pid = int(key)
                    if _gbp_read(Path(f"/proc/{pid}/comm")) == meta[0]:
                        _gbp_set_pid_prio(pid, int(meta[1]), 2, 4)
            saved["boosted"] = {}

        if demote_bg:
            for pid, comm in bgs:
                key = str(pid)
                if key not in saved["demoted"]:
                    try:
                        old_ni = _os.getpriority(_os.PRIO_PROCESS, pid)
                    except OSError:
                        old_ni = 0
                    saved["demoted"][key] = [comm, old_ni]
                _gbp_set_pid_prio(pid, 15, 3, 0)
        elif already_active and saved["demoted"]:
            for key, meta in list(saved["demoted"].items()):
                if key.isdigit() and isinstance(meta, list) and len(meta) == 2:
                    pid = int(key)
                    if _gbp_read(Path(f"/proc/{pid}/comm")) == meta[0]:
                        _gbp_set_pid_prio(pid, int(meta[1]), 2, 4)
            saved["demoted"] = {}

        tmp = state_file.with_suffix(".tmp")
        tmp.write_text(_json.dumps(saved), encoding="utf-8")
        tmp.replace(state_file)
        print(_json.dumps({
            "ok": True,
            "state": "on",
            "gpu_floor_mhz": applied_gpu,
            "cpu_freq": cpu_freq_res,
            "boosted_games": [f"{p}:{c}" for p, c in games] if boost_threads else [],
            "demoted_bg": len(bgs) if demote_bg else 0,
        }))
        return 0

    # state == "off": kembalikan semua setelan
    if state_file.is_file():
        try:
            saved = _json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        _gbp_restore_cpu_freqs(saved)
        for gf, old_v in (saved.get("governors") or {}).items():
            _gbp_write(Path(gf), old_v)
        for ef, old_v in (saved.get("epps") or {}).items():
            _gbp_write(Path(ef), old_v)
        if saved.get("no_turbo") is not None and turbo_path.exists():
            _gbp_write(turbo_path, str(saved["no_turbo"]))
        if saved.get("swappiness") is not None:
            _gbp_write(swap_path, str(saved["swappiness"]))
        for f_min, old_v in (saved.get("gpu_min") or {}).items():
            _gbp_write(Path(f_min), str(old_v))
        if ppc_bin and saved.get("power_profile"):
            _gbp_run([ppc_bin, "set", saved["power_profile"]], timeout=4)
        for key, meta in (saved.get("boosted") or {}).items():
            if key.isdigit() and isinstance(meta, list) and len(meta) == 2:
                pid = int(key)
                if _gbp_read(Path(f"/proc/{pid}/comm")) == meta[0]:
                    _gbp_set_pid_prio(pid, int(meta[1]), 2, 4)
        for key, meta in (saved.get("demoted") or {}).items():
            if key.isdigit() and isinstance(meta, list) and len(meta) == 2:
                pid = int(key)
                if _gbp_read(Path(f"/proc/{pid}/comm")) == meta[0]:
                    _gbp_set_pid_prio(pid, int(meta[1]), 2, 4)
        if sysctl_bin and saved.get("ananicy_was_active"):
            _gbp_run([sysctl_bin, "start", "ananicy-cpp"], timeout=5)
        state_file.unlink(missing_ok=True)
        print(_json.dumps({"ok": True, "state": "off"}))
        return 0

    cmd_gpu_boost("off")
    print(_json.dumps({"ok": True, "state": "off", "note": "fallback"}))
    return 0
# === GB_PRO_HELPER_END ===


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

    # === GB_PRO_CLI_START ===
    if action == "force-perf" and 3 <= len(sys.argv) <= 11 and sys.argv[2] in ("on", "off"):
        def _arg_int(idx: int, default: int) -> int:
            return int(sys.argv[idx]) if len(sys.argv) > idx and sys.argv[idx].isdigit() else default
        return cmd_force_perf(
            sys.argv[2],
            max(0, min(650, _arg_int(3, 450))),
            1 if _arg_int(4, 1) else 0,
            1 if _arg_int(5, 1) else 0,
            1 if _arg_int(6, 1) else 0,
            1 if _arg_int(7, 1) else 0,
            1 if _arg_int(8, 1) else 0,
            max(0, min(6000, _arg_int(9, 0))),
            max(0, min(6000, _arg_int(10, 0))),
        )

    if action == "cpu-freq-cap" and len(sys.argv) == 4 and sys.argv[2].isdigit() and sys.argv[3].isdigit():
        return cmd_cpu_freq_cap(int(sys.argv[2]), int(sys.argv[3]))

    if action == "gpu-temp-cap" and len(sys.argv) == 3 and sys.argv[2].isdigit():
        return cmd_gpu_temp_cap(int(sys.argv[2]))

    if action == "boost-pid" and len(sys.argv) == 4 and sys.argv[2].isdigit():
        try:
            return cmd_boost_pid(int(sys.argv[2]), int(sys.argv[3]))
        except ValueError:
            return 2
    # === GB_PRO_CLI_END ===

    if action == "gpu-boost" and len(sys.argv) in (3, 4) and sys.argv[2] in ("on", "off"):
        if len(sys.argv) == 4 and sys.argv[2] == "on" and sys.argv[3].isdigit():
            return 0 if _gbp_apply_gpu_floor(int(sys.argv[3])) is not None else 1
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
