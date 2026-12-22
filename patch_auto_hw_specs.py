from pathlib import Path
import re
import shutil

PKG_DIR = Path("/home/yuda/niri-gamemode-src")
HP_PATH = PKG_DIR / "helper.py"
DM_PATH = PKG_DIR / "daemon.py"
UI_PATH = PKG_DIR / "ui.py"
PB_PATH = PKG_DIR / "PKGBUILD"
INST_PATH = PKG_DIR / "game-booster.install"
WIN_PATH = PKG_DIR / "windows" / "game_booster_win.py"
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


def _gbp_cpu_model() -> str:
    import platform as _pf
    cpuinfo = _gbp_read(Path("/proc/cpuinfo")) or ""
    for ln in cpuinfo.splitlines():
        if ln.lower().startswith("model name") and ":" in ln:
            val = ln.split(":", 1)[1].strip()
            if val:
                return " ".join(val.split())
    return _pf.processor() or "CPU Tidak Diketahui"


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
        "supported": False,
        "model": _gbp_cpu_model(),
        "hw_min_khz": 0,
        "hw_max_khz": 0,
        "cur_min_khz": None,
        "cur_khz": None,
        "cur_max_khz": None,
        "avail_khz": [],
        "avail_mhz": [],
        "driver": "-",
        "pstate_status": _gbp_read(Path("/sys/devices/system/cpu/intel_pstate/status")) or "-",
        "boost": _gbp_read(boost_p) if boost_p.is_file() else None,
        "no_turbo": _gbp_read(turbo_p) if turbo_p.is_file() else None,
        "multiplier_locked": True,
    }
    if not dirs:
        return info

    d0 = dirs[0]
    raw_avail = _gbp_read(d0 / "scaling_available_frequencies")
    avail_khz = sorted({int(x) for x in raw_avail.split() if x.isdigit()}) if raw_avail else []
    hw_min = read_int(d0 / "cpuinfo_min_freq") or (avail_khz[0] if avail_khz else None)
    hw_max = read_int(d0 / "cpuinfo_max_freq") or (avail_khz[-1] if avail_khz else None)
    if not hw_min or not hw_max or hw_max < hw_min:
        return info

    info["supported"] = True
    info["hw_min_khz"] = hw_min
    info["hw_max_khz"] = hw_max
    info["cur_min_khz"] = read_int(d0 / "scaling_min_freq")
    info["cur_khz"] = read_int(d0 / "scaling_cur_freq")
    info["cur_max_khz"] = read_int(d0 / "scaling_max_freq")
    info["driver"] = _gbp_read(d0 / "scaling_driver") or "-"
    info["avail_khz"] = avail_khz
    info["avail_mhz"] = sorted({round(k / 1000) for k in avail_khz})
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
    info = _gbp_cpu_freq_info()
    if not dirs or not info.get("supported"):
        return {"ok": False, "error": "cpufreq tidak tersedia di sistem ini"}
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

    restored = 0
    for key, old_v in list((saved.get("rapl") or {}).items()):
        if old_v and str(old_v).isdigit():
            if _gbp_write(Path(key), str(old_v)):
                restored += 1
    return {"ok": True, "restored": restored}


def _gbp_detect_gpu_name(card_dir: Path | None, default_name: str) -> str:
    import shutil as _sh
    if card_dir is not None:
        uev = _gbp_read(card_dir / "device/uevent") or ""
        slot = ""
        for ln in uev.splitlines():
            if ln.startswith("PCI_SLOT_NAME="):
                slot = ln.split("=", 1)[1].strip()
                break
        if slot and _sh.which("lspci"):
            rc, out = _gbp_run(["lspci", "-s", slot], timeout=2)
            if rc == 0 and ":" in out:
                desc = out.split(":", 2)[-1].strip()
                if desc:
                    return desc
    return default_name


def _gbp_gpu_freq_info() -> dict:
    import re as _re
    import shutil as _sh

    info = {
        "supported": False,
        "vendor": "unsupported",
        "model": "GPU Tidak Terdeteksi",
        "dir": None,
        "prefix": "",
        "min": None,
        "cur": None,
        "act": None,
        "max": None,
        "boost": None,
        "rp0": 0,
        "rpn": 0,
        "steps_mhz": [0],
    }

    # 1. Intel i915 / xe
    gt = find_intel_gt_dir()
    if gt is not None:
        pfx = "rps_" if (gt / "rps_min_freq_mhz").exists() else "gt_"
        rp0 = read_int(gt / f"{pfx}RP0_freq_mhz") or read_int(gt / f"{pfx}max_freq_mhz") or 0
        rpn = read_int(gt / f"{pfx}RPn_freq_mhz") or read_int(gt / f"{pfx}min_freq_mhz") or 0
        card_dir = gt.parent.parent if gt.name == "gt0" else gt
        model = _gbp_detect_gpu_name(card_dir, "Intel Integrated Graphics")
        if rp0 > 0 and rpn > 0 and rp0 >= rpn:
            step = 50 if (rp0 - rpn) <= 1200 else 100
            steps = [0] + list(range(rpn, rp0 + 1, step))
            if rp0 not in steps:
                steps.append(rp0)
            info.update({
                "supported": True,
                "vendor": "intel_i915",
                "model": model,
                "dir": str(gt),
                "prefix": pfx,
                "min": read_int(gt / f"{pfx}min_freq_mhz"),
                "cur": read_int(gt / f"{pfx}cur_freq_mhz"),
                "act": read_int(gt / f"{pfx}act_freq_mhz"),
                "max": read_int(gt / f"{pfx}max_freq_mhz"),
                "boost": read_int(gt / f"{pfx}boost_freq_mhz"),
                "rp0": rp0,
                "rpn": rpn,
                "steps_mhz": sorted(set(steps)),
            })
            return info

    # 2. AMD Radeon (amdgpu pp_dpm_sclk)
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
        if "-" in card.name:
            continue
        sclk = card / "device/pp_dpm_sclk"
        if sclk.is_file():
            raw = _gbp_read(sclk) or ""
            states: list[tuple[int, int, bool]] = []
            for ln in raw.splitlines():
                m = _re.match(r"^\s*(\d+)\s*:\s*(\d+)\s*mhz(\s*\*)?", ln, _re.I)
                if m:
                    states.append((int(m.group(1)), int(m.group(2)), bool(m.group(3))))
            if states:
                mhz_list = sorted({m for _, m, _ in states})
                cur_mhz = next((m for _, m, act in states if act), mhz_list[0])
                rpn, rp0 = mhz_list[0], mhz_list[-1]
                info.update({
                    "supported": True,
                    "vendor": "amdgpu",
                    "model": _gbp_detect_gpu_name(card, "AMD Radeon Graphics"),
                    "dir": str(card / "device"),
                    "min": rpn,
                    "cur": cur_mhz,
                    "act": cur_mhz,
                    "max": rp0,
                    "boost": rp0,
                    "rp0": rp0,
                    "rpn": rpn,
                    "steps_mhz": [0] + mhz_list,
                })
                return info

    # 3. NVIDIA (nvidia-smi)
    if _sh.which("nvidia-smi"):
        rc, out = _gbp_run(
            ["nvidia-smi", "--query-gpu=name,clocks.min.graphics,clocks.max.graphics,clocks.current.graphics", "--format=csv,noheader,nounits"],
            timeout=3,
        )
        if rc == 0 and out:
            parts = [p.strip() for p in out.splitlines()[0].split(",")]
            if len(parts) >= 4 and parts[1].isdigit() and parts[2].isdigit():
                rpn, rp0 = int(parts[1]), int(parts[2])
                cur_mhz = int(parts[3]) if parts[3].isdigit() else rpn
                step = max(100, ((rp0 - rpn) // 6 // 50) * 50) if rp0 > rpn else 100
                steps = [0] + list(range(rpn, rp0 + 1, step))
                if rp0 not in steps:
                    steps.append(rp0)
                info.update({
                    "supported": True,
                    "vendor": "nvidia",
                    "model": parts[0] or "NVIDIA GPU",
                    "min": rpn,
                    "cur": cur_mhz,
                    "act": cur_mhz,
                    "max": rp0,
                    "boost": rp0,
                    "rp0": rp0,
                    "rpn": rpn,
                    "steps_mhz": sorted(set(steps)),
                })
                return info

    for card in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
        if "-" not in card.name and (card / "device/uevent").is_file():
            info["model"] = _gbp_detect_gpu_name(card, "GPU Standar")
            break
    return info


def _gbp_apply_gpu_clocks(req_mhz: int, unlock_max_boost: bool = False) -> int | None:
    import re as _re
    import shutil as _sh

    ginfo = _gbp_gpu_freq_info()
    if not ginfo.get("supported"):
        return None
    vendor = ginfo["vendor"]
    rpn = int(ginfo["rpn"])
    rp0 = int(ginfo["rp0"])

    if vendor == "intel_i915" and ginfo.get("dir"):
        gt = Path(ginfo["dir"])
        pfx = ginfo["prefix"]
        f_min = gt / f"{pfx}min_freq_mhz"
        f_max = gt / f"{pfx}max_freq_mhz"
        f_boost = gt / f"{pfx}boost_freq_mhz"
        if unlock_max_boost:
            if f_max.exists():
                _gbp_write(f_max, str(rp0))
            if f_boost.exists():
                _gbp_write(f_boost, str(rp0))
        cur_max = read_int(f_max) or rp0
        cap = rp0 if unlock_max_boost else min(rp0, cur_max)
        if req_mhz <= 0:
            return rpn if _gbp_write(f_min, str(rpn)) else None
        steps = [s for s in ginfo["steps_mhz"] if s > 0 and s <= cap] or [rpn, cap]
        target = min(steps, key=lambda s: abs(s - int(req_mhz)))
        if target > cur_max and f_max.exists():
            _gbp_write(f_max, str(target))
        return target if _gbp_write(f_min, str(target)) else None

    if vendor == "amdgpu" and ginfo.get("dir"):
        dev = Path(ginfo["dir"])
        f_lvl = dev / "power_dpm_force_performance_level"
        f_sclk = dev / "pp_dpm_sclk"
        if req_mhz <= 0:
            _gbp_write(f_lvl, "auto")
            return rpn
        raw = _gbp_read(f_sclk) or ""
        states: list[tuple[int, int]] = []
        for ln in raw.splitlines():
            m = _re.match(r"^\s*(\d+)\s*:\s*(\d+)\s*mhz", ln, _re.I)
            if m:
                states.append((int(m.group(1)), int(m.group(2))))
        if not states:
            return None
        target_mhz = min((m for _, m in states), key=lambda m: abs(m - int(req_mhz)))
        chosen = [str(idx) for idx, m in states if m >= target_mhz] or [str(states[-1][0])]
        if _gbp_write(f_lvl, "manual") and _gbp_write(f_sclk, " ".join(chosen)):
            return target_mhz
        return None

    if vendor == "nvidia" and _sh.which("nvidia-smi"):
        if req_mhz <= 0:
            rc, _ = _gbp_run(["nvidia-smi", "-rgc"], timeout=4)
            return rpn if rc == 0 else None
        target = max(rpn, min(int(req_mhz), rp0))
        rc, _ = _gbp_run(["nvidia-smi", "-lgc", f"{target},{rp0}"], timeout=4)
        return target if rc == 0 else None

    return None


def _gbp_oc_caps() -> dict:
    cpu = _gbp_cpu_freq_info()
    gpu = _gbp_gpu_freq_info()
    rapl = _gbp_rapl_info()
    epb_files = sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*/power/energy_perf_bias"))
    hw_min_m = round(cpu["hw_min_khz"] / 1000) if cpu["hw_min_khz"] else 0
    hw_max_m = round(cpu["hw_max_khz"] / 1000) if cpu["hw_max_khz"] else 0
    hw_sig = f"{cpu['model']}|{hw_min_m}-{hw_max_m}|{gpu['model']}|{gpu['rpn']}-{gpu['rp0']}"
    return {
        "ok": True,
        "hw_sig": hw_sig,
        "cpu": {
            "supported": cpu["supported"],
            "model": cpu["model"],
            "hw_min_mhz": hw_min_m,
            "hw_max_mhz": hw_max_m,
            "min_mhz": round(cpu["cur_min_khz"] / 1000) if cpu["cur_min_khz"] else None,
            "cur_mhz": round(cpu["cur_khz"] / 1000) if cpu["cur_khz"] else None,
            "max_mhz": round(cpu["cur_max_khz"] / 1000) if cpu["cur_max_khz"] else None,
            "avail_mhz": cpu["avail_mhz"],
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
        "patch_gb_pro", "patch_cpu_freq", "patch_overclock", "patch_auto_hw", "patch_force_perf",
        "steamwebhelper", "discord",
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
    gpu_mhz: int = 0,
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
                "gpu_vendor": _gbp_gpu_freq_info().get("vendor", "unsupported"),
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
            ginfo = _gbp_gpu_freq_info()
            if ginfo["vendor"] == "intel_i915" and ginfo.get("dir"):
                gt = Path(ginfo["dir"])
                pfx = ginfo["prefix"]
                for fn in (f"{pfx}min_freq_mhz", f"{pfx}max_freq_mhz", f"{pfx}boost_freq_mhz"):
                    fp = gt / fn
                    val = _gbp_read(fp) if fp.exists() else None
                    if val:
                        saved["gpu_state"][str(fp)] = val
                        if fn.endswith("min_freq_mhz"):
                            saved["gpu_min"][str(fp)] = val
            elif ginfo["vendor"] == "amdgpu" and ginfo.get("dir"):
                lvl = Path(ginfo["dir"]) / "power_dpm_force_performance_level"
                if lvl.is_file():
                    saved["gpu_state"][str(lvl)] = _gbp_read(lvl) or "auto"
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

        # 3. Max Sustained Boost: EPB=0 + RAPL PL1 max_power_uw resmi vendor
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

        # 6. GPU clock floor + max/boost ke RP0 (multi-vendor)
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
        if saved.get("gpu_vendor") == "nvidia" and _sh.which("nvidia-smi"):
            _gbp_run(["nvidia-smi", "-rgc"], timeout=4)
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
            max(0, min(10000, _arg_int(3, 0))),
            1 if _arg_int(4, 1) else 0,
            1 if _arg_int(5, 1) else 0,
            1 if _arg_int(6, 1) else 0,
            1 if _arg_int(7, 1) else 0,
            1 if _arg_int(8, 1) else 0,
            max(0, min(15000, _arg_int(9, 0))),
            max(0, min(15000, _arg_int(10, 0))),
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
        return _pf.processor() or "CPU Tidak Diketahui"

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
            "model": "GPU Tidak Terdeteksi",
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
        if not force and now - runtime["oc_cache_ts"] < 10.0 and runtime["oc_cache"]:
            return runtime["oc_cache"]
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
                runtime["last_error"] = "Perlu izin sudoers untuk cpu-freq-cap"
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
            cfg = _load_cfg(self_obj)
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
            runtime["oc_cache_ts"] = 0.0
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
                _notify("Thermal Guard Aktif", f"Suhu {temp:.0f}°C — CPU/GPU/RAPL dilepas ke dinamis.")
        elif temp >= lim and runtime["thermal_state"] == "normal":
            runtime["hot_ticks"] += 1
            runtime["cool_ticks"] = 0
            if runtime["hot_ticks"] >= 2:
                _run(["sudo", "-n", helper_bin, "rapl-cap", "off"], timeout=4)
                if mid_gpu > 0 and target > mid_gpu:
                    _run(["sudo", "-n", helper_bin, "gpu-temp-cap", str(mid_gpu)], timeout=4)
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

    def _build_status(self_obj=None) -> dict:
        cfg = _load_cfg(self_obj)
        caps = _read_oc_caps_cached()
        rc_an, _, _ = _run(["systemctl", "is-active", "--quiet", "ananicy-cpp"], timeout=2)
        rc_ls, _, _ = _run(["systemctl", "--user", "is-active", "--quiet", "localsearch-3.service"], timeout=2)
        rc_au, _, _ = _run(["systemctl", "--user", "is-enabled", "--quiet", "game-booster.service"], timeout=2)
        return {
            "ok": True,
            "cfg": cfg,
            "live": {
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

    def _watchdog(self_obj) -> None:
        _sanitize_main_config()
        _load_cfg(self_obj)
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
                _thermal_tick(_load_cfg(self_obj))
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
                    return {"ok": False, "error": "Angka MHz tidak valid"}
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

    def _snap_mhz(val: int, hmin: int, hmax: int, avail: list[int]) -> int:
        clamped = max(hmin, min(int(val), hmax))
        if avail:
            return min(avail, key=lambda x: abs(x - clamped))
        step = 100 if (hmax - hmin) >= 1200 else 50
        snapped = hmin + round((clamped - hmin) / step) * step
        return max(hmin, min(snapped, hmax))

    def _build_dynamic_cpu_presets(hmin: int, hmax: int, avail: list[int]) -> list[tuple[str, int | None, int | None]]:
        if hmin <= 0 or hmax < hmin:
            return [("Tidak Didukung Hardware Ini", None, None)]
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
            (f"Dinamis ({hmin}-{hmax} MHz • Default)", 0, 0),
            (f"Sangat Rendah / Dingin ({hmin}-{p1_hi} MHz)", hmin, p1_hi),
            (f"Rendah Hemat Daya ({hmin}-{p2_hi} MHz)", hmin, p2_hi),
            (f"Seimbang • GPU Lega ({p3_lo}-{p3_hi} MHz)", p3_lo, p3_hi),
            (f"Tinggi Gaming ({p4_lo}-{p4_hi} MHz)", p4_lo, p4_hi),
            (f"Performa Tinggi ({p5_lo}-{p5_hi} MHz)", p5_lo, p5_hi),
            (f"Maksimal Penuh ({hmax}-{hmax} MHz)", hmax, hmax),
            ("Kustom (Angka Sendiri)", None, None),
        ]

    state = {
        "busy": True,
        "keep_on_close": True,
        "close_hooked": False,
        "cpu_supported": True,
        "cpu_hw_min": 0,
        "cpu_hw_max": 0,
        "cpu_avail": [],
        "cpu_presets": [("Membaca spesifikasi CPU...", None, None)],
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
    status_row = _safe_row("Pro Engine & Status Hardware Asli", "Memuat sensor kernel...")
    hdr_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    hdr_btns.set_valign(Gtk.Align.CENTER)
    btn_boost = Gtk.Button(label="Boost Sekarang")
    btn_boost.add_css_class("suggested-action")
    btn_revert = Gtk.Button(label="Normal / Lepas")
    hdr_btns.append(btn_boost)
    hdr_btns.append(btn_revert)
    status_row.add_suffix(hdr_btns)
    group.add(status_row)

    # 2. Info Spesifikasi Hardware Terdeteksi Otomatis
    hw_spec_row = _safe_row(
        "Spesifikasi Hardware Terdeteksi (Otomatis)",
        "Mendeteksi CPU & GPU sistem...",
    )
    group.add(hw_spec_row)

    # 3. Profil Anti-Drop / Distribusi Daya TDP (label dinamis mengikuti hardware)
    prof_row = _safe_row(
        "Profil Daya CPU vs GPU (Anti-Drop)",
        "Otomatis menyesuaikan rentang MHz CPU & GPU laptop/PC ini.",
    )
    prof_dd = Gtk.DropDown.new_from_strings(["Membaca spesifikasi hardware..."])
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

    # 4. Kontrol Sustained Boost & GPU
    _make_toggle(
        group,
        "oc_sustained_boost",
        "Max Sustained Boost (EPB=0, GPU Max/Boost & RAPL Spec)",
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
        "Set PROTON_USE_WINED3D=1 untuk game Steam/Windows bila DXVK bermasalah.",
    )

    mhz_row = _safe_row("Target Kunci Clock GPU", "Membaca rentang frekuensi GPU sistem...")
    mhz_dd = Gtk.DropDown.new_from_strings(["Membaca spesifikasi GPU..."])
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
        "Atur Manual Batas CPU MHz (Mode Game)",
        "Terapkan batas scaling_min_freq & scaling_max_freq hanya saat bermain (rollback saat selesai).",
    )
    _make_toggle(
        group,
        "apply_cpu_on_idle",
        "Kunci CPU MHz Juga Saat Idle (Tidak Disarankan)",
        "Biarkan MATI agar clock CPU otomatis turun saat game ditutup dan suhu tetap dingin.",
    )

    cpu_preset_row = _safe_row("Preset Cepat CPU MHz", "Menyesuaikan otomatis rentang MHz prosesor sistem.")
    cpu_preset_dd = Gtk.DropDown.new_from_strings(["Membaca spesifikasi CPU..."])
    cpu_preset_dd.set_valign(Gtk.Align.CENTER)
    cpu_preset_row.add_suffix(cpu_preset_dd)
    group.add(cpu_preset_row)

    cpu_custom_row = _safe_row("Angka Kustom CPU (Min / Max MHz)", "Membaca batas frekuensi hardware...")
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
        "Force Performance CPU & Swappiness 10",
        "Kunci governor performance, EPP, Turbo aktif, dan swappiness=10 saat Mode Game.",
    )
    _make_toggle(
        group,
        "boost_game_threads",
        "Prioritas Penuh Thread Game (nice -10 + I/O)",
        "Naikkan semua thread java/sober/wine/Steam & ionice tertinggi (aman di bawah compositor).",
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
        "Turunkan browser, editor, & indexer ke nice +15 / I/O idle tanpa menyentuh audio/compositor.",
    )

    # 7. Pengaturan lanjutan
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
        "Hentikan localsearch-3 saat main agar storage tidak stall; hidup kembali saat selesai.",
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

        cpu_sup = bool(cpu.get("supported", False))
        hw_min = int(cpu.get("hw_min") or 0)
        hw_max = int(cpu.get("hw_max") or 0)
        avail_mhz = list(cpu.get("avail_mhz") or [])
        cpu_model = str(cpu.get("model") or "CPU Tidak Diketahui")

        gpu_sup = bool(gpu.get("supported", False))
        rpn = int(gpu.get("rpn") or 0)
        rp0 = int(gpu.get("rp0") or 0)
        gpu_model = str(gpu.get("model") or "GPU Tidak Terdeteksi")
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
                    state["cpu_presets"] = [("Tidak Didukung Hardware Ini", None, None)]
                    cpu_preset_dd.set_model(Gtk.StringList.new(["Tidak Didukung Hardware Ini"]))

                for w_cpu in (cpu_preset_dd, spin_min, spin_max, btn_cpu_apply, btn_cpu_reset):
                    w_cpu.set_sensitive(cpu_sup)
                if "cpu_freq_enabled" in switches:
                    switches["cpu_freq_enabled"].set_sensitive(cpu_sup)

                if gpu_sup and len(steps) > 1:
                    glabels = []
                    mid_idx = max(1, (len(steps) - 1) // 2)
                    for i_m, m in enumerate(steps):
                        if m == 0:
                            glabels.append(f"Dinamis ({rpn}-{rp0} MHz)")
                        elif m == rp0:
                            glabels.append(f"{m} MHz (Maks RP0)")
                        elif i_m == 1:
                            glabels.append(f"{m} MHz (Hemat)")
                        elif i_m == mid_idx:
                            glabels.append(f"{m} MHz (Seimbang)")
                        else:
                            glabels.append(f"{m} MHz")
                    mhz_dd.set_model(Gtk.StringList.new(glabels))
                    mhz_dd.set_sensitive(True)
                    mhz_row.set_subtitle(f"Rentang hardware {gpu_model}: {rpn}–{rp0} MHz (otomatis kembali saat keluar).")
                else:
                    mhz_dd.set_model(Gtk.StringList.new(["Tidak Didukung Hardware Ini"]))
                    mhz_dd.set_sensitive(False)
                    mhz_row.set_subtitle(f"{gpu_model} tidak mengekspos pengaturan clock MHz di kernel.")

                # Label profil daya otomatis mengikuti CPU & GPU user
                span = max(0, hw_max - hw_min)
                b_lo = _snap_mhz(hw_min + round(span * 0.25), hw_min, hw_max, avail_mhz) if cpu_sup else 0
                b_hi = _snap_mhz(hw_min + round(span * 0.65), hw_min, hw_max, avail_mhz) if cpu_sup else 0
                cf_lo = _snap_mhz(hw_min + round(span * 0.55), hw_min, hw_max, avail_mhz) if cpu_sup else 0
                gf_hi = _snap_mhz(hw_min + round(span * 0.40), hw_min, hw_max, avail_mhz) if cpu_sup else 0
                g_bal = min([s for s in steps if s > 0], key=lambda s: abs(s - (rpn + round((rp0 - rpn) * 0.65)))) if (gpu_sup and len(steps) > 1) else 0
                g_low = min([s for s in steps if s > 0], key=lambda s: abs(s - (rpn + round((rp0 - rpn) * 0.45)))) if (gpu_sup and len(steps) > 1) else 0
                prof_labels = [
                    "Kustom (Manual)",
                    "Idle / Default Aman",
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
        hw_spec_row.set_subtitle(f"CPU: {cpu_spec_txt}  •  GPU: {gpu_spec_txt}")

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
        warn = " • PERLU SUDOERS" if not live.get("sudo_pro_ok", True) else ""
        ts = live.get("thermal_state", "normal")
        ts_txt = f" • TG:{ts}" if ts != "normal" else ""
        status_row.set_subtitle(
            f"[{mode_lbl}] CPU {ctxt} ({epb_txt}) • GPU {gtxt} • {rapl_txt} • "
            f"Suhu {ttxt} • Swap {live.get('swappiness','-')}{ts_txt}{warn}"
        )
        if cpu_sup:
            apply_note = " (aktif saat game)" if not cfg.get("apply_cpu_on_idle") else " (aktif juga idle)"
            target_txt = f"{c_mn if c_mn > 0 else hw_min}-{c_mx if c_mx > 0 else hw_max} MHz{apply_note}" if c_en else "dinamis bawaan"
            cpu_custom_row.set_subtitle(
                f"Rentang hardware: {hw_min}-{hw_max} MHz ({cpu.get('driver','-')}) • Target: {target_txt}"
            )
        else:
            cpu_custom_row.set_subtitle("Driver cpufreq tidak tersedia di kernel/perangkat ini.")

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

INSTALL_SCRIPTLET = '''post_install() {
    echo "==> Game Booster Pro (Yuda Dev Software) terpasang."
    if [ -x /usr/lib/game-booster/helper.py ]; then
        echo "==> Mendeteksi spesifikasi CPU & GPU sistem:"
        /usr/lib/game-booster/helper.py oc-info 2>/dev/null || true
    fi
    echo "==> Jalankan sebagai user: systemctl --user enable --now game-booster.service"
}

post_upgrade() {
    post_install
    echo "==> Restart daemon user agar pembaruan aktif: systemctl --user restart game-booster.service"
}
'''

WIN_CODE = r'''"""Game Booster Pro v2.0.0 — Windows 10/11 Native Edition (Auto Hardware Spec Detection)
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
APP_VERSION = "2.0.0"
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
                set_proc_setting(PROCFREQMAX, 0 if mx <= 0 else mx, 0 if mx <= 0 else mx)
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

            for k, meta in (saved.get("boosted_pids") or {}).items():
                if k.isdigit() and isinstance(meta, list) and len(meta) == 2:
                    set_proc_priority(int(k), int(meta[1]))
            for k, meta in (saved.get("demoted_pids") or {}).items():
                if k.isdigit() and isinstance(meta, list) and len(meta) == 2:
                    set_proc_priority(int(k), int(meta[1]))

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
        self.cmb_preset.current(0)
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
'''


def replace_block(txt: str, pattern: str, replacement: str, label: str, path: Path) -> str:
    new_txt, n = re.subn(pattern, lambda _: replacement, txt, count=1, flags=re.DOTALL)
    if n != 1:
        raise SystemExit(f"Gagal: penanda {label} tidak ditemukan di {path.name}.")
    return new_txt


def main() -> int:
    BAK_DIR.mkdir(parents=True, exist_ok=True)

    # 1. helper.py
    shutil.copy2(HP_PATH, BAK_DIR / "helper.py.pre-autohw")
    hp_txt = HP_PATH.read_text(encoding="utf-8")
    hp_txt = replace_block(hp_txt, r"# === GB_PRO_HELPER_START ===.*?# === GB_PRO_HELPER_END ===", HELPER_PRO_CODE, "GB_PRO_HELPER", HP_PATH)
    hp_txt = replace_block(hp_txt, r"    # === GB_PRO_CLI_START ===.*?    # === GB_PRO_CLI_END ===", HELPER_CLI_BLOCK, "GB_PRO_CLI", HP_PATH)
    compile(hp_txt, str(HP_PATH), "exec")
    HP_PATH.write_text(hp_txt, encoding="utf-8")
    print("helper.py diperbarui (auto-deteksi CPU model/avail/min-max & GPU Intel/AMD/NVIDIA).")

    # 2. daemon.py
    shutil.copy2(DM_PATH, BAK_DIR / "daemon.py.pre-autohw")
    dm_txt = DM_PATH.read_text(encoding="utf-8")
    dm_txt = replace_block(dm_txt, r"# === GB_PRO_DAEMON_START ===.*?# === GB_PRO_DAEMON_END ===", DAEMON_PRO_CODE, "GB_PRO_DAEMON", DM_PATH)
    compile(dm_txt, str(DM_PATH), "exec")
    DM_PATH.write_text(dm_txt, encoding="utf-8")
    print("daemon.py diperbarui (auto-kalibrasi hardware saat install / pindah PC).")

    # 3. ui.py (pertahankan blok Tentang & Lisensi)
    shutil.copy2(UI_PATH, BAK_DIR / "ui.py.pre-autohw")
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
    print("ui.py diperbarui (preset CPU/GPU & profil daya dinamis mengikuti hardware user).")

    # 4. windows/game_booster_win.py
    WIN_PATH.parent.mkdir(parents=True, exist_ok=True)
    if WIN_PATH.is_file():
        shutil.copy2(WIN_PATH, BAK_DIR / "game_booster_win.py.pre-autohw")
    compile(WIN_CODE, str(WIN_PATH), "exec")
    WIN_PATH.write_text(WIN_CODE, encoding="utf-8")
    print("windows/game_booster_win.py diperbarui (auto-deteksi CPU/GPU Windows + preset dinamis).")

    # 5. game-booster.install & PKGBUILD
    INST_PATH.write_text(INSTALL_SCRIPTLET, encoding="utf-8")
    pb_txt = PB_PATH.read_text(encoding="utf-8")
    if "install=" not in pb_txt:
        pb_txt = re.sub(r"(^pkgrel=\d+$)", r"\1\ninstall=game-booster.install", pb_txt, count=1, flags=re.M)
    m = re.search(r"^pkgrel=(\d+)$", pb_txt, re.M)
    if m:
        nr = int(m.group(1)) + 1
        pb_txt = pb_txt[: m.start()] + f"pkgrel={nr}" + pb_txt[m.end() :]
    PB_PATH.write_text(pb_txt, encoding="utf-8")
    print("game-booster.install ditambahkan & PKGBUILD diperbarui.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
