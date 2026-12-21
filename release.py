#!/usr/bin/env python3
"""Auto Release & Auto Changelog Manager — Game Booster Pro
Copyright (c) 2026 Yuda Dev Software (Pembuat: Yuda)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION_FILE = ROOT / "VERSION"
PKGBUILD_FILE = ROOT / "PKGBUILD"
UI_FILE = ROOT / "ui.py"
WIN_FILE = ROOT / "windows" / "game_booster_win.py"
README_FILE = ROOT / "README.md"
CHANGELOG_FILE = ROOT / "CHANGELOG.md"
CFG_FILE = ROOT / "release_config.json"
DIST_REL = ROOT / "dist_release"

DEFAULT_CFG = {
    "repo_name": "game-booster-pro",
    "visibility": "public",
    "auto_build_pkg": True,
}

SECRET_PATTERNS = (
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"AIza[A-Za-z0-9_-]{30,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)
SKIP_NOISE = {"CHANGELOG.md", "README.md", "VERSION", "release_config.json"}
CHANGELOG_MARKER = "<!-- AUTO_CHANGELOG_BODY -->"
VER_START, VER_END = "<!-- AUTO_VERSION_START -->", "<!-- AUTO_VERSION_END -->"
DL_START, DL_END = "<!-- AUTO_DOWNLOAD_START -->", "<!-- AUTO_DOWNLOAD_END -->"


def run(cmd: list[str], check: bool = False, capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=ROOT,
        text=True,
        capture_output=capture,
        check=check,
    )


def load_cfg() -> dict:
    cfg = dict(DEFAULT_CFG)
    if CFG_FILE.is_file():
        try:
            raw = json.loads(CFG_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update({k: raw[k] for k in cfg if k in raw})
        except (OSError, ValueError):
            pass
    return cfg


def save_cfg(cfg: dict) -> None:
    CFG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def parse_ver(text: str) -> tuple[int, int, int] | None:
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)$", text.strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def detect_current_ver() -> str:
    if VERSION_FILE.is_file():
        v = VERSION_FILE.read_text(encoding="utf-8").strip()
        if parse_ver(v):
            return v.lstrip("v")
    if PKGBUILD_FILE.is_file():
        m = re.search(r"^pkgver=(\d+\.\d+\.\d+)", PKGBUILD_FILE.read_text(encoding="utf-8"), re.M)
        if m:
            return m.group(1)
    return "2.0.0"


def bump_ver(cur: str, mode: str) -> str:
    parsed = parse_ver(cur) or (2, 0, 0)
    maj, mn, pt = parsed
    if mode == "current":
        return f"{maj}.{mn}.{pt}"
    if mode == "patch":
        return f"{maj}.{mn}.{pt + 1}"
    if mode == "minor":
        return f"{maj}.{mn + 1}.0"
    if mode == "major":
        return f"{maj + 1}.0.0"
    explicit = parse_ver(mode)
    if explicit:
        return f"{explicit[0]}.{explicit[1]}.{explicit[2]}"
    raise SystemExit(f"Mode versi tidak dikenal: {mode} (pakai: current | patch | minor | major | X.Y.Z)")


def sync_version_files(new_ver: str, old_ver: str) -> None:
    VERSION_FILE.write_text(f"{new_ver}\n", encoding="utf-8")

    if PKGBUILD_FILE.is_file():
        txt = PKGBUILD_FILE.read_text(encoding="utf-8")
        txt = re.sub(r"^pkgver=.*$", f"pkgver={new_ver}", txt, count=1, flags=re.M)
        if new_ver != old_ver:
            txt = re.sub(r"^pkgrel=\d+$", "pkgrel=1", txt, count=1, flags=re.M)
        PKGBUILD_FILE.write_text(txt, encoding="utf-8")

    if UI_FILE.is_file():
        txt = UI_FILE.read_text(encoding="utf-8")
        updated = re.sub(r'(set_version\(\s*")\d+\.\d+\.\d+("\s*\))', rf"\g<1>{new_ver}\g<2>", txt)
        updated = re.sub(r"(Game Booster Pro v)\d+\.\d+\.\d+", rf"\g<1>{new_ver}", updated)
        if updated != txt:
            compile(updated, str(UI_FILE), "exec")
            UI_FILE.write_text(updated, encoding="utf-8")

    if WIN_FILE.is_file():
        txt = WIN_FILE.read_text(encoding="utf-8")
        updated = re.sub(r'(APP_VERSION\s*=\s*")\d+\.\d+\.\d+(")', rf"\g<1>{new_ver}\g<2>", txt)
        updated = re.sub(r"(Game Booster Pro v)\d+\.\d+\.\d+", rf"\g<1>{new_ver}", updated)
        if updated != txt:
            compile(updated, str(WIN_FILE), "exec")
            WIN_FILE.write_text(updated, encoding="utf-8")


def ensure_git_repo() -> None:
    if not (ROOT / ".git").is_dir():
        run(["git", "init", "-b", "main"], check=True)
    else:
        br = run(["git", "branch", "--show-current"]).stdout.strip()
        if br and br != "main":
            run(["git", "branch", "-M", "main"])


def latest_tag() -> str | None:
    r = run(["git", "tag", "--sort=-v:refname"])
    if r.returncode != 0:
        return None
    for ln in r.stdout.splitlines():
        if re.match(r"^v\d+\.\d+\.\d+$", ln.strip()):
            return ln.strip()
    return None


def scan_secrets_for_public() -> list[str]:
    issues: list[str] = []
    r = run(["git", "ls-files", "--cached", "--others", "--exclude-standard"])
    for rel in r.stdout.splitlines():
        if not rel or rel in ("release.py",):
            continue
        p = ROOT / rel
        low = rel.lower()
        if low.endswith((".env", ".pem", ".key", ".token")) or "id_rsa" in low:
            issues.append(f"Nama file sensitif terdeteksi: {rel}")
            continue
        if p.is_file() and p.stat().st_size < 512_000:
            try:
                content = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for pat in SECRET_PATTERNS:
                if pat.search(content):
                    issues.append(f"Pola token/kunci rahasia terdeteksi di: {rel}")
                    break
    return issues


def collect_change_summary(prev_tag: str | None, note: str, new_ver: str) -> str:
    lines: list[str] = []
    if note:
        lines.append(f"### Ringkasan Pembaruan\n- {note}")
    if prev_tag:
        lines.append(f"\n### Perubahan dari `{prev_tag}` → `v{new_ver}`")
        r_log = run(["git", "log", f"{prev_tag}..HEAD", "--pretty=format:- %s (`%h`)"])
        commits = [
            ln for ln in r_log.stdout.splitlines()
            if ln.strip() and "release: v" not in ln.lower()
        ]
        if commits:
            lines.append("**Daftar Commit:**\n" + "\n".join(commits[:25]))

        added, modified, deleted = [], [], []
        r_diff = run(["git", "diff", "--name-status", prev_tag])
        for ln in r_diff.stdout.splitlines():
            parts = ln.split("\t")
            if len(parts) < 2:
                continue
            status, fp = parts[0][0], parts[-1]
            if fp in SKIP_NOISE:
                continue
            if status == "A":
                added.append(fp)
            elif status == "D":
                deleted.append(fp)
            else:
                modified.append(fp)

        r_new = run(["git", "ls-files", "--others", "--exclude-standard"])
        for fp in r_new.stdout.splitlines():
            if fp and fp not in SKIP_NOISE and fp not in added:
                added.append(fp)

        file_notes = []
        if added:
            file_notes.append("**File Baru:** " + ", ".join(f"`{f}`" for f in sorted(set(added))))
        if modified:
            file_notes.append("**Diperbarui:** " + ", ".join(f"`{f}`" for f in sorted(set(modified))))
        if deleted:
            file_notes.append("**Dihapus:** " + ", ".join(f"`{f}`" for f in sorted(set(deleted))))
        if file_notes:
            lines.append("\n".join(file_notes))
        elif not commits and not note:
            lines.append("- Pembaruan pemeliharaan & sinkronisasi rilis.")
    else:
        lines.append(
            "\n### Rilis Awal Publik (`v" + new_ver + "`)\n"
            "- **CachyOS Linux:** GUI GTK4/Libadwaita, daemon background, helper kernel (`cpufreq` & GPU `i915`), "
            "sensor realtime anti-gimmick, Thermal Guard, prioritas thread game, dan rollback otomatis.\n"
            "- **Windows 10/11:** Aplikasi native Python Win32 + `tkinter` (`powercfg`, `SetPriorityClass`, "
            "`UserGpuPreferences`, sensor realtime).\n"
            "- **Auto-Build Cloud:** GitHub Actions otomatis membuat file `.exe` Windows portabel.\n"
            "- **Hak Cipta & Lisensi:** © 2026 Yuda Dev Software (MIT License)."
        )
    return "\n".join(lines).strip()


def update_changelog(new_ver: str, prev_tag: str | None, today: str, body_md: str) -> str:
    header = (
        "# Riwayat Pembaruan (Changelog) — Game Booster Pro\n\n"
        "Oleh **Yuda Dev Software** (Pembuat: **Yuda**). Versi terbaru selalu berada di paling atas.\n\n"
        f"{CHANGELOG_MARKER}\n\n"
    )
    if CHANGELOG_FILE.is_file():
        cur = CHANGELOG_FILE.read_text(encoding="utf-8")
        if CHANGELOG_MARKER not in cur:
            cur = header + cur.strip() + "\n"
    else:
        cur = header

    compare_note = f"*(dibanding `{prev_tag}`)*" if prev_tag else "*(rilis publik pertama)*"
    entry = f"## v{new_ver} — {today} {compare_note}\n\n{body_md}\n\n---\n\n"

    # Ganti entri bila versi sama dijalankan ulang (idempoten)
    same_pat = re.compile(rf"## v{re.escape(new_ver)} — .*?\n---\n\n", re.S)
    if same_pat.search(cur):
        cur = same_pat.sub(lambda _: entry, cur, count=1)
    else:
        cur = cur.replace(f"{CHANGELOG_MARKER}\n\n", f"{CHANGELOG_MARKER}\n\n{entry}", 1)
    CHANGELOG_FILE.write_text(cur, encoding="utf-8")
    return cur


def extract_version_archive(changelog_txt: str, repo_slug: str) -> str:
    rows = []
    for m in re.finditer(r"^## (v\d+\.\d+\.\d+) — (\d{4}-\d{2}-\d{2})", changelog_txt, re.M):
        tag, date_str = m.group(1), m.group(2)
        rel_url = f"https://github.com/{repo_slug}/releases/tag/{tag}"
        rows.append(f"| `{tag}` | {date_str} | [Unduh {tag}]({rel_url}) |")
    if not rows:
        return "_Belum ada arsip versi._"
    return (
        "| Versi | Tanggal Rilis | Link Unduhan |\n"
        "| :--- | :--- | :--- |\n"
        + "\n".join(rows)
    )


def update_readme(new_ver: str, prev_tag: str | None, today: str, repo_slug: str, body_md: str, changelog_txt: str) -> None:
    if not README_FILE.is_file():
        README_FILE.write_text("# Game Booster Pro\n", encoding="utf-8")
    txt = README_FILE.read_text(encoding="utf-8")

    # 1. Perbarui badge versi
    txt = re.sub(r"(badge/version-)\d+\.\d+\.\d+(-)", rf"\g<1>{new_ver}\g<2>", txt)

    top_banner = (
        f"{VER_START}\n"
        f"> **Versi Terbaru:** `v{new_ver}` ({today}) • "
        f"[⬇️ Scroll ke Bawah untuk Unduh & Install](#unduh--install) • "
        f"[📜 Semua Perubahan](CHANGELOG.md)\n"
        f"{VER_END}"
    )
    if VER_START in txt and VER_END in txt:
        txt = re.sub(rf"{re.escape(VER_START)}.*?{re.escape(VER_END)}", lambda _: top_banner, txt, flags=re.S)
    else:
        lines = txt.splitlines(keepends=True)
        insert_at = 1 if lines else 0
        txt = "".join(lines[:insert_at]) + "\n" + top_banner + "\n\n" + "".join(lines[insert_at:])

    # 2. Susun blok Unduh & Log Terbaru di paling bawah
    base_rel = f"https://github.com/{repo_slug}/releases"
    latest_url = f"{base_rel}/tag/v{new_ver}"
    win_zip = f"GameBooster-Pro-Windows-v{new_ver}.zip"
    win_exe = f"GameBooster-YudaDev-v{new_ver}.exe"
    prev_lbl = f"`{prev_tag}` → `v{new_ver}`" if prev_tag else f"`v{new_ver}` (Rilis Awal)"
    archive_tbl = extract_version_archive(changelog_txt, repo_slug)

    dl_block = f"""{DL_START}
---

## Unduh & Install

> Cukup klik tombol versi terbaru di bawah ini sesuai sistem operasimu. Seluruh file rilis resmi diunggah oleh **Yuda Dev Software** di [GitHub Releases]({base_rel}).

### 1. Unduhan Cepat Versi Terbaru (`v{new_ver}`)

| Platform | File Unduhan | Cara Pakai Singkat |
| :--- | :--- | :--- |
| **CachyOS / Arch Linux** | Paket `.pkg.tar.zst` di [Halaman Release v{new_ver}]({latest_url}) | Jalankan `sudo pacman -U ./game-booster-*.pkg.tar.zst` lalu aktifkan `systemctl --user enable --now game-booster.service` |
| **Windows 10/11 (EXE Instan)** | `{win_exe}` di [Halaman Release v{new_ver}]({latest_url}) *(auto-build GitHub Actions)* | Unduh lalu jalankan (disarankan *Run as administrator*) |
| **Windows 10/11 (Portable Python)** | [`{win_zip}`]({latest_url}) | Ekstrak lalu jalankan `python game_booster_win.py` |

*(Jika file `.exe` Windows belum muncul tepat setelah rilis baru, tunggu ±1 menit karena GitHub Actions sedang meng-compile otomatis di cloud.)*

### 2. Log Pembaruan Terbaru ({prev_lbl})

{body_md}

### 3. Arsip Semua Versi Berurutan

{archive_tbl}

{DL_END}"""

    if DL_START in txt and DL_END in txt:
        txt = re.sub(rf"{re.escape(DL_START)}.*?{re.escape(DL_END)}", lambda _: dl_block, txt, flags=re.S)
    else:
        txt = txt.rstrip() + "\n\n" + dl_block + "\n"

    README_FILE.write_text(txt, encoding="utf-8")


def build_assets(new_ver: str, build_pkg: bool) -> list[Path]:
    DIST_REL.mkdir(parents=True, exist_ok=True)
    for old in DIST_REL.glob("*"):
        if old.is_file():
            old.unlink()

    assets: list[Path] = []

    # 1. Bundel ZIP Windows portabel
    zip_path = DIST_REL / f"GameBooster-Pro-Windows-v{new_ver}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in ("windows/game_booster_win.py", "windows/build_windows.bat", "LICENSE", "README.md", "CHANGELOG.md"):
            fp = ROOT / rel
            if fp.is_file():
                zf.write(fp, arcname=rel)
    assets.append(zip_path)

    # 2. Paket Arch/CachyOS (.pkg.tar.zst)
    if build_pkg and PKGBUILD_FILE.is_file() and shutil.which("makepkg"):
        print("Membangun paket CachyOS Linux (.pkg.tar.zst)...")
        r = run(["makepkg", "-fc", "--noconfirm"], capture=False)
        if r.returncode == 0:
            pkgs = [
                p for p in sorted(ROOT.glob(f"*-{new_ver}-*.pkg.tar.zst"), key=lambda x: x.stat().st_mtime, reverse=True)
                if "-debug-" not in p.name
            ]
            if not pkgs:
                pkgs = [
                    p for p in sorted(ROOT.glob("*.pkg.tar.zst"), key=lambda x: x.stat().st_mtime, reverse=True)
                    if "-debug-" not in p.name
                ]
            if pkgs:
                dst = DIST_REL / pkgs[0].name
                shutil.copy2(pkgs[0], dst)
                assets.append(dst)
        else:
            print("PERINGATAN: makepkg gagal; lanjut unggah bundel Windows & buat Release.")
    return assets


def get_gh_user() -> str:
    r = run(["gh", "api", "user", "--jq", ".login"])
    if r.returncode != 0 or not r.stdout.strip():
        raise SystemExit("Belum login GitHub CLI. Jalankan dulu: gh auth login")
    return r.stdout.strip()


def ensure_github_repo(repo_name: str, visibility: str) -> str:
    r_view = run(["gh", "repo", "view", "--json", "nameWithOwner,isPrivate,url"])
    if r_view.returncode == 0 and r_view.stdout.strip():
        info = json.loads(r_view.stdout)
        slug = info["nameWithOwner"]
        is_priv = bool(info["isPrivate"])
        want_priv = (visibility == "private")
        if is_priv != want_priv:
            print(f"Mengubah visibilitas repo {slug} menjadi {visibility.upper()}...")
            rc = run([
                "gh", "repo", "edit", slug,
                "--visibility", visibility,
                "--accept-visibility-change-consequences",
            ])
            if rc.returncode != 0:
                print("PERINGATAN: Gagal mengubah visibilitas otomatis:", rc.stderr.strip())
        return slug

    owner = get_gh_user()
    slug = f"{owner}/{repo_name}"
    vis_flag = "--public" if visibility == "public" else "--private"
    r_remote = run(["git", "remote", "get-url", "origin"])
    if r_remote.returncode != 0:
        print(f"Membuat repository baru di GitHub: {slug} ({visibility.upper()})...")
        r_cr = run(["gh", "repo", "create", repo_name, vis_flag, "--source=.", "--remote=origin"])
        if r_cr.returncode != 0:
            raise SystemExit(f"Gagal membuat repo GitHub:\n{r_cr.stderr}")
    return slug


def main() -> int:
    parser = argparse.ArgumentParser(description="Auto-release Game Booster Pro ke GitHub")
    parser.add_argument("bump", nargs="?", default="patch", help="current | patch | minor | major | X.Y.Z")
    parser.add_argument("note", nargs="?", default="", help="Catatan singkat perubahan versi ini")
    parser.add_argument("--repo", default="", help="Nama repo GitHub (default: game-booster-pro)")
    parser.add_argument("--public", action="store_true", help="Paksa repo otomatis menjadi PUBLIC")
    parser.add_argument("--private", action="store_true", help="Paksa repo menjadi PRIVATE")
    parser.add_argument("--skip-pkg", action="store_true", help="Lewati build paket .pkg.tar.zst Linux")
    parser.add_argument("--dry-run", action="store_true", help="Cek perubahan tanpa push ke GitHub")
    args = parser.parse_args()

    if not shutil.which("git") or not shutil.which("gh"):
        raise SystemExit("Pastikan git & github-cli (gh) sudah terpasang: sudo pacman -S --needed git github-cli")

    cfg = load_cfg()
    if args.repo:
        cfg["repo_name"] = args.repo.strip()
    if args.public:
        cfg["visibility"] = "public"
    elif args.private:
        cfg["visibility"] = "private"
    save_cfg(cfg)

    ensure_git_repo()
    gh_user = get_gh_user()
    repo_name = cfg["repo_name"]
    visibility = cfg["visibility"]
    repo_slug = f"{gh_user}/{repo_name}"

    if visibility == "public":
        leaks = scan_secrets_for_public()
        if leaks:
            raise SystemExit("DIBATALKAN demi keamanan repo publik:\n- " + "\n- ".join(leaks))

    old_ver = detect_current_ver()
    new_ver = bump_ver(old_ver, args.bump)
    tag = f"v{new_ver}"
    prev_tag = latest_tag()
    if prev_tag == tag:
        prev_tag = None
    today = dt.date.today().isoformat()

    print(f"Target rilis: {repo_slug} ({visibility.upper()}) | {prev_tag or 'awal'} -> {tag}")
    body_md = collect_change_summary(prev_tag, args.note.strip(), new_ver)

    if args.dry_run:
        print("\n--- PRATINJAU LOG PERUBAHAN ---\n" + body_md)
        return 0

    sync_version_files(new_ver, old_ver)
    cl_txt = update_changelog(new_ver, prev_tag, today, body_md)
    update_readme(new_ver, prev_tag, today, repo_slug, body_md, cl_txt)

    run(["git", "add", "-A"], check=True)
    st = run(["git", "status", "--porcelain"]).stdout.strip()
    if st:
        msg = f"release: {tag}" + (f" - {args.note.strip()}" if args.note.strip() else "")
        run(["git", "commit", "-m", msg], check=True)

    repo_slug = ensure_github_repo(repo_name, visibility)
    print("Mengirim kode ke GitHub...")
    run(["git", "push", "-u", "origin", "main"], check=True, capture=False)

    # Buat atau perbarui tag berurutan lalu push (memicu auto-build EXE Windows)
    run(["git", "tag", "-fa", tag, "-m", f"Game Booster Pro {tag}"], check=True)
    run(["git", "push", "origin", tag, "--force"], check=True, capture=False)

    assets = build_assets(new_ver, build_pkg=(cfg["auto_build_pkg"] and not args.skip_pkg))
    notes_file = DIST_REL / f"release_notes_{tag}.md"
    notes_content = (
        f"## Game Booster Pro {tag} — Yuda Dev Software\n\n"
        f"{body_md}\n\n"
        f"---\n"
        f"**Panduan Unduh Cepat:**\n"
        f"- **CachyOS Linux:** Unduh file `.pkg.tar.zst` di bawah → `sudo pacman -U ./game-booster-*.pkg.tar.zst`\n"
        f"- **Windows 10/11:** Unduh `GameBooster-YudaDev-{tag}.exe` *(otomatis dibuat GitHub Actions dalam ±1 menit)* atau `GameBooster-Pro-Windows-{tag}.zip`.\n"
    )
    notes_file.write_text(notes_content, encoding="utf-8")

    if run(["gh", "release", "view", tag]).returncode == 0:
        run(["gh", "release", "edit", tag, "--title", f"Game Booster Pro {tag}", "--notes-file", str(notes_file)], check=True)
        if assets:
            run(["gh", "release", "upload", tag, *[str(a) for a in assets], "--clobber"], check=True, capture=False)
    else:
        cmd = ["gh", "release", "create", tag, *[str(a) for a in assets], "--title", f"Game Booster Pro {tag}", "--notes-file", str(notes_file)]
        run(cmd, check=True, capture=False)

    print("\n=== RILIS OTOMATIS SELESAI ===")
    print(f"Repo Publik   : https://github.com/{repo_slug}")
    print(f"Halaman Unduh : https://github.com/{repo_slug}#unduh--install")
    print(f"Release {tag}  : https://github.com/{repo_slug}/releases/tag/{tag}")
    print(f"Catatan       : File .exe Windows sedang di-build otomatis di tab Actions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
