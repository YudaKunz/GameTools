from pathlib import Path
import re
import shutil

PKG_DIR = Path("/home/yuda/niri-gamemode-src")
DM_PATH = PKG_DIR / "daemon.py"
PB_PATH = PKG_DIR / "PKGBUILD"
BAK_DIR = PKG_DIR / "_backup_lama"

LINUX_HELPERS = r'''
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
        "game-booster", "steam", "com.valvesoftware.steam", "net.lutris.lutris",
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
            if any(k in name.lower() for k in ("game booster", "polymc", "prismlauncher", "sober")):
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
                "category": "linux",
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
                    "category": "linux",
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
'''

NEW_SECTION_3 = r'''        # 3. Minecraft (PolyMC / PrismLauncher — native, Flatpak, & InstanceDir kustom)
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

'''


def main() -> int:
    txt = DM_PATH.read_text(encoding="utf-8")
    BAK_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(DM_PATH, BAK_DIR / "daemon.py.pre-linuxgames")

    # 1. Pastikan _GB_CAT_ORDER menyertakan kategori "linux"
    if '"linux":' not in txt:
        txt = txt.replace(
            '_GB_CAT_ORDER = {"steam": 0, "minecraft": 1, "roblox": 2, "exe": 3}',
            '_GB_CAT_ORDER = {"steam": 0, "minecraft": 1, "roblox": 2, "linux": 3, "exe": 4}',
            1,
        )

    # 2. Sisipkan helper Linux scanner jika belum ada
    if "_gb_discover_mc_instances" not in txt:
        m_cls = re.search(r"^class\s+\w+", txt, re.MULTILINE)
        if not m_cls:
            print("Gagal menemukan definisi class di daemon.py.")
            return 1
        txt = txt[: m_cls.start()] + LINUX_HELPERS + "\n\n" + txt[m_cls.start() :]

    # 3. Ganti blok bagian 3 (Minecraft) sampai sebelum bagian 4 (Steam)
    m_start = txt.find("        # 3. Minecraft (")
    m_end = txt.find("        # 4. Steam (")
    if m_start == -1 or m_end == -1 or m_end <= m_start:
        print("Batas blok # 3. Minecraft -> # 4. Steam tidak ditemukan di daemon.py.")
        return 1
    txt = txt[:m_start] + NEW_SECTION_3 + txt[m_end:]

    compile(txt, str(DM_PATH), "exec")
    DM_PATH.write_text(txt, encoding="utf-8")
    print("daemon.py berhasil dipatch (PolyMC fleksibel + game Linux) & lolos cek sintaks.")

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
