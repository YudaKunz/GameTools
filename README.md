# GameTools

<!-- AUTO_VERSION_START -->
> **Versi Terbaru:** `v1.3.0` (2026-12-22) • [⬇️ Scroll ke Bawah untuk Unduh & Install](#unduh--install) • [📜 Semua Perubahan](CHANGELOG.md)
<!-- AUTO_VERSION_END -->


![Version](https://img.shields.io/badge/version-1.3.0-2a64d9)
![Platform](https://img.shields.io/badge/platform-CachyOS%20Linux%20%7C%20Windows%2010%2F11-1a2130)
![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)
![License](https://img.shields.io/badge/license-MIT-2ea043)
![Developer](https://img.shields.io/badge/developer-Yuda%20Dev%20Software-7da6f7)

Utilitas optimasi **CPU, GPU, RAM, dan prioritas proses game** lintas sistem operasi (**CachyOS Linux** & **Windows 10/11**) yang ringan (tanpa Electron), transparan, dan dilengkapi **sensor hardware realtime anti-gimmick** serta **rollback otomatis** saat sesi bermain selesai.

Dikembangkan oleh **Yuda Dev Software** (Pembuat: **Yuda**) dan dirancang agar tetap responsif di perangkat berdaya rendah seperti **Intel Celeron N3350** dengan **Intel HD Graphics 500**.

---

## Daftar Isi

- [Prinsip Anti-Gimmick](#prinsip-anti-gimmick)
- [Daftar Fitur Realtime](#daftar-fitur-realtime)
- [Perbandingan Sensor & Kontrol Lintas OS](#perbandingan-sensor--kontrol-lintas-os)
- [Hasil Audit Akurasi Sensor](#hasil-audit-akurasi-sensor)
- [Struktur Repositori](#struktur-repositori)
- [Panduan Instalasi & Build — CachyOS Linux](#panduan-instalasi--build--cachyos-linux)
- [Panduan Instalasi & Build — Windows 10/11](#panduan-instalasi--build--windows-1011)
- [Panduan Penggunaan & Preset CPU/GPU](#panduan-penggunaan--preset-cpugpu)
- [Troubleshooting & Catatan Teknis](#troubleshooting--catatan-teknis)
- [Lisensi & Kredit](#lisensi--kredit)

---

## Prinsip Anti-Gimmick

1. **Sensor asli dari kernel/OS:** Persentase CPU, penggunaan RAM real, suhu CPU, frekuensi clock, dan beban GPU dibaca langsung dari antarmuka kernel Linux (`/proc`, `/sys`, `i915 RC6`) atau Win32 API (`GetSystemTimes`, `GlobalMemoryStatusEx`, `CallNtPowerInformation`, `typeperf`).
2. **Tanpa inflasi cache RAM:** Linux menghitung `MemTotal - MemAvailable`, bukan `MemTotal - MemFree`. Windows menghitung `ullTotalPhys - ullAvailPhys`.
3. **Tanpa persentase GPU palsu:** Di Linux persen GPU diambil dari `rc6_residency_ms`, bukan rasio clock. Di Windows diambil dari counter 3D engine — bila driver tidak menyediakannya, UI menampilkan `N/A`.
4. **Rollback otomatis penuh:** Setiap perubahan konfigurasi disimpan ke state file (`/run/game-booster-force.json` di Linux; `%APPDATA%\YudaDevGameBooster\active_state.json` di Windows) dan dikembalikan otomatis saat boost dimatikan, game ditutup, atau aplikasi dihentikan.

---

## Daftar Fitur Realtime

### Edisi CachyOS Linux (GTK4 / Libadwaita + Daemon + Root Helper)
- **Monitoring Realtime:** CPU `%`, clock CPU (`min/cur/max MHz`), suhu CPU (`coretemp`/`x86_pkg_temp`), RAM real (`GiB`), dan GPU `%` berbasis **i915 RC6** + frekuensi `gt/rps`.
- **Kontrol Manual CPU MHz (Preset + Angka Kustom):** Atur `scaling_min_freq` & `scaling_max_freq` (plus sinkronisasi `intel_pstate` bila aktif) dari preset **Sangat Rendah/Dingin** hingga **Maksimal Penuh**, atau input angka kustom `Min/Max MHz` dengan rollback otomatis.
- **Kontrol Kunci Clock GPU (`i915`):** Pilihan floor frekuensi `Dinamis (100–650 MHz)`, `400 MHz`, `450 MHz`, `500 MHz`, dan `650 MHz (RP0)`.
- **Paksa Render Hardware GPU:** Toggle override Flatpak (`MESA_LOADER_DRIVER_OVERRIDE=crocus`, `LIBGL_ALWAYS_SOFTWARE=0`) untuk `PolyMC`, `PrismLauncher`, dan `Sober`.
- **Mode OpenGL Wine/Proton:** Toggle `PROTON_USE_WINED3D=1` di environment `systemd --user` untuk kompatibilitas game Windows/Steam di Intel HD 500.
- **Force Performance Profile:** Kunci governor `performance`, EPP (jika tersedia), aktifkan Turbo (`no_turbo=0`), dan set `vm.swappiness=10` selama Mode Game.
- **Prioritas Penuh Thread Game:** Menaikkan seluruh thread proses game (`java`, `javaw`, `sober`, `wine*`, `gamescope`) ke `nice -10` dan `ionice best-effort prio 0`.
- **Jeda `ananicy-cpp` Otomatis:** Mencegah `ananicy-cpp` menimpa ulang prioritas game saat Mode Game aktif, lalu menyalakannya kembali saat selesai.
- **Redam Aplikasi Latar Belakang:** Menurunkan browser/editor (`firefox`, `WebExtensions`, `Isolated Web Co`, `chromium`, `chrome`, `vscodium`, `codium`, `code`) ke `nice +15` dan `ionice idle` tanpa menyentuh compositor/audio.
- **Thermal Guard Otomatis (`82°C`):** Menurunkan sementara floor GPU ke `450 MHz` saat suhu mencapai batas (`≥ 82°C`) atau ke dinamis (`≥ 86°C`), lalu memulihkannya ketika suhu turun ke `≤ 73°C`.
- **Jeda Service Berat (Opsional):** Jeda sementara `localsearch-3.service` serta opsi service pengguna (`wa-bot.service`, `bot-tunnel.service`, `cachy-remote.service`, `cachy-tunnel.service`) dengan auto-start kembali.
- **Mode Latar Belakang Hemat RAM:** Opsi menutup jendela GUI (`X`) sambil mempertahankan daemon `game-booster.service` tetap aktif, prioritas GUI rendah (`nice +5`), notifikasi `notify-send`, auto-start daemon, serta pembersih daemon lama `niri-gamemode`.
- **Dialog Tentang & Lisensi:** Akses langsung ke informasi **Yuda Dev Software** dan teks lengkap **MIT License** di tab Pengaturan.

### Edisi Windows 10/11 (Native Python + Win32 API + `tkinter`)
- **Monitoring Realtime:** CPU `%` (`GetSystemTimes`), CPU `cur/limit/max MHz` (`CallNtPowerInformation`), RAM real (`GlobalMemoryStatusEx`), dan beban GPU 3D (`typeperf` dengan fallback CIM).
- **Deteksi Auto-Boost Game (`.exe`):** Mengenali `javaw.exe`, `java.exe`, `RobloxPlayerBeta.exe`, `Minecraft.Windows.exe`, `dnplayer.exe`, `ld9boxheadless.exe`, dan `buckshot roulette.exe` (serta toggle Boost manual).
- **Kontrol Power Plan & Batas CPU MHz:** Beralih ke skema `High Performance` dan mengatur `PROCTHROTTLEMIN`, `PROCTHROTTLEMAX`, serta `PROCFREQMAX` via `powercfg` (preset + angka kustom, rollback AC/DC otomatis).
- **Prioritas Game & Peredaman Latar:** `SetPriorityClass` ke `HIGH_PRIORITY_CLASS` untuk game dan `BELOW_NORMAL_PRIORITY_CLASS` untuk browser/editor saat boost aktif.
- **Optimasi Windows Game Mode & GPU Registry:** Mengaktifkan `AutoGameModeEnabled=1` dan mengatur `UserGpuPreferences` (`GpuPreference=2;`) per file `.exe` game.
- **Jeda Service Sistem (Opsional, butuh Admin):** Opsi jeda sementara `WSearch` dan `SysMain` selama Boost aktif.
- **Auto-Recovery State:** Otomatis melakukan rollback jika ditemukan sisa `active_state.json` dari sesi sebelumnya yang tertutup tidak normal.

---

## Perbandingan Sensor & Kontrol Lintas OS

| Komponen | CachyOS Linux | Windows 10/11 |
| :--- | :--- | :--- |
| **Antarmuka GUI** | GTK4 / Libadwaita (`ui.py`) | Native `tkinter` (`game_booster_win.py`) |
| **Sensor CPU %** | `/proc/stat` | `GetSystemTimes` |
| **Sensor CPU MHz** | `cpufreq/scaling_cur_freq` / `/proc/cpuinfo` | `CallNtPowerInformation` |
| **Sensor RAM Real** | `/proc/meminfo` (`MemTotal - MemAvailable`) | `GlobalMemoryStatusEx` (`Total - Avail`) |
| **Sensor GPU %** | `i915` `rc6_residency_ms` | `typeperf` 3D Engine (fallback CIM / `N/A`) |
| **Kontrol CPU MHz** | `scaling_min_freq` / `scaling_max_freq` + `intel_pstate` | `powercfg` (`PROCTHROTTLEMIN/MAX`, `PROCFREQMAX`) |
| **Kontrol GPU** | Floor `gt_min_freq_mhz` (`100–650 MHz`) + override `crocus` | Registry `UserGpuPreferences` (`GpuPreference=2;`) |
| **Prioritas Proses** | `setpriority` (`-10` / `+15`) + `ionice` | `SetPriorityClass` (`High` / `BelowNormal`) |
| **File Rollback** | `/run/game-booster-force.json` | `%APPDATA%\YudaDevGameBooster\active_state.json` |

---

## Hasil Audit Akurasi Sensor

Pengujian audit silang dilakukan langsung terhadap sensor mentah kernel pada **Intel Celeron N3350 / Intel HD Graphics 500** (`9.54 GB` RAM terbaca) di CachyOS Linux:

| Skenario | CPU % (GB vs Kernel) | RAM Real (GB vs Kernel) | GPU % (GB vs `i915 RC6`) | Status Prioritas Saat Aktif |
| :--- | :--- | :--- | :--- | :--- |
| **Idle (Boost aktif)** | `30.9%` vs `33.8%` | `3.77` vs `3.77 GB` *(raw: `7.45 GB`)* | `1.8%` vs `2.0%` | `firefox` `NI=15` (`idle`), `ananicy-cpp` jeda |
| **Minecraft 1.21.1** | `61.9%` vs `62.4%` | `7.11` vs `7.11 GB` *(raw: `9.13 GB`)* | `100.0%` vs `100.0%` | `java` `NI=-10` (`prio 0`), `GPU 650/650/650 MHz`, `swappiness=10` |

> **Catatan:** Pada kondisi GPU dikunci di `650 MHz` dengan beban `100%`, CPU `Celeron N3350` (~6 W TDP) dapat memangkas clock dari `~2330 MHz` ke `~1393–1492 MHz` karena berbagi jatah daya paket. Gunakan preset CPU/GPU seimbang (lihat bagian [Panduan Penggunaan & Preset CPU/GPU](#panduan-penggunaan--preset-cpugpu)) untuk FPS paling stabil.

---

## Struktur Repositori

```text
niri-gamemode-src/
├── helper.py                  # Root helper (cpufreq, GPU floor, nice/ionice, swappiness, rollback)
├── daemon.py                  # Daemon background (systemd --user), UNIX socket, Thermal Guard
├── ui.py                      # GUI GTK4/Libadwaita, pengaturan Pro & dialog Tentang/Lisensi
├── PKGBUILD                   # Skrip build & instalasi paket Arch/CachyOS
├── patch_cpu_freq.py          # Patch kontrol batas manual CPU MHz (preset + kustom)
├── patch_about_license.py     # Patch dialog Tentang Yuda Dev Software & Lisensi MIT
├── windows/
│   ├── game_booster_win.py    # Aplikasi native Windows 10/11 (Win32 ctypes + tkinter)
│   └── build_windows.bat      # Skrip build EXE standalone dengan PyInstaller
├── _backup_lama/              # Cadangan otomatis sebelum patch diterapkan
├── LICENSE                    # Lisensi MIT resmi Yuda Dev Software
└── README.md                  # Dokumentasi ini
```

File sistem setelah instalasi Linux:
- `/usr/lib/game-booster/` (`helper.py`, `daemon.py`, `ui.py`)
- `/usr/bin/game-booster` (GUI) & `/usr/bin/game-booster-ctl` (CLI)
- `~/.config/game-booster/config.json` & `~/.config/game-booster/pro_config.json`
- `/run/user/$UID/game-booster.sock` (UNIX socket IPC)
- `/run/game-booster-force.json` (state rollback saat boost aktif)

---

## Panduan Instalasi & Build — CachyOS Linux

### Dependensi
Pastikan komponen berikut tersedia di sistem (sesuai `PKGBUILD`):
- **Wajib:** `python`, `gtk4`, `libadwaita`, `python-gobject`, `systemd`, `sudo`, `util-linux` (`ionice`)
- **Opsional:** `flatpak` (untuk override `crocus`), `libnotify` (`notify-send`), `power-profiles-daemon`

### 1. Konfigurasi Izin `sudoers`
Fitur Pro membutuhkan akses `sudo -n` tanpa password khusus ke `/usr/lib/game-booster/helper.py` agar perintah `force-perf`, `cpu-freq-cap`, `gpu-temp-cap`, dan `boost-pid` tidak ditolak diam-diam. Pastikan aturan di `/etc/sudoers.d/` tidak membatasi argumen `helper.py` hanya ke subcommand lama.

### 2. Terapkan Patch (Opsional bila dari Source Lama)
Jika masih memakai source sebelum fitur CPU MHz dan Tentang/Lisensi, jalankan secara berurutan:

```bash
cd /home/yuda/niri-gamemode-src
python3 patch_cpu_freq.py
python3 patch_about_license.py
```

### 3. Build & Pasang Paket

```bash
cd /home/yuda/niri-gamemode-src
makepkg -fsic
```

### 4. Aktifkan & Jalankan Daemon

```bash
systemctl --user enable --now game-booster.service
systemctl --user restart game-booster.service
systemctl --user is-active game-booster.service
journalctl --user -u game-booster.service -n 10 --no-pager
```

### 5. Verifikasi CLI & GUI

```bash
game-booster-ctl status
game-booster
```

---

## Panduan Instalasi & Build — Windows 10/11

### Kebutuhan
- Windows 10 atau Windows 11 (64-bit)
- **Python 3.10+** (dengan dukungan bawaan `tkinter` — tanpa library pip eksternal untuk menjalankan source)

### Opsi A — Jalankan Langsung dari Source
1. Salin folder `windows/` beserta file `LICENSE` ke Windows (misalnya `D:\GameTools\`).
2. Buka PowerShell atau Command Prompt (disarankan **Run as administrator** agar opsi jeda `WSearch`/`SysMain` dan perubahan `powercfg` berjalan penuh).
3. Jalankan:

```cmd
cd /d D:\GameTools
python game_booster_win.py
```

### Opsi B — Build Menjadi `.exe` Portabel
Klik ganda **`windows\build_windows.bat`** atau jalankan lewat Command Prompt:

```cmd
cd /d D:\GameTools
python -m pip install --upgrade pyinstaller
python -m PyInstaller --onefile --noconsole --clean --name "GameTools-YudaDev" game_booster_win.py
```

Hasil build tunggal tersedia di: `dist\GameTools-YudaDev.exe`.

> **Verifikasi cepat di Windows 10:** Buka **Task Manager** berdampingan dengan tab **Dashboard Realtime**. Pastikan angka CPU `%`, RAM `GB`, dan GPU 3D `%` selaras. Saat boost diaktifkan, cek tab **Details**: prioritas `javaw.exe` berubah menjadi **High** dan `firefox.exe` menjadi **Below normal**.

---

## Panduan Penggunaan & Preset CPU/GPU

### Preset CPU MHz (Linux & Windows)

| Preset | Rentang Target | Rekomendasi Penggunaan |
| :--- | :--- | :--- |
| **Dinamis / Default Hardware** | Bawaan OS | Penggunaan harian, browsing, idle |
| **Sangat Rendah / Dingin** | `800–1100 MHz` | Hemat daya maksimal, game 2D sangat ringan |
| **Rendah Hemat Daya** | `800–1400 MHz` | Menahan panas & menyisakan daya agar GPU `i915` kuat di `650 MHz` |
| **Seimbang • GPU Lega** | `1100–1800 MHz` | Titik tengah beban CPU + GPU pada Celeron N3350 (~6 W TDP) |
| **Tinggi Gaming** | `1400–2100 MHz` | Game intensif CPU dengan GPU diatur `Dinamis` / `450 MHz` |
| **Performa** | `1800–2300 MHz` | Beban CPU berat dengan pendinginan cukup |
| **Maksimal Penuh** | Kunci Max Hardware | Memaksimalkan frekuensi CPU (pantau suhu Thermal Guard) |
| **Kustom** | Input bebas `Min–Max` | Penyetelan halus sesuai game & suhu laptop |

### Pengujian Langsung Helper Kernel (CachyOS Linux)

```bash
# Cek batas CPU saat ini
sudo -n /usr/lib/game-booster/helper.py cpu-freq-cap 800 1100
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_min_freq /sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq

# Kembalikan ke batas dinamis default hardware
sudo -n /usr/lib/game-booster/helper.py cpu-freq-cap 0 0

# Cek batas floor GPU i915 sementara (450 MHz)
sudo -n /usr/lib/game-booster/helper.py gpu-temp-cap 450
```

### Menghindari Konflik `config.json` Lama (Linux)
Pastikan dua opsi lama berikut bernilai `false` di `~/.config/game-booster/config.json` agar tidak berebut `vm.swappiness` dengan engine `force-perf`:

```json
{
  "drop_caches_on_game": false,
  "zram_tune_enabled": false
}
```

---

## Troubleshooting & Catatan Teknis

- **Baris status menampilkan `PERLU IZIN SUDOERS`:** Periksa `/etc/sudoers.d/` agar `helper.py` dapat dipanggil dengan `sudo -n` untuk seluruh argumen Pro (`force-perf`, `cpu-freq-cap`, `gpu-temp-cap`, `boost-pid`).
- **Daemon lama bentrok:** Jika tab Pengaturan mendeteksi proses lama `.local/share/niri-gamemode/daemon.py`, klik tombol **Hentikan** pada baris *Bersihkan Konflik niri-gamemode Lama*.
- **Clock GPU di Windows tidak bisa dikunci MHz:** Keterbatasan driver Intel HD Graphics 500 pada Windows yang tidak mengekspos node floor frekuensi seperti `i915` di Linux. Versi Windows memaksimalkan `UserGpuPreferences` (`GpuPreference=2;`) per `.exe` dan kendali daya CPU via `powercfg`.
- **Output `game-booster-ctl status` GPU `(150/650MHz)`:** Nilai pertama pada perintah CLI lama dapat menampilkan node frekuensi aktual/RP1 yang berbeda dari `gt_min_freq_mhz`; verifikasi kunci floor kernel sesungguhnya lewat `cat /sys/class/drm/card*/gt_min_freq_mhz` atau subtitle live di baris **Pro Engine & Fokus CPU/GPU**.
- **Rollback saat game masih terbuka:** Memanggil `pro_revert_now` ketika proses game masih aktif akan membersihkan state `force-perf`, tetapi daemon utama dapat langsung mengaktifkan kembali `Mode: GAME` pada siklus polling berikutnya selama proses game masih terdeteksi.
- **Catatan RAM Minecraft (Java):** Di perangkat ~8–10 GB RAM, disarankan menutup browser berat saat bermain dan mengatur batas heap Java (*Maximum memory allocation*) ke `2048–2560 MB` agar *Garbage Collection* tetap ringan.

---

## Lisensi & Kredit

- **Nama Perangkat Lunak:** GameTools (`v2.0.0`)
- **Pengembang:** Yuda Dev Software
- **Pembuat:** Yuda
- **Hak Cipta:** © 2026 Yuda Dev Software
- **Lisensi:** **MIT License** — lihat file [`LICENSE`](LICENSE) untuk teks lengkap.

```text
MIT License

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
SOFTWARE.
```

<!-- AUTO_DOWNLOAD_START -->
---

## Unduh & Install

> Cukup klik tombol versi terbaru di bawah ini sesuai sistem operasimu. Seluruh file rilis resmi diunggah oleh **Yuda Dev Software** di [GitHub Releases](https://github.com/YudaKunz/GameTools/releases).

### 1. Unduhan Cepat Versi Terbaru (`v1.3.0`)

| Platform | File Unduhan | Cara Pakai Singkat |
| :--- | :--- | :--- |
| **CachyOS / Arch Linux** | Paket `.pkg.tar.zst` di [Halaman Release v1.3.0](https://github.com/YudaKunz/GameTools/releases/tag/v1.3.0) | Jalankan `sudo pacman -U ./game-booster-*.pkg.tar.zst` lalu aktifkan `systemctl --user enable --now game-booster.service` |
| **Windows 10/11 (EXE Instan)** | `GameTools-YudaDev-v1.3.0.exe` di [Halaman Release v1.3.0](https://github.com/YudaKunz/GameTools/releases/tag/v1.3.0) *(auto-build GitHub Actions)* | Unduh lalu jalankan (disarankan *Run as administrator*) |
| **Windows 10/11 (Portable Python)** | [`GameTools-Windows-v1.3.0.zip`](https://github.com/YudaKunz/GameTools/releases/tag/v1.3.0) | Ekstrak lalu jalankan `python game_booster_win.py` |

*(Jika file `.exe` Windows belum muncul tepat setelah rilis baru, tunggu ±1 menit karena GitHub Actions sedang meng-compile otomatis di cloud.)*

### 2. Log Pembaruan Terbaru (`v1.2.0` → `v1.3.0`)

### Ringkasan Pembaruan
- Rebrand Game Booster Pro menjadi GameTools & pindah repo ke YudaKunz/GameTools

### Perubahan dari `v1.2.0` → `v1.3.0`
**Daftar Commit:**
- chore: hapus skrip patch sementara & abaikan patch_*.py (`aa708c2`)
**Diperbarui:** `.github/workflows/build-windows-exe.yml`, `.gitignore`, `PKGBUILD`, `daemon.py`, `game-booster-ctl`, `game-booster.desktop`, `game-booster.install`, `game-booster.service`, `helper.py`, `install.sh`, `release.py`, `ui.py`, `windows/build_windows.bat`, `windows/game_booster_win.py`
**Dihapus:** `patch_auto_hw_specs.py`

### 3. Arsip Semua Versi Berurutan

| Versi | Tanggal Rilis | Link Unduhan |
| :--- | :--- | :--- |
| `v1.3.0` | 2026-12-22 | [Unduh v1.3.0](https://github.com/YudaKunz/GameTools/releases/tag/v1.3.0) |
| `v1.2.0` | 2026-12-22 | [Unduh v1.2.0](https://github.com/YudaKunz/GameTools/releases/tag/v1.2.0) |
| `v1.1.0` | 2026-12-22 | [Unduh v1.1.0](https://github.com/YudaKunz/GameTools/releases/tag/v1.1.0) |
| `v1.0.0` | 2026-12-22 | [Unduh v1.0.0](https://github.com/YudaKunz/GameTools/releases/tag/v1.0.0) |

<!-- AUTO_DOWNLOAD_END -->
