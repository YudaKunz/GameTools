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
        "patch_gb_pro", "patch_force_perf", "steamwebhelper", "discord",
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
) -> int:
    import json as _json
    import os as _os
    import shutil as _sh

    state_file = Path("/run/game-booster-force.json")
    sysctl_bin = _sh.which("systemctl")
    ppc_bin = _sh.which("powerprofilesctl")
    swap_path = Path("/proc/sys/vm/swappiness")
    turbo_path = Path("/sys/devices/system/cpu/intel_pstate/no_turbo")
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
            gt = find_intel_gt_dir()
            if gt is not None:
                is_rps = (gt / "rps_min_freq_mhz").exists()
                f_min = gt / ("rps_min_freq_mhz" if is_rps else "gt_min_freq_mhz")
                cur_min = _gbp_read(f_min)
                if cur_min:
                    saved["gpu_min"][str(f_min)] = cur_min
        else:
            for k in ("governors", "epps", "gpu_min", "boosted", "demoted"):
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

        # 3. Swappiness
        if set_swappiness:
            _gbp_write(swap_path, "10")
        elif already_active and saved.get("swappiness") is not None:
            _gbp_write(swap_path, str(saved["swappiness"]))

        # 4. GPU clock floor
        applied_gpu = _gbp_apply_gpu_floor(gpu_mhz)

        # 5. Thread priority game & demote background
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
# === GB_PRO_HELPER_END ==='''

HELPER_CLI_BLOCK = r'''    # === GB_PRO_CLI_START ===
    if action == "force-perf" and 3 <= len(sys.argv) <= 9 and sys.argv[2] in ("on", "off"):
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
        )

    if action == "gpu-temp-cap" and len(sys.argv) == 3 and sys.argv[2].isdigit():
        return cmd_gpu_temp_cap(int(sys.argv[2]))

    if action == "boost-pid" and len(sys.argv) == 4 and sys.argv[2].isdigit():
        try:
            return cmd_boost_pid(int(sys.argv[2]), int(sys.argv[3]))
        except ValueError:
            return 2
    # === GB_PRO_CLI_END ===

'''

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
    valid_mhz = (0, 400, 450, 500, 650)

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
        for app in ("org.polymc.PolyMC", "org.prismlauncher.PrismLauncher", "org.vinegarhq.Sober"):
            ov = _P.home() / f".local/share/flatpak/overrides/{app}"
            if ov.is_file():
                try:
                    t = ov.read_text(encoding="utf-8", errors="ignore")
                    if "MESA_LOADER_DRIVER_OVERRIDE=crocus" in t:
                        return True
                except OSError:
                    pass
        return False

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
            "gpu_target_mhz": 650 if gpu_boost else 0,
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
        # Sinkronkan gpu_freq_boost ke config.json utama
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

    def _read_gpu_clocks() -> dict:
        out = {"min": None, "cur": None, "max": None}
        for base in sorted(_P("/sys/class/drm").glob("card[0-9]*")):
            if "-" in base.name:
                continue
            for pfx, sub in (("rps_", base / "gt/gt0"), ("gt_", base)):
                fmin = sub / f"{pfx}min_freq_mhz"
                if fmin.is_file():
                    for k, fn in (("min", "min"), ("cur", "cur"), ("max", "max")):
                        try:
                            out[k] = int((sub / f"{pfx}{fn}_freq_mhz").read_text(encoding="utf-8").strip())
                        except (OSError, ValueError):
                            pass
                    return out
        return out

    def _read_first_line(path: str) -> str:
        try:
            return _P(path).read_text(encoding="utf-8", errors="ignore").strip()
        except OSError:
            return "-"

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
        # Jika user mematikan toggle saat game masih jalan, hidupkan kembali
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

    def _enter_game(self_obj, is_transition: bool = False) -> None:
        with state_lock:
            cfg = _load_cfg()
            gmhz = _effective_gpu_mhz(cfg)
            pa = "1" if cfg.get("pause_ananicy_on_game", True) else "0"
            bt = "1" if cfg.get("boost_game_threads", True) else "0"
            db = "1" if cfg.get("demote_bg_apps", True) else "0"
            sw = "1" if cfg.get("force_perf_enabled", True) else "0"
            cg = "1" if cfg.get("force_perf_enabled", True) else "0"

            rc, out, err = _run(
                ["sudo", "-n", helper_bin, "force-perf", "on", str(gmhz), pa, bt, db, sw, cg],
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
                msg = f"GPU floor: {gmhz if gmhz > 0 else 'Dinamis'} MHz • CPU/Thread diprioritaskan."
                _notify("Game Booster Pro Aktif", msg)

    def _exit_game(self_obj, is_transition: bool = False) -> None:
        with state_lock:
            was = runtime["in_game"]
            rc, _, err = _run(["sudo", "-n", helper_bin, "force-perf", "off"], timeout=8)
            if rc != 0:
                _run(["sudo", "-n", helper_bin, "gpu-boost", "off"], timeout=5)
                if "password" in err.lower():
                    runtime["sudo_pro_ok"] = False
            _restore_user_services()
            runtime["in_game"] = False
            runtime["thermal_state"] = "normal"
            runtime["hot_ticks"] = 0
            runtime["cool_ticks"] = 0
            runtime["boosted_games"] = []
            runtime["demoted_bg"] = 0
            runtime["gpu_floor_mhz"] = None
            if is_transition and was:
                _notify("Game Booster Normal", "Pengaturan CPU, GPU, ananicy & service dikembalikan.")

    def _thermal_tick(cfg: dict) -> None:
        if not cfg.get("thermal_guard_enabled", True) or not cfg.get("gpu_freq_boost", False):
            runtime["hot_ticks"] = 0
            runtime["cool_ticks"] = 0
            return
        target = int(cfg.get("gpu_target_mhz", 0) or 0)
        if target <= 0:
            return
        temp = _read_cpu_temp()
        if temp is None:
            return
        lim = float(cfg.get("thermal_limit_c", 82))
        if temp >= lim + 4.0 and runtime["thermal_state"] != "capped_dynamic":
            runtime["hot_ticks"] += 1
            runtime["cool_ticks"] = 0
            if runtime["hot_ticks"] >= 2:
                _run(["sudo", "-n", helper_bin, "gpu-temp-cap", "0"], timeout=4)
                runtime["thermal_state"] = "capped_dynamic"
                runtime["hot_ticks"] = 0
                _notify("Thermal Guard Aktif", f"Suhu {temp:.0f}°C — clock GPU dilepas ke dinamis.")
        elif temp >= lim and target > 450 and runtime["thermal_state"] == "normal":
            runtime["hot_ticks"] += 1
            runtime["cool_ticks"] = 0
            if runtime["hot_ticks"] >= 2:
                _run(["sudo", "-n", helper_bin, "gpu-temp-cap", "450"], timeout=4)
                runtime["thermal_state"] = "capped_450"
                runtime["hot_ticks"] = 0
                _notify("Thermal Guard Aktif", f"Suhu {temp:.0f}°C — clock GPU diturunkan ke 450 MHz.")
        elif temp <= lim - 9.0 and runtime["thermal_state"] != "normal":
            runtime["cool_ticks"] += 1
            runtime["hot_ticks"] = 0
            if runtime["cool_ticks"] >= 3:
                _run(["sudo", "-n", helper_bin, "gpu-temp-cap", str(target)], timeout=4)
                runtime["thermal_state"] = "normal"
                runtime["cool_ticks"] = 0
                _notify("Thermal Guard Pulih", f"Suhu {temp:.0f}°C — clock GPU kembali ke {target} MHz.")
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
                "gpu": _read_gpu_clocks(),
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

    def _wrapped_handle(self_obj, req):
        if isinstance(req, dict):
            cmd = req.get("cmd")
            if cmd == "pro_status":
                return _build_status()
            if cmd == "pro_set":
                key = str(req.get("key", ""))
                val = req.get("value")
                cfg = _load_cfg()
                if key not in cfg:
                    return {"ok": False, "error": f"Unknown key: {key}"}
                if key == "gpu_target_mhz":
                    iv = int(val) if str(val).isdigit() else 0
                    if iv not in valid_mhz:
                        return {"ok": False, "error": "Invalid MHz"}
                    cfg["gpu_target_mhz"] = iv
                    cfg["gpu_freq_boost"] = iv > 0
                elif key == "thermal_limit_c":
                    cfg["thermal_limit_c"] = max(70, min(92, int(val)))
                else:
                    cfg[key] = bool(val)
                    if key == "gpu_freq_boost":
                        if cfg[key] and int(cfg.get("gpu_target_mhz", 0)) == 0:
                            cfg["gpu_target_mhz"] = 450
                        elif not cfg[key]:
                            cfg["gpu_target_mhz"] = 0
                _save_cfg(cfg, self_obj)

                if key == "gpu_force_render":
                    _set_flatpak_crocus(bool(cfg["gpu_force_render"]))
                elif key == "wine_force_opengl":
                    _set_wine_opengl(bool(cfg["wine_force_opengl"]))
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
                s.settimeout(3.0)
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

    state = {"busy": True, "keep_on_close": True, "close_hooked": False}
    switches: dict[str, Gtk.Switch] = {}
    mhz_values = [0, 400, 450, 500, 650]
    mhz_labels = [
        "Dinamis (100-650 MHz)",
        "400 MHz (Dingin)",
        "450 MHz (Seimbang)",
        "500 MHz (Agresif)",
        "650 MHz (Mentok RP0)",
    ]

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

    # 1. Header status live + tombol Boost Sekarang
    status_row = _safe_row("Pro Engine & Fokus GPU", "Memuat status daemon...")
    btn_boost = Gtk.Button(label="Boost Sekarang")
    btn_boost.set_valign(Gtk.Align.CENTER)
    btn_boost.add_css_class("suggested-action")
    status_row.add_suffix(btn_boost)
    group.add(status_row)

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

    # 2. Kontrol GPU utama (selalu terlihat)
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

    mhz_row = _safe_row("Target Kunci Clock GPU (i915)", "Dipakai saat Mode Game aktif (otomatis kembali saat keluar).")
    mhz_dd = Gtk.DropDown.new_from_strings(mhz_labels)
    mhz_dd.set_valign(Gtk.Align.CENTER)
    mhz_row.add_suffix(mhz_dd)
    group.add(mhz_row)

    def _on_mhz(w, _pspec) -> None:
        if state["busy"]:
            return
        idx = w.get_selected()
        if 0 <= idx < len(mhz_values):
            _async_rpc({"cmd": "pro_set", "key": "gpu_target_mhz", "value": mhz_values[idx]}, _apply_status)

    mhz_dd.connect("notify::selected", _on_mhz)

    # 3. Prioritas game utama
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

    # 4. Pengaturan lanjutan (Thermal, Service & Background Daemon)
    exp = Adw.ExpanderRow(
        title="Fitur Lanjutan: Thermal, Service &amp; Latar Belakang",
        subtitle="Kontrol suhu otomatis, jeda service, mode tutup ke background & konflik daemon lama.",
    )
    group.add(exp)

    _make_toggle(
        exp,
        "thermal_guard_enabled",
        "Thermal Guard Otomatis (82°C)",
        "Turunkan clock GPU sementara ke 450/100 MHz saat CPU ≥82°C; pulih di ≤73°C.",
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
        state["busy"] = True
        try:
            for k, sw in switches.items():
                if k == "autostart_daemon":
                    sw.set_active(bool(live.get("daemon_autostart", True)))
                elif k in cfg:
                    sw.set_active(bool(cfg[k]))
            state["keep_on_close"] = bool(cfg.get("keep_running_on_close", True))
            _set_gui_nice(bool(cfg.get("lower_gui_priority", True)))
            tmhz = int(cfg.get("gpu_target_mhz", 0) or 0) if cfg.get("gpu_freq_boost", False) else 0
            mhz_dd.set_selected(mhz_values.index(tmhz) if tmhz in mhz_values else 0)
        finally:
            state["busy"] = False

        gpu = live.get("gpu") or {}
        gtxt = f"{gpu.get('min') or '-'}/{gpu.get('cur') or '-'}/{gpu.get('max') or '-'} MHz"
        temp = live.get("cpu_temp")
        ttxt = f"{temp:.0f}°C" if isinstance(temp, (int, float)) else "-"
        crocus = "ON" if live.get("flatpak_crocus") else "OFF"
        an_txt = "aktif" if live.get("ananicy_active") else "jeda"
        warn = " • PERLU IZIN SUDOERS" if not live.get("sudo_pro_ok", True) else ""
        ts = live.get("thermal_state", "normal")
        ts_txt = f" • TG:{ts}" if ts != "normal" else ""
        status_row.set_subtitle(
            f"GPU {gtxt} • Gov: {live.get('cpu_gov','-')} • Swap: {live.get('swappiness','-')} • "
            f"Suhu: {ttxt} • Crocus: {crocus} • ananicy: {an_txt}{ts_txt}{warn}"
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


def patch_helper() -> None:
    txt = HP_PATH.read_text(encoding="utf-8")
    shutil.copy2(HP_PATH, BAK_DIR / "helper.py.pre-pro")

    # Hapus blok Pro lama jika re-run
    txt = re.sub(
        r"# === GB_PRO_HELPER_START ===.*?# === GB_PRO_HELPER_END ===\s*",
        "",
        txt,
        flags=re.DOTALL,
    )
    txt = re.sub(
        r"    # === GB_PRO_CLI_START ===.*?    # === GB_PRO_CLI_END ===\s*",
        "",
        txt,
        flags=re.DOTALL,
    )
    # Bersihkan versi patch_force_perf sebelumnya jika sempat terpasang
    if "def cmd_force_perf(" in txt and "def _fp_write(" in txt:
        txt = re.sub(
            r"def _fp_write\(.*?def main\(\) -> int:\n",
            "def main() -> int:\n",
            txt,
            count=1,
            flags=re.DOTALL,
        )
        txt = re.sub(
            r'    if action == "force-perf".*?    if action == "gpu-boost"',
            '    if action == "gpu-boost"',
            txt,
            count=1,
            flags=re.DOTALL,
        )

    main_marker = "def main() -> int:\n"
    if main_marker not in txt:
        raise SystemExit("Gagal menemukan def main() di helper.py.")
    txt = txt.replace(main_marker, HELPER_PRO_CODE + "\n\n\n" + main_marker, 1)

    gpu_marker = '    if action == "gpu-boost"'
    if gpu_marker not in txt:
        raise SystemExit('Gagal menemukan cabang action == "gpu-boost" di helper.py.')
    txt = txt.replace(gpu_marker, HELPER_CLI_BLOCK + gpu_marker, 1)

    # Dukung opsional argumen MHz pada gpu-boost on <mhz>
    old_gb = (
        '    if action == "gpu-boost" and len(sys.argv) == 3 and sys.argv[2] in ("on", "off"):\n'
        '        return cmd_gpu_boost(sys.argv[2])'
    )
    new_gb = (
        '    if action == "gpu-boost" and len(sys.argv) in (3, 4) and sys.argv[2] in ("on", "off"):\n'
        '        if len(sys.argv) == 4 and sys.argv[2] == "on" and sys.argv[3].isdigit():\n'
        '            return 0 if _gbp_apply_gpu_floor(int(sys.argv[3])) is not None else 1\n'
        '        return cmd_gpu_boost(sys.argv[2])'
    )
    if old_gb in txt:
        txt = txt.replace(old_gb, new_gb, 1)

    compile(txt, str(HP_PATH), "exec")
    HP_PATH.write_text(txt, encoding="utf-8")
    print("helper.py berhasil dipatch (Pro Suite + force-perf + gpu-temp-cap).")


def patch_daemon() -> None:
    txt = DM_PATH.read_text(encoding="utf-8")
    shutil.copy2(DM_PATH, BAK_DIR / "daemon.py.pre-pro")

    txt = re.sub(
        r"# === GB_PRO_DAEMON_START ===.*?# === GB_PRO_DAEMON_END ===\s*",
        "",
        txt,
        flags=re.DOTALL,
    )

    # Auto-scan di background saat daemon startup
    old_scan = (
        "        if not self.games:\n"
        "            with self.lock:\n"
        "                self.scan_games_locked()"
    )
    new_scan = (
        "        def _startup_scan() -> None:\n"
        "            time.sleep(0.5)\n"
        "            if not self.stop_event.is_set():\n"
        "                with self.lock:\n"
        "                    self.scan_games_locked()\n"
        "\n"
        "        threading.Thread(target=_startup_scan, daemon=True).start()"
    )
    if old_scan in txt:
        txt = txt.replace(old_scan, new_scan, 1)
        print("daemon.py: auto-scan startup background diaktifkan.")

    main_guard = 'if __name__ == "__main__":'
    if main_guard not in txt:
        raise SystemExit('Gagal menemukan if __name__ == "__main__": di daemon.py.')
    txt = txt.replace(main_guard, DAEMON_PRO_CODE + "\n\n\n" + main_guard, 1)

    compile(txt, str(DM_PATH), "exec")
    DM_PATH.write_text(txt, encoding="utf-8")
    print("daemon.py berhasil dipatch (Pro API, Thermal Guard, Crocus, Service & Thread Boost).")


def patch_ui() -> None:
    txt = UI_PATH.read_text(encoding="utf-8")
    shutil.copy2(UI_PATH, BAK_DIR / "ui.py.pre-pro")

    txt = re.sub(
        r"# === GB_PRO_UI_START ===.*?# === GB_PRO_UI_END ===\s*",
        "",
        txt,
        flags=re.DOTALL,
    )
    txt = re.sub(r"^[ \t]*_gb_pro_attach_ui\(g2\)\n", "", txt, flags=re.MULTILINE)

    m_cls = re.search(r"^class\s+\w+", txt, re.MULTILINE)
    if not m_cls:
        raise SystemExit("Gagal menemukan definisi class di ui.py.")
    txt = txt[: m_cls.start()] + UI_PRO_CODE + "\n\n\n" + txt[m_cls.start() :]

    anchor = re.search(
        r'^([ \t]*)make_switch\(g2,\s*"power_profile_boost".*$',
        txt,
        re.MULTILINE,
    )
    if not anchor:
        raise SystemExit('Gagal menemukan baris make_switch(g2, "power_profile_boost", ...) di ui.py.')
    indent = anchor.group(1)
    insert_pos = anchor.end()
    txt = txt[:insert_pos] + f"\n{indent}_gb_pro_attach_ui(g2)" + txt[insert_pos:]

    compile(txt, str(UI_PATH), "exec")
    UI_PATH.write_text(txt, encoding="utf-8")
    print("ui.py berhasil dipatch (panel Pro Suite, GPU crocus ON/OFF, close-to-bg & Thermal Guard).")


def bump_pkgrel() -> None:
    pb_txt = PB_PATH.read_text(encoding="utf-8")
    m = re.search(r"^pkgrel=(\d+)$", pb_txt, re.MULTILINE)
    if m:
        nr = int(m.group(1)) + 1
        pb_txt = pb_txt[: m.start()] + f"pkgrel={nr}" + pb_txt[m.end() :]
        PB_PATH.write_text(pb_txt, encoding="utf-8")
        print(f"PKGBUILD pkgrel dinaikkan ke {nr}.")


def main() -> int:
    BAK_DIR.mkdir(parents=True, exist_ok=True)
    patch_helper()
    patch_daemon()
    patch_ui()
    bump_pkgrel()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
