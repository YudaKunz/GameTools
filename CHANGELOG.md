# Riwayat Pembaruan (Changelog) — GameTools

Oleh **Yuda Dev Software** (Pembuat: **Yuda**). Versi terbaru selalu berada di paling atas.

<!-- AUTO_CHANGELOG_BODY -->

## v1.4.0 — 2026-12-24 *(dibanding `v1.3.0`)*

### Ringkasan Pembaruan
- Bilingual EN/ID with OS auto-detect, language switcher, AC/battery & gamemoded live indicators, Pango markup fix, anti-spam sudo & powerprofilesctl guard

### Perubahan dari `v1.3.0` → `v1.4.0`
**File Baru:** `gt_i18n.py`
**Diperbarui:** `PKGBUILD`, `daemon.py`, `game-booster-ctl`, `game-booster.desktop`, `game-booster.install`, `helper.py`, `install.sh`, `ui.py`, `windows/build_windows.bat`, `windows/game_booster_win.py`

---

## v1.3.0 — 2026-12-22 *(dibanding `v1.2.0`)*

### Ringkasan Pembaruan
- Rebrand Game Booster Pro menjadi GameTools & pindah repo ke YudaKunz/GameTools

### Perubahan dari `v1.2.0` → `v1.3.0`
**Daftar Commit:**
- chore: hapus skrip patch sementara & abaikan patch_*.py (`aa708c2`)
**Diperbarui:** `.github/workflows/build-windows-exe.yml`, `.gitignore`, `PKGBUILD`, `daemon.py`, `game-booster-ctl`, `game-booster.desktop`, `game-booster.install`, `game-booster.service`, `helper.py`, `install.sh`, `release.py`, `ui.py`, `windows/build_windows.bat`, `windows/game_booster_win.py`
**Dihapus:** `patch_auto_hw_specs.py`

---

## v1.2.0 — 2026-12-22 *(dibanding `v1.1.0`)*

### Ringkasan Pembaruan
- Auto-deteksi spesifikasi CPU/GPU multi-vendor (Linux & Windows) + perbaikan fallback & PROCFREQMAX

### Perubahan dari `v1.1.0` → `v1.2.0`
**File Baru:** `game-booster.install`, `patch_auto_hw_specs.py`
**Diperbarui:** `PKGBUILD`, `daemon.py`, `helper.py`, `ui.py`, `windows/game_booster_win.py`

---

## v1.1.0 — 2026-12-22 *(dibanding `v1.0.0`)*

### Ringkasan Pembaruan
- Tambah mode Max Sustained Boost (dynamic RP0/hw_max, EPB=0, RAPL spec guard), profil anti-drop TDP & fix kunci CPU idle

### Perubahan dari `v1.0.0` → `v1.1.0`
**File Baru:** `patch_overclock_mode.py`
**Diperbarui:** `PKGBUILD`, `daemon.py`, `helper.py`, `ui.py`

---

## v1.0.0 — 2026-12-22 *(rilis publik pertama)*

### Ringkasan Pembaruan
- Rilis publik awal Game Booster Pro (CachyOS Linux & Windows 10)

### Rilis Awal Publik (`v1.0.0`)
- **CachyOS Linux:** GUI GTK4/Libadwaita, daemon background, helper kernel (`cpufreq` & GPU `i915`), sensor realtime anti-gimmick, Thermal Guard, prioritas thread game, dan rollback otomatis.
- **Windows 10/11:** Aplikasi native Python Win32 + `tkinter` (`powercfg`, `SetPriorityClass`, `UserGpuPreferences`, sensor realtime).
- **Auto-Build Cloud:** GitHub Actions otomatis membuat file `.exe` Windows portabel.
- **Hak Cipta & Lisensi:** © 2026 Yuda Dev Software (MIT License).

---

