from pathlib import Path
import re
import shutil

PKG_DIR = Path("/home/yuda/niri-gamemode-src")
HP_PATH = PKG_DIR / "helper.py"
PB_PATH = PKG_DIR / "PKGBUILD"
BAK_DIR = PKG_DIR / "_backup_lama"

FORCE_PERF_CODE = r'''
def _fp_write(path: Path, value: str) -> bool:
    try:
        path.write_text(str(value).strip() + "\n", encoding="utf-8")
        return True
    except OSError:
        return False


def _fp_read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return None


def _fp_run(cmd: list[str], timeout: int = 3) -> tuple[int, str]:
    import subprocess as _sp
    try:
        r = _sp.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return r.returncode, (r.stdout or "").strip()
    except (OSError, _sp.SubprocessError):
        return 1, ""


def _fp_find_pids() -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    import os as _os
    game_comms = {
        "java", "javaw", "sober", "wine64-preloader",
        "wine-preloader", "wineserver", "gamescope",
    }
    skip_words = (
        "game-booster", "niri-gamemode", "helper.py",
        "patch_force_perf", "steamwebhelper", "discord",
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
        comm = _fp_read(pdir / "comm")
        if not comm:
            continue
        comm_low = comm.lower()
        try:
            raw_cmd = (pdir / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore").lower()
        except OSError:
            continue
        if any(s in raw_cmd for s in skip_words):
            continue
        if (
            comm_low in game_comms
            or ".exe" in raw_cmd
            or "steamapps/common" in raw_cmd
            or "net.minecraft" in raw_cmd
            or "knotclient" in raw_cmd
            or "fabric-loader" in raw_cmd
        ):
            games.append((pid, comm))
        elif comm_low in bg_comms:
            bgs.append((pid, comm))
    return games, bgs


def _fp_set_pid_prio(pid: int, nice_val: int, io_class: int, io_prio: int = 0) -> None:
    import os as _os
    import shutil as _sh
    safe_nice = max(-11, min(19, int(nice_val)))
    tids: list[int] = [pid]
    task_dir = Path(f"/proc/{pid}/task")
    try:
        tids = [int(t) for t in _os.listdir(task_dir) if t.isdigit()] or [pid]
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
            chunk = [str(t) for t in tids[i : i + 40]]
            _fp_run(base + ["-p", *chunk], timeout=2)


def cmd_boost_pid(pid: int, nice_val: int) -> int:
    if pid <= 1:
        return 2
    _fp_set_pid_prio(pid, nice_val, 2, 0)
    return 0


def cmd_force_perf(state: str, gpu_mhz: int = 450) -> int:
    import json as _json
    import os as _os
    import shutil as _sh

    state_file = Path("/run/game-booster-force.json")
    sysctl_bin = _sh.which("systemctl")
    ppc_bin = _sh.which("powerprofilesctl")
    swap_path = Path("/proc/sys/vm/swappiness")
    turbo_path = Path("/sys/devices/system/cpu/intel_pstate/no_turbo")

    if state == "on":
        saved: dict = {}
        already_active = state_file.is_file()
        if already_active:
            try:
                saved = _json.loads(state_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                already_active = False
                saved = {}

        if not already_active:
            saved = {
                "governors": {},
                "epps": {},
                "no_turbo": _fp_read(turbo_path) if turbo_path.exists() else None,
                "swappiness": _fp_read(swap_path),
                "gpu_min": {},
                "ananicy_was_active": False,
                "power_profile": None,
                "boosted": {},
                "demoted": {},
            }
            if sysctl_bin:
                rc, _ = _fp_run([sysctl_bin, "is-active", "--quiet", "ananicy-cpp"])
                saved["ananicy_was_active"] = (rc == 0)
            if ppc_bin:
                rc, out = _fp_run([ppc_bin, "get"])
                if rc == 0 and out:
                    saved["power_profile"] = out
            for gfile in sorted(Path("/sys/devices/system/cpu").glob("cpu*/cpufreq/scaling_governor")):
                cur = _fp_read(gfile)
                if cur:
                    saved["governors"][str(gfile)] = cur
            for efile in sorted(Path("/sys/devices/system/cpu").glob("cpu*/cpufreq/energy_performance_preference")):
                cur = _fp_read(efile)
                if cur:
                    saved["epps"][str(efile)] = cur
            gt = find_intel_gt_dir()
            if gt is not None:
                is_rps = (gt / "rps_min_freq_mhz").exists()
                f_min = gt / ("rps_min_freq_mhz" if is_rps else "gt_min_freq_mhz")
                cur_min = _fp_read(f_min)
                if cur_min:
                    saved["gpu_min"][str(f_min)] = cur_min

        # 1. Hentikan sementara ananicy-cpp agar tidak melawan prioritas game
        if sysctl_bin and saved.get("ananicy_was_active"):
            _fp_run([sysctl_bin, "stop", "ananicy-cpp"], timeout=5)

        # 2. Paksa power profile + CPU governor + EPP + turbo aktif
        if ppc_bin:
            _fp_run([ppc_bin, "set", "performance"], timeout=4)
        for gfile in sorted(Path("/sys/devices/system/cpu").glob("cpu*/cpufreq/scaling_governor")):
            _fp_write(gfile, "performance")
        for efile in sorted(Path("/sys/devices/system/cpu").glob("cpu*/cpufreq/energy_performance_preference")):
            avail = _fp_read(efile.parent / "energy_performance_available_preferences") or ""
            if "performance" in avail.split():
                _fp_write(efile, "performance")
        if turbo_path.exists():
            _fp_write(turbo_path, "0")

        # 3. Turunkan swappiness ke 10 (hemat CPU 2 core dari kompresi ZRAM)
        _fp_write(swap_path, "10")

        # 4. Atur batas bawah clock Intel HD 500 (gpu_mhz=0 = dinamis penuh)
        applied_gpu = None
        if gpu_mhz > 0:
            gt = find_intel_gt_dir()
            if gt is not None:
                is_rps = (gt / "rps_min_freq_mhz").exists()
                f_min = gt / ("rps_min_freq_mhz" if is_rps else "gt_min_freq_mhz")
                f_rp0 = gt / ("rps_RP0_freq_mhz" if is_rps else "gt_RP0_freq_mhz")
                f_rpn = gt / ("rps_RPn_freq_mhz" if is_rps else "gt_RPn_freq_mhz")
                f_max = gt / ("rps_max_freq_mhz" if is_rps else "gt_max_freq_mhz")
                rp0 = read_int(f_rp0)
                rpn = read_int(f_rpn)
                cur_max = read_int(f_max) or rp0
                if rp0 is not None and rpn is not None:
                    cap = min(rp0, cur_max or rp0)
                    target = max(rpn, min(gpu_mhz, cap))
                    target = (target // 50) * 50
                    target = max(rpn, min(target, cap))
                    if _fp_write(f_min, str(target)):
                        applied_gpu = target

        # 5. Paksa prioritas tinggi semua thread game & turunkan app latar belakang berat
        games, bgs = _fp_find_pids()
        for pid, comm in games:
            key = str(pid)
            if key not in saved["boosted"]:
                try:
                    old_ni = _os.getpriority(_os.PRIO_PROCESS, pid)
                except OSError:
                    old_ni = 0
                saved["boosted"][key] = [comm, old_ni]
            _fp_set_pid_prio(pid, -10, 2, 0)

        for pid, comm in bgs:
            key = str(pid)
            if key not in saved["demoted"]:
                try:
                    old_ni = _os.getpriority(_os.PRIO_PROCESS, pid)
                except OSError:
                    old_ni = 0
                saved["demoted"][key] = [comm, old_ni]
            _fp_set_pid_prio(pid, 15, 3, 0)

        tmp = state_file.with_suffix(".tmp")
        tmp.write_text(_json.dumps(saved), encoding="utf-8")
        tmp.replace(state_file)
        print(_json.dumps({
            "ok": True,
            "state": "on",
            "gpu_floor_mhz": applied_gpu,
            "boosted_games": [f"{p}:{c}" for p, c in games],
            "demoted_bg": len(bgs),
        }))
        return 0

    # state == "off": kembalikan semua setelan sebelum Mode Game
    if state_file.is_file():
        try:
            saved = _json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}

        for gfile, old_val in (saved.get("governors") or {}).items():
            _fp_write(Path(gfile), old_val)
        for efile, old_val in (saved.get("epps") or {}).items():
            _fp_write(Path(efile), old_val)
        if saved.get("no_turbo") is not None and turbo_path.exists():
            _fp_write(turbo_path, str(saved["no_turbo"]))
        if saved.get("swappiness") is not None:
            _fp_write(swap_path, str(saved["swappiness"]))
        for f_min, old_val in (saved.get("gpu_min") or {}).items():
            _fp_write(Path(f_min), str(old_val))
        if ppc_bin and saved.get("power_profile"):
            _fp_run([ppc_bin, "set", saved["power_profile"]], timeout=4)

        for key, meta in (saved.get("boosted") or {}).items():
            if key.isdigit() and isinstance(meta, list) and len(meta) == 2:
                pid = int(key)
                cur_comm = _fp_read(Path(f"/proc/{pid}/comm"))
                if cur_comm == meta[0]:
                    _fp_set_pid_prio(pid, int(meta[1]), 2, 4)

        for key, meta in (saved.get("demoted") or {}).items():
            if key.isdigit() and isinstance(meta, list) and len(meta) == 2:
                pid = int(key)
                cur_comm = _fp_read(Path(f"/proc/{pid}/comm"))
                if cur_comm == meta[0]:
                    _fp_set_pid_prio(pid, int(meta[1]), 2, 4)

        if sysctl_bin and saved.get("ananicy_was_active"):
            _fp_run([sysctl_bin, "start", "ananicy-cpp"], timeout=5)

        state_file.unlink(missing_ok=True)
        print(_json.dumps({"ok": True, "state": "off"}))
        return 0

    cmd_gpu_boost("off")
    print(_json.dumps({"ok": True, "state": "off", "note": "fallback"}))
    return 0
'''

CLI_BLOCK = r'''    if action == "force-perf" and len(sys.argv) in (3, 4) and sys.argv[2] in ("on", "off"):
        gmhz = int(sys.argv[3]) if len(sys.argv) == 4 and sys.argv[3].isdigit() else 450
        return cmd_force_perf(sys.argv[2], gmhz)

    if action == "boost-pid" and len(sys.argv) == 4 and sys.argv[2].isdigit():
        try:
            nval = int(sys.argv[3])
        except ValueError:
            return 2
        return cmd_boost_pid(int(sys.argv[2]), nval)

'''


def main() -> int:
    txt = HP_PATH.read_text(encoding="utf-8")
    if "def cmd_force_perf(" in txt:
        print("Patch force-perf sudah terpasang di helper.py.")
        return 0

    BAK_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(HP_PATH, BAK_DIR / "helper.py.pre-forceperf")

    main_marker = "def main() -> int:\n"
    gpu_marker = '    if action == "gpu-boost"'
    if main_marker not in txt or gpu_marker not in txt:
        print("Struktur helper.py berbeda dari perkiraan; cek baris def main / gpu-boost.")
        return 1

    txt = txt.replace(main_marker, FORCE_PERF_CODE + "\n\n" + main_marker, 1)
    txt = txt.replace(gpu_marker, CLI_BLOCK + gpu_marker, 1)

    compile(txt, str(HP_PATH), "exec")
    HP_PATH.write_text(txt, encoding="utf-8")
    print("helper.py berhasil dipatch (force-perf + boost-pid) & lolos cek sintaks.")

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
