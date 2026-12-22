# Riwayat Pembaruan (Changelog) — Game Booster Pro

Oleh **Yuda Dev Software** (Pembuat: **Yuda**). Versi terbaru selalu berada di paling atas.

<!-- AUTO_CHANGELOG_BODY -->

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

