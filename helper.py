#!/usr/bin/env python3
"""Root-only minimal helper dengan strict validation untuk GameTools."""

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


def _gbp_cpu_model() -> str:
    import platform as _pf
    cpuinfo = _gbp_read(Path("/proc/cpuinfo")) or ""
    for ln in cpuinfo.splitlines():
        if ln.lower().startswith("model name") and ":" in ln:
            val = ln.split(":", 1)[1].strip()
            if val:
                return " ".join(val.split())
    return _pf.processor() or _tr("Unknown CPU")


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
        return {"ok": False, "error": _tr("cpufreq is not available on this system")}
    hw_min = info["hw_min_khz"]
    hw_max = info["hw_max_khz"]
    avail = info["avail_khz"]

    t_min = hw_min if int(min_mhz) <= 0 else _gbp_snap_cpu_khz(min_mhz, hw_min, hw_max, avail)
    t_max = hw_max if int(max_mhz) <= 0 else _gbp_snap_cpu_khz(max_mhz, hw_min, hw_max, avail)
    if t_min > t_max:
        t_min = t_max

    ok_any = False
    for d in dirs:
        f_min = d / "scaling_min_freq"
        f_max = d / "scaling_max_freq"
        c_min = read_int(f_min)
        c_max = read_int(f_max)
        if c_min == t_min and c_max == t_max:
            ok_any = True
            continue
        if _gbp_write_bounds_safe(f_min, f_max, t_min, t_max):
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
        "model": _tr("GPU Not Detected"),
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
        cur_min = read_int(f_min)
        cur_max = read_int(f_max) or rp0
        cur_boost = read_int(f_boost) if f_boost.exists() else None
        if unlock_max_boost:
            if f_max.exists() and cur_max != rp0:
                if _gbp_write(f_max, str(rp0)):
                    cur_max = rp0
            if f_boost.exists() and cur_boost != rp0:
                _gbp_write(f_boost, str(rp0))
        if req_mhz <= 0:
            if f_max.exists() and cur_max < rp0:
                _gbp_write(f_max, str(rp0))
            if cur_min == rpn:
                return rpn
            return rpn if _gbp_write(f_min, str(rpn)) else None
        steps = [s for s in ginfo["steps_mhz"] if s > 0 and s <= rp0] or [rpn, rp0]
        target = min(steps, key=lambda s: abs(s - int(req_mhz)))
        if target > cur_max and f_max.exists():
            if _gbp_write(f_max, str(target)):
                cur_max = target
        if f_boost.exists() and cur_boost is not None and cur_boost < target:
            _gbp_write(f_boost, str(rp0 if unlock_max_boost else target))
        if cur_min == target:
            return target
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
    print(_json.dumps({"ok": False, "error": _tr("Unsupported rapl-cap mode")}))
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

    def _ppc_list_profiles() -> list[str]:
        if not ppc_bin:
            return []
        rc_l, out_l = _gbp_run([ppc_bin, "list"], timeout=3)
        if rc_l != 0 or not out_l:
            return []
        found: list[str] = []
        for ln in out_l.splitlines():
            s = ln.strip().lstrip("*").strip()
            if s.endswith(":") and " " not in s[:-1]:
                nm = s[:-1].strip().lower()
                if nm in ("performance", "balanced", "power-saver") and nm not in found:
                    found.append(nm)
        return found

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
                saved["ppc_available"] = _ppc_list_profiles()
                rc, out = _gbp_run([ppc_bin, "get"])
                if rc == 0 and out:
                    saved["power_profile"] = out.strip()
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
            cinfo_base = _gbp_cpu_freq_info()
            hw_min_khz = int(cinfo_base.get("hw_min_khz") or 0)
            hw_max_khz = int(cinfo_base.get("hw_max_khz") or 0)
            for d in _gbp_cpu_dirs():
                cmin = _gbp_read(d / "scaling_min_freq")
                cmax = _gbp_read(d / "scaling_max_freq")
                if cmin:
                    if cmin.isdigit() and 0 < hw_min_khz < hw_max_khz and int(cmin) >= hw_max_khz:
                        cmin = str(hw_min_khz)
                    saved["cpu_min"][str(d)] = cmin
                if cmax:
                    if cmax.isdigit() and 0 < hw_min_khz < hw_max_khz and int(cmax) <= hw_min_khz:
                        cmax = str(hw_max_khz)
                    saved["cpu_max"][str(d)] = cmax
            ginfo = _gbp_gpu_freq_info()
            if ginfo["vendor"] == "intel_i915" and ginfo.get("dir"):
                gt = Path(ginfo["dir"])
                pfx = ginfo["prefix"]
                g_rpn = int(ginfo.get("rpn") or 0)
                g_rp0 = int(ginfo.get("rp0") or 0)
                for fn in (f"{pfx}min_freq_mhz", f"{pfx}max_freq_mhz", f"{pfx}boost_freq_mhz"):
                    fp = gt / fn
                    val = _gbp_read(fp) if fp.exists() else None
                    if val:
                        if fn.endswith("min_freq_mhz") and val.isdigit() and 0 < g_rpn < g_rp0 and int(val) > g_rpn:
                            val = str(g_rpn)
                        elif (fn.endswith("max_freq_mhz") or fn.endswith("boost_freq_mhz")) and val.isdigit() and 0 < g_rpn < g_rp0 and int(val) <= g_rpn:
                            val = str(g_rp0)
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

        ppc_avail = saved.get("ppc_available")
        if not isinstance(ppc_avail, list) or (ppc_bin and "ppc_available" not in saved):
            ppc_avail = _ppc_list_profiles()
            saved["ppc_available"] = ppc_avail

        # 1. ananicy-cpp
        if sysctl_bin and saved.get("ananicy_was_active"):
            rc, _ = _gbp_run([sysctl_bin, "is-active", "--quiet", "ananicy-cpp"])
            if pause_ananicy and rc == 0:
                _gbp_run([sysctl_bin, "stop", "ananicy-cpp"], timeout=5)
            elif not pause_ananicy and rc != 0:
                _gbp_run([sysctl_bin, "start", "ananicy-cpp"], timeout=5)

        # 2. CPU governor / EPP / Turbo / Boost
        if set_cpu_gov or oc_sustained_boost:
            if ppc_bin and "performance" in ppc_avail:
                rc_p, cur_p = _gbp_run([ppc_bin, "get"])
                if rc_p != 0 or cur_p.strip() != "performance":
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
            if ppc_bin and saved.get("power_profile") and (not ppc_avail or saved["power_profile"] in ppc_avail):
                rc_p, cur_p = _gbp_run([ppc_bin, "get"])
                if rc_p != 0 or cur_p.strip() != saved["power_profile"]:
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
            "ppc_perf_supported": ("performance" in ppc_avail),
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
        ppc_avail_off = saved.get("ppc_available") if isinstance(saved.get("ppc_available"), list) else _ppc_list_profiles()
        orig_pp = str(saved.get("power_profile") or "").strip()
        if ppc_bin and orig_pp and (not ppc_avail_off or orig_pp in ppc_avail_off):
            rc_p, cur_p = _gbp_run([ppc_bin, "get"])
            if rc_p != 0 or cur_p.strip() != orig_pp:
                _gbp_run([ppc_bin, "set", orig_pp], timeout=4)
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
        if saved.get("gpu_vendor") == "intel_i915":
            min_items = [(fp, v) for fp, v in gpu_restore.items() if fp.endswith("min_freq_mhz")]
            max_items = [(fp, v) for fp, v in gpu_restore.items() if fp.endswith("max_freq_mhz")]
            other_items = [(fp, v) for fp, v in gpu_restore.items() if not (fp.endswith("min_freq_mhz") or fp.endswith("max_freq_mhz"))]
            for fp, old_v in min_items:
                p_min = Path(fp)
                p_max = p_min.parent / p_min.name.replace("min_freq_mhz", "max_freq_mhz")
                cur_max = read_int(p_max)
                if cur_max is not None and str(old_v).isdigit() and int(old_v) > cur_max:
                    for mfp, mv in max_items:
                        _gbp_write(Path(mfp), str(mv))
                    max_items = []
                _gbp_write(p_min, str(old_v))
            for fp, old_v in max_items + other_items:
                _gbp_write(Path(fp), str(old_v))
        else:
            for fp, old_v in gpu_restore.items():
                _gbp_write(Path(fp), str(old_v))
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
