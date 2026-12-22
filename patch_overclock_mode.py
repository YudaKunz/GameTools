from pathlib import Path
import re
import shutil

PKG_DIR = Path("/home/yuda/niri-gamemode-src")
HP_PATH = PKG_DIR / "helper.py"
DM_PATH = PKG_DIR / "daemon.py"
UI_PATH = PKG_DIR / "ui.py"
PB_PATH = PKG_DIR / "PKGBUILD"
BAK_DIR = PKG_DIR / "_backup_lama"

HELPER_PRO_CODE = r'''# === GB_PRO_HELPER_START ===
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
    return [
        d for d in sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*/cpufreq"))
        if (d / "scaling_min_freq").is_file() and (d / "scaling_max_freq").is_file()
    ]


def _gbp_cpu_freq_info() -> dict:
    dirs = _gbp_cpu_dirs()
    boost_p = Path("/sys/devices/system/cpu/cpufreq/boost")
    turbo_p = Path("/sys/devices/system/cpu/intel_pstate/no_turbo")
    info = {
        "hw_min_khz": 800000,
        "hw_max_khz": 2400000,
        "cur_min_khz": None,
        "cur_khz": None,
        "cur_max_khz": None,
        "avail_khz": [],
        "driver": "-",
        "pstate_status": _gbp_read(Path("/sys/devices/system/cpu/intel_pstate/status")) or "-",
        "boost": _gbp_read(boost_p) if boost_p.is_file() else None,
        "no_turbo": _gbp_read(turbo_p) if turbo_p.is_file() else None,
        "multiplier_locked": True,
    }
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
        info["avail_khz"] = sorted({int(x) for x in raw_avail.split() if x.isdigit()})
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
    for d_str in sorted(set(saved_min.keys()) | set(saved_max.keys())):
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


def _gbp_rapl_dirs() -> list[Path]:
    found: list[Path] = []
    for pat in (
        "/sys/class/powercap/intel-rapl/intel-rapl:*",
        "/sys/class/powercap/intel-rapl-mmio/intel-rapl-mmio:*",
    ):
        for d in sorted(Path("/").glob(pat.lstrip("/"))):
            if not d.is_dir():
                continue
            nm = (_gbp_read(d / "name") or "").lower()
            if nm == "package-0" and (d / "constraint_0_power_limit_uw").is_file():
                found.append(d)
    return found


def _gbp_rapl_info() -> dict:
    dirs = _gbp_rapl_dirs()
    if not dirs:
        return {
            "present": False,
            "path": None,
            "pl1_uw": None,
            "pl1_max_uw": None,
            "pl2_uw": None,
            "pl2_max_uw": None,
            "headroom": False,
            "status": "not_present",
        }
    d = dirs[0]
    pl1 = read_int(d / "constraint_0_power_limit_uw")
    pl1_max = read_int(d / "constraint_0_max_power_uw")
    pl2 = read_int(d / "constraint_1_power_limit_uw")
    pl2_max = read_int(d / "constraint_1_max_power_uw")
    # Hanya izinkan kenaikan PL1 sampai max_power_uw resmi vendor (anti-nilai anomali)
    safe_cap = None
    if pl1 and pl1_max and pl1_max > pl1:
        safe_cap = min(pl1_max, pl1 * 2, 250_000_000)
    return {
        "present": True,
        "path": str(d),
        "pl1_uw": pl1,
        "pl1_max_uw": pl1_max,
        "pl2_uw": pl2,
        "pl2_max_uw": pl2_max,
        "safe_cap_uw": safe_cap,
        "headroom": safe_cap is not None,
        "status": "unlocked_headroom" if safe_cap is not None else "locked_or_at_spec",
    }


def _gbp_apply_rapl_spec(enable: bool, saved: dict) -> dict:
    saved.setdefault("rapl", {})
    if enable:
        applied = []
        for d in _gbp_rapl_dirs():
            f_pl1 = d / "constraint_0_power_limit_uw"
            pl1 = read_int(f_pl1)
            pl1_max = read_int(d / "constraint_0_max_power_uw")
            key = str(f_pl1)
            if pl1 and key not in saved["rapl"]:
                saved["rapl"][key] = str(pl1)
            base_pl1 = int(saved["rapl"].get(key, pl1 or 0))
            if base_pl1 > 0 and pl1_max and pl1_max > base_pl1:
                target = min(pl1_max, base_pl1 * 2, 250_000_000)
                if _gbp_write(f_pl1, str(target)):
                    after = read_int(f_pl1)
                    if after and after > base_pl1:
                        applied.append({"path": key, "uw": after})
        return {"ok": len(applied) > 0, "applied": applied}

    # enable == False -> kembalikan nilai pabrik
    restored = 0
    for key, old_v in list((saved.get("rapl") or {}).items()):
        if old_v and str(old_v).isdigit():
            if _gbp_write(Path(key), str(old_v)):
                restored += 1
    return {"ok": True, "restored": restored}


def _gbp_gpu_freq_info() -> dict:
    import shutil as _sh
    gt = find_intel_gt_dir()
    info = {
        "vendor": "unknown",
        "dir": None,
        "prefix": "",
        "min": None,
        "cur": None,
        "act": None,
        "max": None,
        "boost": None,
        "rp0": None,
        "rpn": None,
    }
    if gt is None:
        if any(Path("/sys/class/drm").glob("card*/device/pp_od_clk_voltage")):
            info["vendor"] = "amdgpu_od"
        elif _sh.which("nvidia-smi"):
            info["vendor"] = "nvidia"
        return info
    pfx = "rps_" if (gt / "rps_min_freq_mhz").exists() else "gt_"
    info["vendor"] = "intel_i915"
    info["dir"] = str(gt)
    info["prefix"] = pfx
    info["min"] = read_int(gt / f"{pfx}min_freq_mhz")
    info["cur"] = read_int(gt / f"{pfx}cur_freq_mhz")
    info["act"] = read_int(gt / f"{pfx}act_freq_mhz")
    info["max"] = read_int(gt / f"{pfx}max_freq_mhz")
    info["boost"] = read_int(gt / f"{pfx}boost_freq_mhz")
    info["rp0"] = read_int(gt / f"{pfx}RP0_freq_mhz")
    info["rpn"] = read_int(gt / f"{pfx}RPn_freq_mhz")
    return info


def _gbp_apply_gpu_clocks(req_mhz: int, unlock_max_boost: bool = False) -> int | None:
    gt = find_intel_gt_dir()
    if gt is None:
        return None
    pfx = "rps_" if (gt / "rps_min_freq_mhz").exists() else "gt_"
    f_min = gt / f"{pfx}min_freq_mhz"
    f_max = gt / f"{pfx}max_freq_mhz"
    f_boost = gt / f"{pfx}boost_freq_mhz"
    f_rp0 = gt / f"{pfx}RP0_freq_mhz"
    f_rpn = gt / f"{pfx}RPn_freq_mhz"
    rp0 = read_int(f_rp0)
    rpn = read_int(f_rpn)
    if rp0 is None or rpn is None:
        return None

    if unlock_max_boost:
        if f_max.exists():
            _gbp_write(f_max, str(rp0))
        if f_boost.exists():
            _gbp_write(f_boost, str(rp0))

    cur_max = read_int(f_max) or rp0
    cap = rp0 if unlock_max_boost else min(rp0, cur_max)
    if req_mhz <= 0:
        return rpn if _gbp_write(f_min, str(rpn)) else None
    snapped = (max(rpn, min(int(req_mhz), cap)) // 50) * 50
    target = max(rpn, min(snapped, cap))
    if target > cur_max and f_max.exists():
        _gbp_write(f_max, str(target))
    return target if _gbp_write(f_min, str(target)) else None


def _gbp_oc_caps() -> dict:
    cpu = _gbp_cpu_freq_info()
    gpu = _gbp_gpu_freq_info()
    rapl = _gbp_rapl_info()
    epb_files = sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*/power/energy_perf_bias"))
    return {
        "ok": True,
        "cpu": {
            "hw_min_mhz": round(cpu["hw_min_khz"] / 1000),
            "hw_max_mhz": round(cpu["hw_max_khz"] / 1000),
            "min_mhz": round(cpu["cur_min_khz"] / 1000) if cpu["cur_min_khz"] else None,
            "cur_mhz": round(cpu["cur_khz"] / 1000) if cpu["cur_khz"] else None,
            "max_mhz": round(cpu["cur_max_khz"] / 1000) if cpu["cur_max_khz"] else None,
            "driver": cpu["driver"],
            "boost": cpu["boost"],
            "no_turbo": cpu["no_turbo"],
            "epb_available": bool(epb_files),
            "epb": _gbp_read(epb_files[0]) if epb_files else None,
            "multiplier_locked": cpu["multiplier_locked"],
        },
        "gpu": gpu,
        "rapl": rapl,
    }


def cmd_cpu_freq_cap(min_mhz: int, max_mhz: int) -> int:
    import json as _json
    res = _gbp_apply_cpu_freqs(max(0, int(min_mhz)), max(0, int(max_mhz)))
    print(_json.dumps(res))
    return 0 if res.get("ok") else 1


def cmd_gpu_temp_cap(mhz: int) -> int:
    import json as _json
    applied = _gbp_apply_gpu_clocks(max(0, int(mhz)), unlock_max_boost=False)
    print(_json.dumps({"ok": applied is not None, "gpu_floor_mhz": applied}))
    return 0 if applied is not None else 1


def cmd_rapl_cap(mode: str) -> int:
    import json as _json
    state_file = Path("/run/game-booster-force.json")
    saved: dict = {}
    if state_file.is_file():
        try:
            saved = _json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
    if mode == "off":
        res = _gbp_apply_rapl_spec(False, saved)
        print(_json.dumps(res))
        return 0
    print(_json.dumps({"ok": False, "error": "Mode rapl-cap tidak didukung"}))
    return 2


def cmd_oc_info() -> int:
    import json as _json
    print(_json.dumps(_gbp_oc_caps()))
    return 0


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
        "patch_gb_pro", "patch_cpu_freq", "patch_overclock", "patch_force_perf", "steamwebhelper", "discord",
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
    oc_sustained_boost: int = 0,
) -> int:
    import json as _json
    import os as _os
    import shutil as _sh

    state_file = Path("/run/game-booster-force.json")
    sysctl_bin = _sh.which("systemctl")
    ppc_bin = _sh.which("powerprofilesctl")
    swap_path = Path("/proc/sys/vm/swappiness")
    turbo_path = Path("/sys/devices/system/cpu/intel_pstate/no_turbo")
    boost_path = Path("/sys/devices/system/cpu/cpufreq/boost")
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
                "epb": {},
                "no_turbo": _gbp_read(turbo_path) if turbo_path.exists() else None,
                "cpufreq_boost": _gbp_read(boost_path) if boost_path.exists() else None,
                "swappiness": _gbp_read(swap_path),
                "gpu_min": {},
                "gpu_state": {},
                "cpu_min": {},
                "cpu_max": {},
                "rapl": {},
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
            for bf in sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*/power/energy_perf_bias")):
                cur = _gbp_read(bf)
                if cur is not None:
                    saved["epb"][str(bf)] = cur
            for d in _gbp_cpu_dirs():
                cmin = _gbp_read(d / "scaling_min_freq")
                cmax = _gbp_read(d / "scaling_max_freq")
                if cmin:
                    saved["cpu_min"][str(d)] = cmin
                if cmax:
                    saved["cpu_max"][str(d)] = cmax
            gt = find_intel_gt_dir()
            if gt is not None:
                pfx = "rps_" if (gt / "rps_min_freq_mhz").exists() else "gt_"
                for fn in (f"{pfx}min_freq_mhz", f"{pfx}max_freq_mhz", f"{pfx}boost_freq_mhz"):
                    fp = gt / fn
                    val = _gbp_read(fp) if fp.exists() else None
                    if val:
                        saved["gpu_state"][str(fp)] = val
                        if fn.endswith("min_freq_mhz"):
                            saved["gpu_min"][str(fp)] = val
        else:
            for k in ("governors", "epps", "epb", "gpu_min", "gpu_state", "cpu_min", "cpu_max", "rapl", "boosted", "demoted"):
                saved.setdefault(k, {})

        # 1. ananicy-cpp
        if sysctl_bin and saved.get("ananicy_was_active"):
            rc, _ = _gbp_run([sysctl_bin, "is-active", "--quiet", "ananicy-cpp"])
            if pause_ananicy and rc == 0:
                _gbp_run([sysctl_bin, "stop", "ananicy-cpp"], timeout=5)
            elif not pause_ananicy and rc != 0:
                _gbp_run([sysctl_bin, "start", "ananicy-cpp"], timeout=5)

        # 2. CPU governor / EPP / Turbo / Boost
        if set_cpu_gov or oc_sustained_boost:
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
            if boost_path.exists():
                _gbp_write(boost_path, "1")
        elif already_active:
            for gf, old_v in saved["governors"].items():
                _gbp_write(Path(gf), old_v)
            for ef, old_v in saved["epps"].items():
                _gbp_write(Path(ef), old_v)
            if saved.get("no_turbo") is not None and turbo_path.exists():
                _gbp_write(turbo_path, str(saved["no_turbo"]))
            if saved.get("cpufreq_boost") is not None and boost_path.exists():
                _gbp_write(boost_path, str(saved["cpufreq_boost"]))
            if ppc_bin and saved.get("power_profile"):
                _gbp_run([ppc_bin, "set", saved["power_profile"]], timeout=4)

        # 3. Max Sustained Boost: EPB=0 + RAPL PL1 max_power_uw resmi vendor (bila dibuka BIOS)
        rapl_res = {"ok": False, "applied": []}
        if oc_sustained_boost:
            for bf in sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*/power/energy_perf_bias")):
                _gbp_write(bf, "0")
            rapl_res = _gbp_apply_rapl_spec(True, saved)
        elif already_active:
            for bf, old_v in (saved.get("epb") or {}).items():
                _gbp_write(Path(bf), str(old_v))
            _gbp_apply_rapl_spec(False, saved)

        # 4. Custom CPU Min/Max MHz
        cpu_freq_res = None
        if cpu_min_mhz > 0 or cpu_max_mhz > 0:
            cpu_freq_res = _gbp_apply_cpu_freqs(cpu_min_mhz, cpu_max_mhz)
        elif already_active:
            _gbp_restore_cpu_freqs(saved)

        # 5. Swappiness
        if set_swappiness:
            _gbp_write(swap_path, "10")
        elif already_active and saved.get("swappiness") is not None:
            _gbp_write(swap_path, str(saved["swappiness"]))

        # 6. GPU clock floor + max/boost ke RP0
        applied_gpu = _gbp_apply_gpu_clocks(gpu_mhz, unlock_max_boost=bool(oc_sustained_boost))

        # 7. Thread priority game & demote background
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
            "rapl": rapl_res,
            "boosted_games": [f"{p}:{c}" for p, c in games] if boost_threads else [],
            "demoted_bg": len(bgs) if demote_bg else 0,
        }))
        return 0

    # state == "off": kembalikan semua setelan pabrik
    if state_file.is_file():
        try:
            saved = _json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        _gbp_apply_rapl_spec(False, saved)
        for bf, old_v in (saved.get("epb") or {}).items():
            _gbp_write(Path(bf), str(old_v))
        _gbp_restore_cpu_freqs(saved)
        for gf, old_v in (saved.get("governors") or {}).items():
            _gbp_write(Path(gf), old_v)
        for ef, old_v in (saved.get("epps") or {}).items():
            _gbp_write(Path(ef), old_v)
        if saved.get("no_turbo") is not None and turbo_path.exists():
            _gbp_write(turbo_path, str(saved["no_turbo"]))
        if saved.get("cpufreq_boost") is not None and boost_path.exists():
            _gbp_write(boost_path, str(saved["cpufreq_boost"]))
        if saved.get("swappiness") is not None:
            _gbp_write(swap_path, str(saved["swappiness"]))
        gpu_restore = saved.get("gpu_state") or saved.get("gpu_min") or {}
        for fp, old_v in gpu_restore.items():
            _gbp_write(Path(fp), str(old_v))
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
# === GB_PRO_HELPER_END ==='''

HELPER_CLI_BLOCK = r'''    # === GB_PRO_CLI_START ===
    if action == "force-perf" and 3 <= len(sys.argv) <= 12 and sys.argv[2] in ("on", "off"):
        def _arg_int(idx: int, default: int) -> int:
            return int(sys.argv[idx]) if len(sys.argv) > idx and sys.argv[idx].isdigit() else default
        return cmd_force_perf(
            sys.argv[2],
            max(0, min(5000, _arg_int(3, 450))),
            1 if _arg_int(4, 1) else 0,
            1 if _arg_int(5, 1) else 0,
            1 if _arg_int(6, 1) else 0,
            1 if _arg_int(7, 1) else 0,
            1 if _arg_int(8, 1) else 0,
            max(0, min(10000, _arg_int(9, 0))),
            max(0, min(10000, _arg_int(10, 0))),
            1 if _arg_int(11, 0) else 0,
        )

    if action == "cpu-freq-cap" and len(sys.argv) == 4 and sys.argv[2].isdigit() and sys.argv[3].isdigit():
        return cmd_cpu_freq_cap(int(sys.argv[2]), int(sys.argv[3]))

    if action == "gpu-temp-cap" and len(sys.argv) == 3 and sys.argv[2].isdigit():
        return cmd_gpu_temp_cap(int(sys.argv[2]))

    if action == "rapl-cap" and len(sys.argv) == 3:
        return cmd_rapl_cap(sys.argv[2])

    if action == "oc-info" and len(sys.argv) == 2:
        return cmd_oc_info()

    if action == "boost-pid" and len(sys.argv) == 4 and sys.argv[2].isdigit():
        try:
            return cmd_boost_pid(int(sys.argv[2]), int(sys.argv[3]))
        except ValueError:
            return 2
    # === GB_PRO_CLI_END ==='''

DAEMON_PRO_CODE = r'''# === GB_PRO_DAEMON_START ===
def _gbp_install_daemon_hooks() -> None:
    import json as _json
    import os as _os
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
        "rapl_cache": {},
        "rapl_cache_ts": 0.0,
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
                    [nb, "-a", "Game Booster", "-t", "3500", title, body],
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

    def _read_cpu_clocks() -> dict:
        out = {"hw_min": 800, "hw_max": 2400, "min": None, "cur": None, "max": None, "driver": "-", "epb": None, "no_turbo": None, "boost": None}
        d0 = _P("/sys/devices/system/cpu/cpu0/cpufreq")
        if d0.is_dir():
            hm = _read_khz_mhz(d0 / "cpuinfo_min_freq")
            hx = _read_khz_mhz(d0 / "cpuinfo_max_freq")
            if hm:
                out["hw_min"] = hm
            if hx:
                out["hw_max"] = hx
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

    def _read_gpu_clocks() -> dict:
        out = {"vendor": "unknown", "min": None, "cur": None, "act": None, "max": None, "boost": None, "rp0": 650, "rpn": 100}
        for base in sorted(_P("/sys/class/drm").glob("card[0-9]*")):
            if "-" in base.name:
                continue
            for pfx, sub in (("rps_", base / "gt/gt0"), ("gt_", base)):
                if (sub / f"{pfx}min_freq_mhz").is_file():
                    out["vendor"] = "intel_i915"
                    for k, fn in (
                        ("min", "min"),
                        ("cur", "cur"),
                        ("act", "act"),
                        ("max", "max"),
                        ("boost", "boost"),
                        ("rp0", "RP0"),
                        ("rpn", "RPn"),
                    ):
                        val = _read_int(sub / f"{pfx}{fn}_freq_mhz")
                        if val is not None:
                            out[k] = val
                    return out
        if any(_P("/sys/class/drm").glob("card*/device/pp_od_clk_voltage")):
            out["vendor"] = "amdgpu_od"
        elif _sh.which("nvidia-smi"):
            out["vendor"] = "nvidia"
        return out

    def _read_oc_caps_cached() -> dict:
        now = _time.monotonic()
        if now - runtime["rapl_cache_ts"] < 10.0 and runtime["rapl_cache"]:
            return runtime["rapl_cache"]
        rc, out, _ = _run(["sudo", "-n", helper_bin, "oc-info"], timeout=4)
        if rc == 0 and out:
            try:
                data = _json.loads(out.splitlines()[-1])
                if isinstance(data, dict):
                    runtime["rapl_cache"] = data.get("rapl") or {}
                    runtime["rapl_cache_ts"] = now
            except ValueError:
                pass
        return runtime["rapl_cache"]

    def _normalize_cpu_pair(min_mhz: int, max_mhz: int) -> tuple[int, int]:
        clks = _read_cpu_clocks()
        hmin = int(clks["hw_min"])
        hmax = int(clks["hw_max"])
        mn = 0 if int(min_mhz) <= 0 else max(hmin, min(int(min_mhz), hmax))
        mx = 0 if int(max_mhz) <= 0 else max(hmin, min(int(max_mhz), hmax))
        if mn > 0 and mx > 0 and mn > mx:
            mn = mx
        return mn, mx

    def _defaults() -> dict:
        gpu_boost = True
        if main_cfg_path.is_file():
            try:
                mc = _json.loads(main_cfg_path.read_text(encoding="utf-8"))
                if isinstance(mc, dict) and "gpu_freq_boost" in mc:
                    gpu_boost = bool(mc["gpu_freq_boost"])
            except (OSError, ValueError):
                pass
        return {
            "gpu_force_render": _check_crocus(),
            "wine_force_opengl": False,
            "gpu_freq_boost": gpu_boost,
            "gpu_target_mhz": 450 if gpu_boost else 0,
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

    def _load_cfg() -> dict:
        base = _defaults()
        if pro_cfg_path.is_file():
            try:
                raw = _json.loads(pro_cfg_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    base.update({k: raw[k] for k in base if k in raw})
            except (OSError, ValueError):
                pass
        else:
            _save_cfg(base)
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
        target = int(cfg.get("gpu_target_mhz", 0) or 0)
        ts = runtime["thermal_state"]
        if ts == "capped_dynamic":
            return 0
        if ts == "capped_450" and target > 450:
            return 450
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
                runtime["last_error"] = "Perlu izin sudoers untuk cpu-freq-cap"
            else:
                runtime["last_error"] = err[:120]

    def _enter_game(self_obj, is_transition: bool = False) -> None:
        with state_lock:
            cfg = _load_cfg()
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
                    runtime["last_error"] = "Perlu izin sudoers untuk force-perf"
                else:
                    runtime["last_error"] = err[:120]
                _run(["sudo", "-n", helper_bin, "gpu-boost", "on" if gmhz > 0 else "off"], timeout=5)

            _pause_user_services(cfg)
            was = runtime["in_game"]
            runtime["in_game"] = True
            if is_transition and not was:
                ct = f"{cmin or 'auto'}-{cmax or 'max'}" if cfg.get("cpu_freq_enabled") else "auto"
                oc_txt = " • MaxBoost ON" if oc == "1" else ""
                _notify("Game Booster Pro Aktif", f"CPU: {ct} MHz • GPU floor: {gmhz if gmhz > 0 else 'Dinamis'} MHz{oc_txt}.")

    def _exit_game(self_obj, is_transition: bool = False) -> None:
        with state_lock:
            was = runtime["in_game"]
            cfg = _load_cfg()
            rc, _, err = _run(["sudo", "-n", helper_bin, "force-perf", "off"], timeout=8)
            if rc != 0:
                _run(["sudo", "-n", helper_bin, "gpu-boost", "off"], timeout=5)
                if "password" in err.lower():
                    runtime["sudo_pro_ok"] = False
            if not cfg.get("apply_cpu_on_idle", False):
                _apply_cpu_cap_direct(0, 0)
            _restore_user_services()
            runtime["in_game"] = False
            runtime["thermal_state"] = "normal"
            runtime["hot_ticks"] = 0
            runtime["cool_ticks"] = 0
            runtime["boosted_games"] = []
            runtime["demoted_bg"] = 0
            runtime["gpu_floor_mhz"] = None
            runtime["rapl_cache_ts"] = 0.0
            if is_transition and was:
                _notify("Game Booster Normal", "CPU, GPU, RAPL, EPB, ananicy & service dikembalikan.")

    def _thermal_tick(cfg: dict) -> None:
        if not cfg.get("thermal_guard_enabled", True):
            runtime["hot_ticks"] = 0
            runtime["cool_ticks"] = 0
            return
        temp = _read_cpu_temp()
        if temp is None:
            return
        lim = float(cfg.get("thermal_limit_c", 82))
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
                _notify("Thermal Guard Aktif", f"Suhu {temp:.0f}°C — CPU/GPU/RAPL dilepas ke dinamis.")
        elif temp >= lim and runtime["thermal_state"] == "normal":
            runtime["hot_ticks"] += 1
            runtime["cool_ticks"] = 0
            if runtime["hot_ticks"] >= 2:
                _run(["sudo", "-n", helper_bin, "rapl-cap", "off"], timeout=4)
                if target > 450:
                    _run(["sudo", "-n", helper_bin, "gpu-temp-cap", "450"], timeout=4)
                runtime["thermal_state"] = "capped_450"
                runtime["hot_ticks"] = 0
                _notify("Thermal Guard Aktif", f"Suhu {temp:.0f}°C — RAPL dikembalikan & GPU diturunkan.")
        elif temp <= lim - 9.0 and runtime["thermal_state"] != "normal":
            runtime["cool_ticks"] += 1
            runtime["hot_ticks"] = 0
            if runtime["cool_ticks"] >= 3:
                runtime["thermal_state"] = "normal"
                runtime["cool_ticks"] = 0
                _enter_game(None, is_transition=False)
                _notify("Thermal Guard Pulih", f"Suhu {temp:.0f}°C — profil gaming dipulihkan.")
        else:
            runtime["hot_ticks"] = 0
            runtime["cool_ticks"] = 0

    def _build_status() -> dict:
        cfg = _load_cfg()
        rc_an, _, _ = _run(["systemctl", "is-active", "--quiet", "ananicy-cpp"], timeout=2)
        rc_ls, _, _ = _run(["systemctl", "--user", "is-active", "--quiet", "localsearch-3.service"], timeout=2)
        rc_au, _, _ = _run(["systemctl", "--user", "is-enabled", "--quiet", "game-booster.service"], timeout=2)
        return {
            "ok": True,
            "cfg": cfg,
            "live": {
                "cpu": _read_cpu_clocks(),
                "gpu": _read_gpu_clocks(),
                "rapl": _read_oc_caps_cached(),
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

    def _watchdog(self_obj) -> None:
        last_mode = None
        last_reapply = 0.0
        while not self_obj.stop_event.is_set():
            cur_mode = getattr(self_obj, "mode", "idle")
            now = _time.monotonic()
            if cur_mode == "game" and last_mode != "game":
                _enter_game(self_obj, is_transition=True)
                last_reapply = now
            elif cur_mode != "game" and last_mode == "game":
                _exit_game(self_obj, is_transition=True)
            elif cur_mode == "game":
                _thermal_tick(_load_cfg())
                if now - last_reapply >= 6.0:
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
                return _build_status()
            if cmd == "pro_set_profile":
                prof = str(req.get("profile", "custom"))
                cfg = _load_cfg()
                cpu_c = _read_cpu_clocks()
                gpu_c = _read_gpu_clocks()
                hmin = int(cpu_c["hw_min"])
                hmax = int(cpu_c["hw_max"])
                rp0 = int(gpu_c.get("rp0") or 650)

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
                    return _build_status()

                if prof == "balanced":
                    cfg.update({
                        "power_balance_profile": "balanced",
                        "cpu_freq_enabled": True,
                        "cpu_min_mhz": max(hmin, min(1100, hmax)),
                        "cpu_max_mhz": max(hmin, min(1800, hmax)),
                        "gpu_freq_boost": True,
                        "gpu_target_mhz": min(450, rp0),
                        "oc_sustained_boost": True,
                    })
                elif prof == "cpu_focus":
                    cfg.update({
                        "power_balance_profile": "cpu_focus",
                        "cpu_freq_enabled": True,
                        "cpu_min_mhz": max(hmin, min(1600, hmax)),
                        "cpu_max_mhz": hmax,
                        "gpu_freq_boost": True,
                        "gpu_target_mhz": min(400, rp0),
                        "oc_sustained_boost": True,
                    })
                elif prof == "gpu_focus":
                    cfg.update({
                        "power_balance_profile": "gpu_focus",
                        "cpu_freq_enabled": True,
                        "cpu_min_mhz": hmin,
                        "cpu_max_mhz": max(hmin, min(1400, hmax)),
                        "gpu_freq_boost": True,
                        "gpu_target_mhz": rp0,
                        "oc_sustained_boost": True,
                    })
                elif prof == "max_spec":
                    cfg.update({
                        "power_balance_profile": "max_spec",
                        "cpu_freq_enabled": True,
                        "cpu_min_mhz": hmax,
                        "cpu_max_mhz": hmax,
                        "gpu_freq_boost": True,
                        "gpu_target_mhz": rp0,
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
                return _build_status()

            if cmd == "pro_set_cpu_freq":
                cfg = _load_cfg()
                try:
                    raw_min = int(req.get("min_mhz", 0) or 0)
                    raw_max = int(req.get("max_mhz", 0) or 0)
                except (TypeError, ValueError):
                    return {"ok": False, "error": "Angka MHz tidak valid"}
                mn, mx = _normalize_cpu_pair(raw_min, raw_max)
                cfg["cpu_min_mhz"] = mn
                cfg["cpu_max_mhz"] = mx
                cfg["cpu_freq_enabled"] = (mn > 0 or mx > 0)
                cfg["power_balance_profile"] = "custom"
                _save_cfg(cfg, self_obj)
                _sync_cpu_if_needed(self_obj, cfg)
                return _build_status()

            if cmd == "pro_set":
                key = str(req.get("key", ""))
                val = req.get("value")
                cfg = _load_cfg()
                if key not in cfg:
                    return {"ok": False, "error": f"Unknown key: {key}"}
                if key == "gpu_target_mhz":
                    rp0 = int(_read_gpu_clocks().get("rp0") or 650)
                    iv = int(val) if str(val).isdigit() else 0
                    if iv < 0 or iv > max(650, rp0):
                        return {"ok": False, "error": f"MHz di luar batas hardware (0-{rp0})"}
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
                        rp0 = int(_read_gpu_clocks().get("rp0") or 650)
                        if cfg[key] and int(cfg.get("gpu_target_mhz", 0)) == 0:
                            cfg["gpu_target_mhz"] = min(450, rp0)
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
                return _build_status()

            if cmd == "pro_apply_now":
                _enter_game(self_obj, is_transition=False)
                return _build_status()
            if cmd == "pro_revert_now":
                _exit_game(self_obj, is_transition=True)
                return _build_status()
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
        resp = orig_handle(self_obj, req)
        new_mode = getattr(self_obj, "mode", "idle")
        if new_mode != prev_mode:
            if new_mode == "game":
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
# === GB_PRO_DAEMON_END ==='''

UI_PRO_CODE = r'''# === GB_PRO_UI_START ===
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
        r = Adw.ActionRow(title=title, subtitle=subtitle)
        if hasattr(r, "set_use_markup"):
            r.set_use_markup(False)
        return r

    state = {
        "busy": True,
        "keep_on_close": True,
        "close_hooked": False,
        "cpu_hw_min": 800,
        "cpu_hw_max": 2400,
        "gpu_steps": [0, 400, 450, 500, 650],
        "cpu_spins_init": False,
        "last_cpu_cfg": None,
    }
    switches: dict[str, Gtk.Switch] = {}
    profile_keys = ["custom", "idle", "balanced", "cpu_focus", "gpu_focus", "max_spec"]
    profile_labels = [
        "Kustom (Manual)",
        "Idle / Default Aman",
        "Seimbang TDP (CPU 1100-1800 • GPU 450)",
        "Fokus CPU (1600-Max • GPU 400)",
        "Fokus GPU (CPU 800-1400 • GPU Max)",
        "Max Pabrik + Boost (CPU Max • GPU RP0)",
    ]
    cpu_presets = [
        ("Dinamis / Default Hardware", 0, 0),
        ("Sangat Rendah / Dingin (800-1100 MHz)", 800, 1100),
        ("Rendah Hemat Daya (800-1400 MHz)", 800, 1400),
        ("Seimbang • GPU Lega (1100-1800 MHz)", 1100, 1800),
        ("Tinggi Gaming (1400-2100 MHz)", 1400, 2100),
        ("Performa (1800-2300 MHz)", 1800, 2300),
        ("Maksimal Penuh (Kunci Max)", -1, -1),
        ("Kustom (Angka Sendiri)", None, None),
    ]

    def _build_gpu_steps(rpn: int, rp0: int) -> list[int]:
        rpn = max(50, int(rpn or 100))
        rp0 = max(rpn, int(rp0 or 650))
        steps = [x for x in (0, 350, 400, 450, 500, 550, 600, 650) if x == 0 or (rpn <= x <= rp0)]
        if rp0 not in steps:
            steps.append(rp0)
        return sorted(set(steps))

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
    status_row = _safe_row("Pro Engine & Status Hardware Asli", "Memuat status daemon...")
    hdr_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    hdr_btns.set_valign(Gtk.Align.CENTER)
    btn_boost = Gtk.Button(label="Boost Sekarang")
    btn_boost.add_css_class("suggested-action")
    btn_revert = Gtk.Button(label="Normal / Lepas")
    hdr_btns.append(btn_boost)
    hdr_btns.append(btn_revert)
    status_row.add_suffix(hdr_btns)
    group.add(status_row)

    # 2. Profil Anti-Drop / Distribusi Daya TDP
    prof_row = _safe_row(
        "Profil Daya CPU vs GPU (Anti-Drop)",
        "Cegah rebutan daya pada CPU TDP kecil; batas pabrik silikon tetap aman.",
    )
    prof_dd = Gtk.DropDown.new_from_strings(profile_labels)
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
        row = _safe_row(title, subtitle)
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

    # 3. Kontrol Sustained Boost / RAPL Spec & GPU
    _make_toggle(
        group,
        "oc_sustained_boost",
        "Max Sustained Boost (EPB=0, GPU Max/Boost=RP0 & RAPL Spec)",
        "Aktifkan bias performa penuh & naikkan PL1 hanya sampai batas resmi vendor (bila dibuka BIOS).",
    )
    _make_toggle(
        group,
        "gpu_force_render",
        "Paksa Render GPU Hardware (crocus)",
        "Set MESA_LOADER_DRIVER_OVERRIDE=crocus & LIBGL_ALWAYS_SOFTWARE=0 di Flatpak PolyMC/Sober.",
    )
    _make_toggle(
        group,
        "wine_force_opengl",
        "Paksa OpenGL Wine/Proton (WINED3D)",
        "Set PROTON_USE_WINED3D=1 untuk game Steam/Windows bila DXVK bermasalah di HD 500.",
    )

    mhz_row = _safe_row("Target Kunci Clock GPU (Dinamis → RP0)", "Dipakai saat Mode Game aktif (otomatis kembali saat keluar).")
    mhz_dd = Gtk.DropDown.new_from_strings([
        "Dinamis (100-650 MHz)", "400 MHz (Dingin)", "450 MHz (Seimbang)", "500 MHz (Agresif)", "650 MHz (Maks RP0)",
    ])
    mhz_dd.set_valign(Gtk.Align.CENTER)
    mhz_row.add_suffix(mhz_dd)
    group.add(mhz_row)

    def _on_mhz(w, _pspec) -> None:
        if state["busy"]:
            return
        idx = w.get_selected()
        steps = state["gpu_steps"]
        if 0 <= idx < len(steps):
            _async_rpc({"cmd": "pro_set", "key": "gpu_target_mhz", "value": steps[idx]}, _apply_status)

    mhz_dd.connect("notify::selected", _on_mhz)

    # 4. Kontrol CPU MHz (Hanya saat Mode Game secara default)
    _make_toggle(
        group,
        "cpu_freq_enabled",
        "Atur Manual Batas CPU MHz (Mode Game)",
        "Terapkan batas scaling_min_freq & scaling_max_freq hanya saat bermain (rollback saat selesai).",
    )
    _make_toggle(
        group,
        "apply_cpu_on_idle",
        "Kunci CPU MHz Juga Saat Idle (Tidak Disarankan)",
        "Biarkan MATI agar clock CPU otomatis turun saat game ditutup dan suhu tetap dingin.",
    )

    cpu_preset_row = _safe_row("Preset Cepat CPU MHz", "Pilih dari hemat/dingin hingga kunci maksimal hardware.")
    cpu_preset_dd = Gtk.DropDown.new_from_strings([p[0] for p in cpu_presets])
    cpu_preset_dd.set_valign(Gtk.Align.CENTER)
    cpu_preset_row.add_suffix(cpu_preset_dd)
    group.add(cpu_preset_row)

    cpu_custom_row = _safe_row("Angka Kustom CPU (Min / Max MHz)", "Rentang hardware: membaca sensor cpufreq...")
    cpu_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    cpu_box.set_valign(Gtk.Align.CENTER)

    adj_min = Gtk.Adjustment(value=800, lower=800, upper=2400, step_increment=100, page_increment=200, page_size=0)
    adj_max = Gtk.Adjustment(value=2400, lower=800, upper=2400, step_increment=100, page_increment=200, page_size=0)
    spin_min = Gtk.SpinButton(adjustment=adj_min, climb_rate=1.0, digits=0)
    spin_max = Gtk.SpinButton(adjustment=adj_max, climb_rate=1.0, digits=0)
    for sp in (spin_min, spin_max):
        sp.set_numeric(True)
        sp.set_width_chars(4)
        sp.set_valign(Gtk.Align.CENTER)

    lbl_sep = Gtk.Label(label="-")
    btn_cpu_apply = Gtk.Button(label="Simpan & Pakai")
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
        if not en or (mn == 0 and mx == 0):
            return 0
        hmax = state["cpu_hw_max"]
        if mn >= hmax and mx >= hmax:
            return 6
        for i, (_lbl, pm, px) in enumerate(cpu_presets):
            if pm is None or px is None or pm <= 0:
                continue
            cm = max(state["cpu_hw_min"], min(pm, hmax))
            cx = max(state["cpu_hw_min"], min(px, hmax))
            if mn == cm and mx == cx:
                return i
        return 7

    def _on_cpu_preset(w, _pspec) -> None:
        if state["busy"]:
            return
        idx = w.get_selected()
        if not (0 <= idx < len(cpu_presets)):
            return
        _lbl, pm, px = cpu_presets[idx]
        if pm is None or px is None:
            return
        if pm == 0 and px == 0:
            _async_rpc({"cmd": "pro_set_cpu_freq", "min_mhz": 0, "max_mhz": 0}, _apply_status)
            return
        hmin = state["cpu_hw_min"]
        hmax = state["cpu_hw_max"]
        if pm == -1 and px == -1:
            t_min, t_max = hmax, hmax
        else:
            t_min = max(hmin, min(pm, hmax))
            t_max = max(hmin, min(px, hmax))
            if t_min > t_max:
                t_min = t_max
        spin_min.set_value(float(t_min))
        spin_max.set_value(float(t_max))
        _async_rpc({"cmd": "pro_set_cpu_freq", "min_mhz": t_min, "max_mhz": t_max}, _apply_status)

    def _on_cpu_apply(_btn) -> None:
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

    # 5. Prioritas game utama
    _make_toggle(
        group,
        "force_perf_enabled",
        "Force Performance CPU & Swappiness 10",
        "Kunci governor performance, EPP, Turbo aktif, dan swappiness=10 saat Mode Game.",
    )
    _make_toggle(
        group,
        "boost_game_threads",
        "Prioritas Penuh Thread Game (nice -10 + I/O)",
        "Naikkan semua thread java/sober/wine/Steam & ionice HDD tertinggi (aman di bawah niri).",
    )
    _make_toggle(
        group,
        "pause_ananicy_on_game",
        "Jeda ananicy-cpp Saat Mode Game",
        "Cegah ananicy-cpp mereset prioritas game; otomatis hidup kembali saat selesai.",
    )
    _make_toggle(
        group,
        "demote_bg_apps",
        "Redam Aplikasi Latar Belakang",
        "Turunkan Firefox, VSCodium, & indexer ke nice +15 / I/O idle tanpa menyentuh audio/niri.",
    )

    # 6. Pengaturan lanjutan
    exp = Adw.ExpanderRow(
        title="Fitur Lanjutan: Thermal, Service &amp; Latar Belakang",
        subtitle="Kontrol suhu otomatis, jeda service, mode tutup ke background &amp; konflik daemon lama.",
    )
    group.add(exp)

    _make_toggle(
        exp,
        "thermal_guard_enabled",
        "Thermal Guard Otomatis (82°C)",
        "Lepas RAPL & turunkan GPU saat CPU ≥82°C; lepas batas CPU di ≥86°C; pulih ≤73°C.",
    )
    _make_toggle(
        exp,
        "pause_localsearch",
        "Jeda Indexer File (localsearch-3)",
        "Hentikan localsearch-3 saat main agar HDD tidak stall; hidup kembali saat selesai.",
    )
    _make_toggle(
        exp,
        "pause_heavy_user_services",
        "Jeda Bot & Remote Desktop Saat Main",
        "Hentikan sementara wa-bot, Cloudflare tunnel & cachy-remote (auto-start kembali).",
    )
    _make_toggle(
        exp,
        "keep_running_on_close",
        "Tetap Aktif di Latar Belakang Saat Ditutup",
        "Menutup jendela hanya mematikan GUI; daemon game-booster.service tetap berjalan.",
    )
    _make_toggle(
        exp,
        "lower_gui_priority",
        "Turunkan Prioritas GUI (nice +5)",
        "Cegah jendela GUI menyela thread game jika dibiarkan terbuka di workspace lain.",
    )
    _make_toggle(
        exp,
        "notify_on_game",
        "Notifikasi Desktop Mode Game",
        "Kirim notify-send saat Mode Game aktif/mati, Thermal Guard, atau GUI ditutup.",
    )
    _make_toggle(
        exp,
        "autostart_daemon",
        "Auto-Start Daemon Saat Login",
        "Aktifkan/nonaktifkan game-booster.service otomatis lewat systemd --user.",
    )

    legacy_row = _safe_row("Bersihkan Konflik niri-gamemode Lama", "Memeriksa daemon lama...")
    btn_legacy = Gtk.Button(label="Hentikan")
    btn_legacy.set_valign(Gtk.Align.CENTER)
    legacy_row.add_suffix(btn_legacy)
    exp.add_row(legacy_row)

    def _apply_status(res: dict) -> bool:
        if not res or not res.get("ok"):
            status_row.set_subtitle("Daemon belum merespons Pro API (coba restart game-booster.service).")
            return False
        cfg = res.get("cfg") or {}
        live = res.get("live") or {}
        cpu = live.get("cpu") or {}
        gpu = live.get("gpu") or {}
        rapl = live.get("rapl") or {}

        hw_min = int(cpu.get("hw_min") or 800)
        hw_max = int(cpu.get("hw_max") or 2400)
        rpn = int(gpu.get("rpn") or 100)
        rp0 = int(gpu.get("rp0") or 650)

        if hw_min != state["cpu_hw_min"] or hw_max != state["cpu_hw_max"]:
            state["cpu_hw_min"] = hw_min
            state["cpu_hw_max"] = hw_max
            adj_min.set_lower(float(hw_min))
            adj_min.set_upper(float(hw_max))
            adj_max.set_lower(float(hw_min))
            adj_max.set_upper(float(hw_max))

        c_en = bool(cfg.get("cpu_freq_enabled", False))
        c_mn = int(cfg.get("cpu_min_mhz", 0) or 0)
        c_mx = int(cfg.get("cpu_max_mhz", 0) or 0)
        cur_cpu_cfg = (c_en, c_mn, c_mx)
        steps = _build_gpu_steps(rpn, rp0)

        state["busy"] = True
        try:
            for k, sw in switches.items():
                if k == "autostart_daemon":
                    sw.set_active(bool(live.get("daemon_autostart", True)))
                elif k in cfg:
                    sw.set_active(bool(cfg[k]))
            state["keep_on_close"] = bool(cfg.get("keep_running_on_close", True))
            _set_gui_nice(bool(cfg.get("lower_gui_priority", True)))

            if steps != state["gpu_steps"]:
                state["gpu_steps"] = steps
                glabels = []
                for m in steps:
                    if m == 0:
                        glabels.append(f"Dinamis ({rpn}-{rp0} MHz)")
                    elif m == rp0:
                        glabels.append(f"{m} MHz (Maks RP0)")
                    elif m <= 400:
                        glabels.append(f"{m} MHz (Dingin)")
                    elif m <= 450:
                        glabels.append(f"{m} MHz (Seimbang)")
                    else:
                        glabels.append(f"{m} MHz (Agresif)")
                mhz_dd.set_model(Gtk.StringList.new(glabels))

            tmhz = int(cfg.get("gpu_target_mhz", 0) or 0) if cfg.get("gpu_freq_boost", False) else 0
            mhz_dd.set_selected(state["gpu_steps"].index(tmhz) if tmhz in state["gpu_steps"] else 0)

            pk = str(cfg.get("power_balance_profile", "custom"))
            prof_dd.set_selected(profile_keys.index(pk) if pk in profile_keys else 0)

            cpu_preset_dd.set_selected(_find_preset_index(c_en, c_mn, c_mx))
            if (not state["cpu_spins_init"] or cur_cpu_cfg != state["last_cpu_cfg"]) and (
                not spin_min.has_focus() and not spin_max.has_focus()
            ):
                spin_min.set_value(float(c_mn if c_mn > 0 else hw_min))
                spin_max.set_value(float(c_mx if c_mx > 0 else hw_max))
                state["cpu_spins_init"] = True
                state["last_cpu_cfg"] = cur_cpu_cfg
        finally:
            state["busy"] = False

        ctxt = f"{cpu.get('min') or '-'}/{cpu.get('cur') or '-'}/{cpu.get('max') or '-'} MHz"
        gtxt = f"min/cur/act/RP0: {gpu.get('min') or '-'}/{gpu.get('cur') or '-'}/{gpu.get('act') or '-'}/{rp0} MHz"
        temp = live.get("cpu_temp")
        ttxt = f"{temp:.0f}°C" if isinstance(temp, (int, float)) else "-"
        pl1 = rapl.get("pl1_uw")
        if pl1:
            rapl_txt = f"PL1 {pl1 / 1_000_000:.1f}W ({'headroom' if rapl.get('headroom') else 'locked'})"
        else:
            rapl_txt = "RAPL n/a"
        mode_lbl = "GAME" if live.get("in_game") else "IDLE"
        epb_txt = f"EPB:{cpu.get('epb')}" if cpu.get("epb") is not None else "EPB:-"
        warn = " • PERLU SUDOERS" if not live.get("sudo_pro_ok", True) else ""
        ts = live.get("thermal_state", "normal")
        ts_txt = f" • TG:{ts}" if ts != "normal" else ""
        status_row.set_subtitle(
            f"[{mode_lbl}] CPU {ctxt} ({epb_txt}) • GPU {gtxt} • {rapl_txt} • "
            f"Suhu {ttxt} • Swap {live.get('swappiness','-')}{ts_txt}{warn}"
        )
        apply_note = " (aktif saat game)" if not cfg.get("apply_cpu_on_idle") else " (aktif juga idle)"
        target_txt = f"{c_mn if c_mn > 0 else hw_min}-{c_mx if c_mx > 0 else hw_max} MHz{apply_note}" if c_en else "dinamis bawaan"
        cpu_custom_row.set_subtitle(
            f"Hardware terkunci max {hw_max} MHz ({cpu.get('driver','-')}) • Target: {target_txt}"
        )
        lpids = live.get("legacy_pids") or []
        if lpids:
            legacy_row.set_subtitle(f"TERDETEKSI AKTIF (PID {', '.join(map(str, lpids))}) — klik Hentikan agar tidak bentrok.")
            btn_legacy.set_sensitive(True)
        else:
            legacy_row.set_subtitle("Aman — tidak ada daemon lama niri-gamemode yang berjalan.")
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
                            [nb, "-a", "Game Booster", "-t", "3000", "Game Booster Aktif di Latar Belakang",
                             "GUI ditutup agar hemat RAM/CPU; optimasi & deteksi game tetap berjalan."],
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

    _refresh()
    GLib.idle_add(_try_hook_win)
    GLib.timeout_add_seconds(3, _poll)
# === GB_PRO_UI_END ==='''


def replace_block(txt: str, pattern: str, replacement: str, label: str, path: Path) -> str:
    new_txt, n = re.subn(pattern, lambda _: replacement, txt, count=1, flags=re.DOTALL)
    if n != 1:
        raise SystemExit(f"Gagal: penanda {label} tidak ditemukan di {path.name}.")
    return new_txt


def main() -> int:
    BAK_DIR.mkdir(parents=True, exist_ok=True)

    # 1. helper.py
    shutil.copy2(HP_PATH, BAK_DIR / "helper.py.pre-oc")
    hp_txt = HP_PATH.read_text(encoding="utf-8")
    hp_txt = replace_block(hp_txt, r"# === GB_PRO_HELPER_START ===.*?# === GB_PRO_HELPER_END ===", HELPER_PRO_CODE, "GB_PRO_HELPER", HP_PATH)
    hp_txt = replace_block(hp_txt, r"    # === GB_PRO_CLI_START ===.*?    # === GB_PRO_CLI_END ===", HELPER_CLI_BLOCK, "GB_PRO_CLI", HP_PATH)
    compile(hp_txt, str(HP_PATH), "exec")
    HP_PATH.write_text(hp_txt, encoding="utf-8")
    print("helper.py diperbarui (dynamic RP0/hw_max, EPB=0, boost, RAPL spec guard, oc-info).")

    # 2. daemon.py
    shutil.copy2(DM_PATH, BAK_DIR / "daemon.py.pre-oc")
    dm_txt = DM_PATH.read_text(encoding="utf-8")
    dm_txt = replace_block(dm_txt, r"# === GB_PRO_DAEMON_START ===.*?# === GB_PRO_DAEMON_END ===", DAEMON_PRO_CODE, "GB_PRO_DAEMON", DM_PATH)
    compile(dm_txt, str(DM_PATH), "exec")
    DM_PATH.write_text(dm_txt, encoding="utf-8")
    print("daemon.py diperbarui (fix idle lock, profil anti-drop TDP, GPU min/cur/act/RP0).")

    # 3. ui.py (pertahankan blok Tentang & Lisensi jika ada)
    shutil.copy2(UI_PATH, BAK_DIR / "ui.py.pre-oc")
    orig_ui = UI_PATH.read_text(encoding="utf-8")
    m_about = re.search(r"(    # === GB_ABOUT_START ===.*?    # === GB_ABOUT_END ===\n+)", orig_ui, flags=re.DOTALL)
    about_block = m_about.group(1) if m_about else ""
    ui_txt = replace_block(orig_ui, r"# === GB_PRO_UI_START ===.*?# === GB_PRO_UI_END ===", UI_PRO_CODE, "GB_PRO_UI", UI_PATH)
    if about_block:
        anchor = "    _refresh()\n    GLib.idle_add(_try_hook_win)\n    GLib.timeout_add_seconds(3, _poll)"
        if anchor in ui_txt:
            ui_txt = ui_txt.replace(anchor, about_block + anchor, 1)
    compile(ui_txt, str(UI_PATH), "exec")
    UI_PATH.write_text(ui_txt, encoding="utf-8")
    print("ui.py diperbarui (profil anti-drop, toggle Max Sustained Boost, dropdown GPU dinamis, About dipertahankan).")

    # 4. Naikkan pkgrel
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
