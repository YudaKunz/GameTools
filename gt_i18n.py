"""Bilingual i18n helper (English canonical + Indonesian + OS locale auto-detect) for GameTools."""
from __future__ import annotations

import json
import locale
import os
import re
import tempfile
import time
from pathlib import Path

SUPPORTED_LANGS = ("auto", "en", "id")
_CACHE: dict[str, object] = {"ts": 0.0, "mtime": None, "cfg": "auto", "path": ""}

ID_DICT: dict[str, str] = {
    "Force Performance CPU & Swappiness 10": "Paksa Performa CPU & Swappiness 10",
    "Max Sustained Boost (EPB=0, GPU Max/Boost & RAPL Spec)": "Boost Maksimal Stabil (EPB=0, GPU Max/Boost & RAPL Spec)",
    "Set MESA_LOADER_DRIVER_OVERRIDE=crocus & LIBGL_ALWAYS_SOFTWARE=0 for Flatpak PolyMC/Sober.": "Set MESA_LOADER_DRIVER_OVERRIDE=crocus & LIBGL_ALWAYS_SOFTWARE=0 di Flatpak PolyMC/Sober.",
    "Pro Engine & Real Hardware Status": "Pro Engine & Status Hardware Asli",
    "// Add these 2 lines inside the binds { ... } block in ~/.config/niri/config.kdl\nMod+G { spawn \"/usr/bin/game-booster-ctl\" \"toggle\"; }\nMod+Shift+G { spawn \"/usr/bin/game-booster\"; }\n\n// Window rule mengambang (ditambahkan otomatis oleh game-booster-ctl integrate-niri)\nwindow-rule {\n    match app-id=\"id.yuda.GameBooster\"\n    open-floating true\n    default-column-width { fixed 960; }\n    default-window-height { fixed 690; }\n}": "// Masukkan 2 baris ini ke dalam blok binds { ... } di ~/.config/niri/config.kdl\nMod+G { spawn \"/usr/bin/game-booster-ctl\" \"toggle\"; }\nMod+Shift+G { spawn \"/usr/bin/game-booster\"; }\n\n// Window rule mengambang (ditambahkan otomatis oleh game-booster-ctl integrate-niri)\nwindow-rule {\n    match app-id=\"id.yuda.GameBooster\"\n    open-floating true\n    default-column-width { fixed 960; }\n    default-window-height { fixed 690; }\n}",
    "\nOptional — add these 2 lines inside Niri/iNiR binds { ... } block:": "\nOpsional — masukkan 2 baris ini ke blok binds { ... } Niri/iNiR:",
    " (active while gaming)": " (aktif saat game)",
    " (also active idle)": " (aktif juga idle)",
    " • SUDOERS REQUIRED": " • PERLU SUDOERS",
    "+ Add Game": "+ Tambah Game",
    "AC Connected": "AC Tercolok",
    "AC power active — full PL1 & MHz limits available": "Daya charger aktif — batas PL1 & MHz penuh tersedia",
    "AC {pct}": "AC {pct}",
    "ACTIVE": "AKTIF",
    "ACTIVE (Renice / GPU / ZRAM / Cache fully reversible)": "AKTIF (Renice / GPU / ZRAM / Cache full reversible)",
    "AVAILABLE": "TERSEDIA",
    "About & License — Yuda Dev Software": "Tentang & Lisensi — Yuda Dev Software",
    "About Yuda Dev Software & License": "Tentang Yuda Dev Software & Lisensi",
    "Accurate scan complete ({elapsed:.1f}s): +{added} new, -{removed} removed (total {total}).": "Pemindaian akurat selesai ({elapsed:.1f}s): +{added} baru, -{removed} sampah (total {total}).",
    "Active Warnings": "Peringatan Aktif",
    "Active Warnings ({n})": "Peringatan Aktif ({n})",
    "Add Game / .exe": "Tambah Game / .exe",
    "Add newly detected .exe games straight to the Game Library tab.": "Masukkan game .exe baru langsung ke tab Sortir Game.",
    "Advanced Features: Thermal, Services &amp; Background": "Fitur Lanjutan: Thermal, Service &amp; Latar Belakang",
    "All": "Semua",
    "All system settings restored to defaults.": "Semua pengaturan sistem dikembalikan ke default.",
    "Apply scaling_min_freq & scaling_max_freq limits only while gaming (reverts on exit).": "Terapkan batas scaling_min_freq & scaling_max_freq hanya saat bermain (rollback saat selesai).",
    "Auto": "Otomatis",
    "Auto ({lang})": "Otomatis ({lang})",
    "Auto Detection": "Deteksi Otomatis",
    "Auto Game Mode": "Mode Game Otomatis",
    "Auto-Sort New .exe to Library": "Auto-Sortir .exe Baru ke Library",
    "Auto-Start Daemon on Login": "Auto-Start Daemon Saat Login",
    "Auto-sorted new .exe game: {nice_name} ({exe_low})": "Auto-sortir game .exe baru: {nice_name} ({exe_low})",
    "Automatic Thermal Guard (82°C)": "Thermal Guard Otomatis (82°C)",
    "Automatic thermal control, service pausing, close-to-background &amp; legacy daemon conflicts.": "Kontrol suhu otomatis, jeda service, mode tutup ke background &amp; konflik daemon lama.",
    "Automatically adapts to the system processor MHz range.": "Menyesuaikan otomatis rentang MHz prosesor sistem.",
    "Automatically adapts to this laptop/PC CPU & GPU MHz range.": "Otomatis menyesuaikan rentang MHz CPU & GPU laptop/PC ini.",
    "Automatically enter Game Mode when this game opens": "Otomatis masuk Game Mode saat game ini terbuka",
    "Automatically recognize new Windows games outside Wine system helpers.": "Otomatis kenali game Windows baru di luar helper sistem Wine.",
    "Automatically wrap game launches with GameMode.": "Otomatis membungkus peluncuran game dengan GameMode.",
    "Available Power Profiles: {pp}\nGameMode (gamemoderun): {gm}\nZRAM detected: {zr}\nDeep Boost Helper: {hb}": "Power Profiles tersedia: {pp}\nGameMode (gamemoderun): {gm}\nZRAM terdeteksi: {zr}\nDeep Boost Helper: {hb}",
    "Balanced\nDaily Normal": "Balanced\nNormal Harian",
    "Balanced profile keeps terminals, VSCodium, and background services steady.": "Balanced profile untuk terminal, VSCodium, dan service latar belakang tetap stabil.",
    "Balanced • GPU Headroom ({p3_lo}-{p3_hi} MHz)": "Seimbang • GPU Lega ({p3_lo}-{p3_hi} MHz)",
    "Battery": "Baterai",
    "Battery Mode{pct_txt}: plug in charger to prevent PL1 & MHz throttling.": "Mode Baterai{pct_txt}: colok charger agar PL1 & MHz tidak dipangkas.",
    "Battery Mode{pct_txt}: plug in charger to prevent PL1/MHz throttling": "Mode Baterai{pct_txt}: colok charger agar PL1/MHz tidak dipangkas",
    "Battery mode ({detail}) — plug in charger to prevent PL1 & MHz throttling": "Mode baterai ({detail}) — colok charger agar PL1 & MHz tidak dipangkas",
    "Battery mode: plug in charger to prevent PL1 & MHz throttling": "Mode baterai: colok charger agar PL1 & MHz tidak dipangkas",
    "Battery {pct}": "Baterai {pct}",
    "Boost all java/sober/wine/Steam threads & highest ionice (safe below compositor).": "Naikkan semua thread java/sober/wine/Steam & ionice tertinggi (aman di bawah compositor).",
    "Booster settings updated.": "Pengaturan Booster diperbarui.",
    "CPU MHz Quick Preset": "Preset Cepat CPU MHz",
    "CPU vs GPU Power Profile (Anti-Drop)": "Profil Daya CPU vs GPU (Anti-Drop)",
    "CPU, GPU, RAPL, EPB, ananicy & services restored.": "CPU, GPU, RAPL, EPB, ananicy & service dikembalikan.",
    "CPU, RAM/ZRAM, and GPU are focused on gaming. Exiting the game restores the system automatically.": "CPU, RAM/ZRAM, dan GPU difokuskan untuk game. Keluar game akan mengembalikan sistem otomatis.",
    "CPU: {ct} MHz • GPU floor: {gmhz} MHz{oc_txt}.": "CPU: {ct} MHz • GPU floor: {gmhz} MHz{oc_txt}.",
    "Cancel": "Batal",
    "Charger connected ({detail}) — PL1 & MHz full limits available": "Charger tercolok ({detail}) — batas PL1 & MHz penuh tersedia",
    "Charger unplugged! PL1 & MHz may be throttled on battery.": "Charger tercabut! PL1 & MHz dapat dipangkas saat memakai baterai.",
    "Checking for governor & nice conflicts...": "Memeriksa potensi konflik governor & nice...",
    "Checking legacy daemon...": "Memeriksa daemon lama...",
    "Clear Legacy niri-gamemode Conflict": "Bersihkan Konflik niri-gamemode Lama",
    "Close Game": "Tutup Game",
    "Closing the window only exits the GUI; game-booster.service daemon keeps running.": "Menutup jendela hanya mematikan GUI; daemon game-booster.service tetap berjalan.",
    "Coding & Server mode active": "Mode Coding & Server aktif",
    "Comma-separated. Niri, iNiR, PipeWire, Tailscale, and GameTools are always protected.": "Pisahkan dengan koma. Niri, iNiR, PipeWire, Tailscale, dan GameTools selalu dilindungi.",
    "Compress cold RAM faster into ZRAM for game textures (requires Deep Boost).": "Kompres RAM dingin lebih cepat ke ZRAM untuk ruang tekstur game (butuh Deep Boost).",
    "Conflict": "Konflik",
    "Conflict detected: gamemoded is running concurrently with GameTools.": "Konflik terdeteksi: gamemoded aktif bersamaan dengan GameTools.",
    "Copy Niri Configuration": "Salin Konfigurasi Niri",
    "Custom (Manual Values)": "Kustom (Angka Sendiri)",
    "Custom (Manual)": "Kustom (Manual)",
    "Custom CPU Limits (Min / Max MHz)": "Angka Kustom CPU (Min / Max MHz)",
    "DETECTED ACTIVE (PID {pids}) — click Stop to avoid conflicts.": "TERDETEKSI AKTIF (PID {pids}) — klik Hentikan agar tidak bentrok.",
    "DETECTED GAME PROCESSES RIGHT NOW": "PROSES GAME TERDETEKSI SEKARANG",
    "Daemon is not responding to Pro API (try restarting game-booster.service).": "Daemon belum merespons Pro API (coba restart game-booster.service).",
    "Daemon is not running": "Daemon belum berjalan",
    "Desktop": "Desktop",
    "Detect All .exe Files (Wine/Proton)": "Deteksi Semua File .exe (Wine/Proton)",
    "Detected Hardware Specs (Automatic)": "Spesifikasi Hardware Terdeteksi (Otomatis)",
    "Detecting system CPU & GPU...": "Mendeteksi CPU & GPU sistem...",
    "Direct mains power (no battery)": "Daya listrik langsung (tanpa baterai)",
    "Disable Game Mode": "Matikan Game Mode",
    "Dynamic": "Dinamis",
    "Dynamic ({hmin}-{hmax} MHz • Default)": "Dinamis ({hmin}-{hmax} MHz • Default)",
    "Dynamic ({rpn}-{rp0} MHz)": "Dinamis ({rpn}-{rp0} MHz)",
    "Enable Automatic Game Mode": "Aktifkan Mode Game Otomatis",
    "Enable Deep Boost (Optional: GPU i915, Renice, HDD I/O, ZRAM &amp; Cache)": "Aktifkan Deep Boost (Opsional: GPU i915, Renice, I/O HDD, ZRAM &amp; Cache)",
    "Enable Game Mode": "Aktifkan Game Mode",
    "Enable booster instantly when a game is detected.": "Aktifkan booster seketika saat game terdeteksi.",
    "Enable full performance bias & raise PL1 only up to official vendor cap (if BIOS allows).": "Aktifkan bias performa penuh & naikkan PL1 hanya sampai batas resmi vendor (bila dibuka BIOS).",
    "Enable mesa_glthread=true": "Aktifkan mesa_glthread=true",
    "Enable/disable game-booster.service automatically via systemd --user.": "Aktifkan/nonaktifkan game-booster.service otomatis lewat systemd --user.",
    "English": "English",
    "Failed to launch: {exc}": "Gagal menjalankan: {exc}",
    "File not found: {ep}": "File tidak ditemukan: {ep}",
    "File {cfg} not found — Niri integration skipped.": "File {cfg} tidak ditemukan — integrasi Niri dilewati.",
    "Follows system language by default; restarts window when changed.": "Default mengikuti bahasa sistem; jendela dimuat ulang saat diubah.",
    "Force Hardware GPU Rendering (crocus)": "Paksa Render GPU Hardware (crocus)",
    "Force OpenGL for Wine/Proton (WINED3D)": "Paksa OpenGL Wine/Proton (WINED3D)",
    "Full Game Thread Priority (nice -10 + I/O)": "Prioritas Penuh Thread Game (nice -10 + I/O)",
    "GPU Clock Lock Target": "Target Kunci Clock GPU",
    "GPU Not Detected": "GPU Tidak Terdeteksi",
    "GUI closed to save RAM/CPU; game detection & optimization remain active.": "GUI ditutup agar hemat RAM/CPU; optimasi & deteksi game tetap berjalan.",
    "Game Mode ACTIVE": "Game Mode AKTIF",
    "Game Mode ACTIVE ({reason})": "Game Mode AKTIF ({reason})",
    "Game Mode Active ({tag}) — {gname}": "Game Mode Aktif ({tag}) — {gname}",
    "Game Mode rollback complete — system back to normal.": "Rollback Game Mode selesai — sistem kembali normal.",
    "Game Name": "Nama Game",
    "Game added manually: {name}": "Game ditambahkan manual: {name}",
    "Game name is required.": "Nama game wajib diisi.",
    "Game not found": "Game tidak ditemukan",
    "Game not found.": "Game tidak ditemukan.",
    "Game removed from library ({gid}).": "Game dihapus dari daftar ({gid}).",
    "GameTools Active": "GameTools Aktif",
    "GameTools Daemon Disconnected": "Daemon GameTools Tidak Terhubung",
    "GameTools Running in Background": "GameTools Aktif di Latar Belakang",
    "GameTools v1.4.0 — Yuda Dev Software\nAuthor: Yuda • © 2026 Yuda Dev Software • License: MIT": "GameTools v1.4.0 — Yuda Dev Software\nPembuat: Yuda • © 2026 Yuda Dev Software • Lisensi: MIT",
    "GameTools v1.4.0 • Author: Yuda • © 2026 Yuda Dev Software (MIT License)": "GameTools v1.4.0 • Pembuat: Yuda • © 2026 Yuda Dev Software (MIT License)",
    "GameTools window rule added & Niri reloaded (backup: {name}).": "Window rule GameTools ditambahkan & Niri di-reload (backup: {name}).",
    "GameTools window rule already exists in ~/.config/niri/config.kdl.": "Window rule GameTools sudah ada di ~/.config/niri/config.kdl.",
    "GameTools — Auto Standby": "GameTools — Siaga Otomatis",
    "GameTools — Battery Mode": "GameTools — Mode Baterai",
    "GameTools — gamemoded Conflict": "GameTools — Konflik gamemoded",
    "HDD Cache Freed": "Cache HDD Lega",
    "HDD page cache cleared (+{freed} MB RAM freed)": "Page cache HDD dibersihkan (+{freed} MB RAM lega)",
    "Hardware range for {gpu_model}: {rpn}–{rp0} MHz (reverts automatically on exit).": "Rentang hardware {gpu_model}: {rpn}–{rp0} MHz (otomatis kembali saat keluar).",
    "Hardware range: {hw_min}-{hw_max} MHz ({driver}) • Target: {target_txt}": "Rentang hardware: {hw_min}-{hw_max} MHz ({driver}) • Target: {target_txt}",
    "Helpful for OpenGL games (like Minecraft) on Intel HD 500.": "Berguna untuk game OpenGL (seperti Minecraft) pada Intel HD 500.",
    "High Gaming ({p4_lo}-{p4_hi} MHz)": "Tinggi Gaming ({p4_lo}-{p4_hi} MHz)",
    "High Performance ({p5_lo}-{p5_hi} MHz)": "Performa Tinggi ({p5_lo}-{p5_hi} MHz)",
    "INACTIVE — run the Deep Boost command below": "BELUM AKTIF — jalankan perintah Deep Boost di bawah",
    "Idle / Safe Default": "Idle / Default Aman",
    "Inactive": "Nonaktif",
    "Indonesian": "Bahasa Indonesia",
    "Intel i915 GPU clock floor raised to gaming mode": "GPU Intel i915 clock floor dinaikkan ke mode gaming",
    "Invalid MHz value": "Angka MHz tidak valid",
    "Invalid language. Use: auto | en | id": "Bahasa tidak valid. Gunakan: auto | en | id",
    "Invalid mode": "Mode tidak valid",
    "Keep CPU MHz Locked When Idle (Not Recommended)": "Kunci CPU MHz Juga Saat Idle (Tidak Disarankan)",
    "Keep OFF so CPU clocks scale down automatically after gaming to stay cool.": "Biarkan MATI agar clock CPU otomatis turun saat game ditutup dan suhu tetap dingin.",
    "Keep Running in Background When Closed": "Tetap Aktif di Latar Belakang Saat Ditutup",
    "Language / Bahasa": "Bahasa / Language",
    "Language saved: {code} (effective: {eff}, system: {sys_lang})": "Bahasa disimpan: {code} (aktif: {eff}, sistem: {sys_lang})",
    "Language: configured={cfg}, effective={eff}, system={sys_lang}": "Bahasa: disetel={cfg}, aktif={eff}, sistem={sys_lang}",
    "Launching game: {name}": "Menjalankan game: {name}",
    "Launching {name}": "Menjalankan {name}",
    "Loading kernel sensors...": "Memuat sensor kernel...",
    "Lock Intel i915 GPU Clock": "Kunci Clock GPU Intel i915",
    "Lock performance governor, EPP, Turbo ON, and swappiness=10 during Game Mode.": "Kunci governor performance, EPP, Turbo aktif, dan swappiness=10 saat Mode Game.",
    "Low Power Saver ({hmin}-{p2_hi} MHz)": "Rendah Hemat Daya ({hmin}-{p2_hi} MHz)",
    "Lower browsers, editors & indexers to nice +15 / idle I/O without touching audio/compositor.": "Turunkan browser, editor, & indexer ke nice +15 / I/O idle tanpa menyentuh audio/compositor.",
    "MEDIA / SAVER": "MEDIA / HEMAT",
    "Manual CPU MHz Limits (Game Mode)": "Atur Manual Batas CPU MHz (Mode Game)",
    "Maximum Full ({hmax}-{hmax} MHz)": "Maksimal Penuh ({hmax}-{hmax} MHz)",
    "Media / Cool\nPower-Saver": "Nonton / Adem\nPower-Saver",
    "Media / Power-Saver Mode": "Mode Nonton / Hemat Daya",
    "Media mode (cool & quiet) active": "Mode Nonton (adem & senyap) aktif",
    "Name (A–Z)": "Nama (A–Z)",
    "Niri configuration copied!": "Konfigurasi Niri disalin!",
    "Niri validation failed; config restored from backup.": "Validasi Niri gagal; config dikembalikan dari backup.",
    "No": "Tidak",
    "No conflict with gamemoded": "Tidak ada konflik dengan gamemoded",
    "No game processes are currently running.": "Belum ada proses game yang sedang berjalan.",
    "No matching games yet. Click 'Rescan' or '+ Add Game'.": "Belum ada game cocok. Klik 'Scan Ulang' atau '+ Tambah Game'.",
    "Normal / Release": "Normal / Lepas",
    "Not Supported on This Hardware": "Tidak Didukung Hardware Ini",
    "Not installed": "Belum terpasang",
    "OK (Off)": "Aman (Off)",
    "OK — no legacy niri-gamemode daemon is running.": "Aman — tidak ada daemon lama niri-gamemode yang berjalan.",
    "Opening a registered game or Wine/Proton .exe triggers Game Mode automatically.": "Membuka game terdaftar atau file .exe Wine/Proton akan memicu Game Mode seketika.",
    "Pause Bot & Remote Desktop While Gaming": "Jeda Bot & Remote Desktop Saat Main",
    "Pause ananicy-cpp During Game Mode": "Jeda ananicy-cpp Saat Mode Game",
    "Power profile -> performance (CPU burst ready)": "Power profile -> performance (CPU burst siap)",
    "Power supply status not readable from sysfs": "Status catu daya belum terbaca dari sysfs",
    "Power-saver active to keep the laptop cool & quiet while playing media.": "Power-saver aktif agar laptop adem & senyap saat memutar video.",
    "Prevent GUI window from competing with game threads if left open on another workspace.": "Cegah jendela GUI menyela thread game jika dibiarkan terbuka di workspace lain.",
    "Prevent ananicy-cpp from resetting game priority; automatically resumes when done.": "Cegah ananicy-cpp mereset prioritas game; otomatis hidup kembali saat selesai.",
    "Prioritize Game Processes": "Prioritaskan Proses Game",
    "Process & scan folder list saved.": "Daftar proses & folder scan disimpan.",
    "Process &amp; Scan Folder List": "Daftar Proses &amp; Folder Scan",
    "Process Detection Keywords (comma-separated)": "Kata Kunci Deteksi Proses (pisahkan koma)",
    "Raise gt_min_freq_mhz while gaming for steadier FPS (requires Deep Boost).": "Naikkan gt_min_freq_mhz saat game agar FPS lebih stabil (butuh Deep Boost).",
    "Reading": "Membaca",
    "Reading AC / battery status...": "Membaca status AC / baterai...",
    "Reading CPU specifications...": "Membaca spesifikasi CPU...",
    "Reading GPU specifications...": "Membaca spesifikasi GPU...",
    "Reading hardware frequency limits...": "Membaca batas frekuensi hardware...",
    "Reading hardware specifications...": "Membaca spesifikasi hardware...",
    "Reading system GPU frequency range...": "Membaca rentang frekuensi GPU sistem...",
    "Realtime CPU, GPU, RAM & game priority optimizer without gimmicks for CachyOS Linux & Windows 10.": "Optimasi CPU, GPU, RAM & prioritas game realtime tanpa gimmick untuk CachyOS Linux & Windows 10.",
    "Reconnecting...": "Menghubungkan ulang...",
    "Release RAPL & lower GPU at CPU ≥82°C; release CPU limits at ≥86°C; recover ≤73°C.": "Lepas RAPL & turunkan GPU saat CPU ≥82°C; lepas batas CPU di ≥86°C; pulih ≤73°C.",
    "Remove from library": "Hapus dari daftar",
    "Rescan": "Scan Ulang",
    "Restore all settings to normal": "Kembalikan semua pengaturan ke normal",
    "Restoring previous session state (safe rollback)...": "Memulihkan state sesi sebelumnya (rollback aman)...",
    "Returned to Balanced mode": "Kembali ke Mode Balanced",
    "Returning to Balanced (Normal) mode": "Kembali ke Mode Balanced (Normal)",
    "Rollback complete.": "Rollback selesai.",
    "Run in fish terminal if you ever want to uninstall GameTools:": "Jalankan di terminal fish jika suatu saat ingin menghapus GameTools:",
    "Run in fish terminal to enable the limited-privilege root helper:": "Jalankan di terminal fish untuk mengaktifkan helper root berizin terbatas:",
    "Run sync + drop_caches before launching a game to free RAM (requires Deep Boost).": "Lakukan sync + drop_caches sebelum game jalan agar RAM lega (butuh Deep Boost).",
    "Save & Apply": "Simpan & Pakai",
    "Save Game": "Simpan Game",
    "Save List": "Simpan Daftar",
    "Scan Steam, PolyMC/Prism, Roblox Sober, and .exe folders": "Scan Steam, PolyMC/Prism, Roblox Sober, dan folder .exe",
    "Scan complete: +{added} new game(s) (total {total})": "Scan selesai: +{added} game baru (total {total})",
    "Search game name or .exe file...": "Cari nama game atau file .exe...",
    "Select File...": "Pilih File...",
    "Select Game / .exe File": "Pilih File Game / .exe",
    "Select an .exe / binary / launcher command.": "Pilih file .exe / binary / perintah launcher.",
    "Send fullscreen-window action to the active window when Game Mode starts.": "Kirim aksi fullscreen-window ke jendela aktif saat Game Mode mulai.",
    "Send notify-send when Game Mode starts/stops, Thermal Guard triggers, or GUI closes.": "Kirim notify-send saat Mode Game aktif/mati, Thermal Guard, atau GUI ditutup.",
    "Sending SIGTERM to {name} ({killed} process(es)).": "Mengirim SIGTERM ke {name} ({killed} proses).",
    "Set PROTON_USE_WINED3D=1 for Steam/Windows games if DXVK has issues.": "Set PROTON_USE_WINED3D=1 untuk game Steam/Windows bila DXVK bermasalah.",
    "Set nice +12 &amp; HDD idle I/O for browsers/Electron while gaming (requires Deep Boost).": "Set nice +12 &amp; HDD idle I/O untuk browser/Electron saat main (butuh Deep Boost).",
    "Set nice -5 &amp; high I/O priority for game processes (requires Deep Boost).": "Set nice -5 &amp; prioritas I/O tinggi untuk proses game (butuh Deep Boost).",
    "Show notifications when switching modes.": "Tampilkan pemberitahuan saat berpindah mode.",
    "Showing {shown} of {total} games (including auto-detected .exe)": "Menampilkan {shown} dari {total} game (termasuk auto-detect .exe)",
    "Skipping Games folder without valid .exe: {cname}": "Lewati folder Games tanpa .exe valid: {cname}",
    "Skipping Steam folder without valid .exe: {cname}": "Lewati Steam folder tanpa .exe valid: {cname}",
    "Standby": "Standby",
    "Stop localsearch-3 while gaming to avoid storage stalls; resumes when done.": "Hentikan localsearch-3 saat main agar storage tidak stall; hidup kembali saat selesai.",
    "Sudoers permission required for cpu-freq-cap": "Perlu izin sudoers untuk cpu-freq-cap",
    "Sudoers permission required for force-perf": "Perlu izin sudoers untuk force-perf",
    "Switch to performance (or balanced if CPU is limited).": "Beralih ke performance (atau balanced jika CPU terbatas).",
    "Switching to Media / Power-Saver mode": "Berpindah ke Mode Nonton / Hemat Daya",
    "System & Niri": "Sistem & Niri",
    "System Power Source": "Sumber Daya Sistem",
    "System status: checking...": "Status sistem: memeriksa...",
    "Temp {temp:.0f}°C — CPU/GPU/RAPL released to dynamic.": "Suhu {temp:.0f}°C — CPU/GPU/RAPL dilepas ke dinamis.",
    "Temp {temp:.0f}°C — RAPL restored & GPU lowered.": "Suhu {temp:.0f}°C — RAPL dikembalikan & GPU diturunkan.",
    "Temp {temp:.0f}°C — gaming profile restored.": "Suhu {temp:.0f}°C — profil gaming dipulihkan.",
    "Temporarily pause wa-bot, Cloudflare tunnel & cachy-remote (auto-resumes afterwards).": "Hentikan sementara wa-bot, Cloudflare tunnel & cachy-remote (auto-start kembali).",
    "Thermal Guard Active": "Thermal Guard Aktif",
    "Thermal Guard Recovered": "Thermal Guard Pulih",
    "This game has no command or executable configured yet.": "Game ini belum memiliki perintah atau file executable.",
    "Throttle Background Apps": "Redam Aplikasi Latar Belakang",
    "Throttle Heavy Background Processes": "Tahan Proses Latar Belakang Berat",
    "Uninstall Software (Clean Removal)": "Hapus Software (Uninstall Bersih)",
    "Unknown": "Tidak diketahui",
    "Unknown CPU": "CPU Tidak Diketahui",
    "Unknown command: {cmd}": "Perintah tidak dikenal: {cmd}",
    "Unsupported rapl-cap mode": "Mode rapl-cap tidak didukung",
    "Usage: game-booster-ctl [status|json|gui|toggle|game|idle|coding|media|scan|rollback|integrate-niri|lang [auto|en|id]]": "Pakai: game-booster-ctl [status|json|gui|toggle|game|idle|coding|media|scan|rollback|integrate-niri|lang [auto|en|id]]",
    "Use gamemoderun on Launch": "Gunakan gamemoderun Saat Launch",
    "Use gamemoderun when launching": "Gunakan gamemoderun saat dijalankan",
    "Very Low / Cool ({hmin}-{p1_hi} MHz)": "Sangat Rendah / Dingin ({hmin}-{p1_hi} MHz)",
    "View License": "Lihat Lisensi",
    "Waiting for a registered game or Wine/Proton .exe file...": "Menunggu deteksi game terdaftar atau file .exe Wine/Proton...",
    "Warning: ": "Peringatan: ",
    "Warning: charger unplugged while Game Mode is active.": "Peringatan: charger tercabut saat Mode Game aktif.",
    "Warning: gamemoded detected running concurrently.": "Peringatan: gamemoded terdeteksi aktif bersamaan.",
    "Window rule added (backup: {name}).": "Window rule ditambahkan (backup: {name}).",
    "Wine is not installed to run this .exe file.": "Wine tidak terinstal untuk menjalankan file .exe ini.",
    "YES": "YA",
    "[{mode_lbl}] CPU {ctxt} ({epb_txt}) • GPU {gtxt} • {rapl_txt} • Temp {ttxt} • Swap {swap}{ts_txt}{warn}": "[{mode_lbl}] CPU {ctxt} ({epb_txt}) • GPU {gtxt} • {rapl_txt} • Suhu {ttxt} • Swap {swap}{ts_txt}{warn}",
    "cpufreq driver is not available on this kernel/device.": "Driver cpufreq tidak tersedia di kernel/perangkat ini.",
    "cpufreq is not available on this system": "cpufreq tidak tersedia di sistem ini",
    "default dynamic": "dinamis bawaan",
    "gamemoded Status": "Status gamemoded",
    "gamemoded daemon is running but inactive for this session": "Daemon gamemoded berjalan namun tidak aktif pada sesi ini",
    "gamemoded is active concurrently — avoid gamemoderun to prevent governor & nice conflicts": "gamemoded aktif bersamaan — hindari gamemoderun agar governor & nice tidak bentrok",
    "gamemoded is running concurrently (governor/nice conflict risk)": "gamemoded aktif bersamaan (risiko konflik governor/nice)",
    "gamemoded is running concurrently. Disable gamemoderun to avoid governor & nice conflicts.": "gamemoded aktif bersamaan. Matikan gamemoderun agar governor & nice tidak saling menimpa.",
    "inactive (safe mode)": "nonaktif (mode aman)",
    "not detected": "tidak terdeteksi",
    "{count} process(es)": "{count} proses",
    "{gpu_model} does not expose MHz clock controls in the kernel.": "{gpu_model} tidak mengekspos pengaturan clock MHz di kernel.",
    "{m} MHz (Saver)": "{m} MHz (Hemat)"
}


def _cfg_path() -> Path:
    try:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            su = os.environ.get("SUDO_USER", "").strip()
            puid = os.environ.get("PKEXEC_UID", "").strip()
            import pwd
            if su and su != "root":
                return Path(pwd.getpwnam(su).pw_dir) / ".config" / "game-booster" / "pro_config.json"
            if puid.isdigit() and int(puid) > 0:
                return Path(pwd.getpwuid(int(puid)).pw_dir) / ".config" / "game-booster" / "pro_config.json"
    except Exception:
        pass
    return Path.home() / ".config" / "game-booster" / "pro_config.json"


def _lang_from_token(raw: str) -> str | None:
    s = (raw or "").strip()
    if not s:
        return None
    first = s.split(":")[0].strip()
    if not first or first.upper() in ("C", "POSIX", "C.UTF-8"):
        return None
    code = re.split(r"[_\-.@]", first)[0].lower()
    if code in ("id", "in"):
        return "id"
    return "en"


def detect_system_lang() -> str:
    env_override = os.environ.get("GAMETOOLS_LANG", "").strip().lower()
    if env_override in ("en", "id"):
        return env_override
    for key in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        res = _lang_from_token(os.environ.get(key, ""))
        if res is not None:
            return res
    try:
        loc = locale.getlocale()[0]
        if loc:
            res = _lang_from_token(loc)
            if res is not None:
                return res
    except Exception:
        pass
    for lc_file in (Path.home() / ".config" / "locale.conf", Path("/etc/locale.conf")):
        try:
            if not lc_file.is_file():
                continue
            vals: dict[str, str] = {}
            for ln in lc_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                ln = ln.strip()
                if not ln or ln.startswith("#") or "=" not in ln:
                    continue
                k, v = ln.split("=", 1)
                vals[k.strip()] = v.strip().strip('"').strip("'")
            for k in ("LC_ALL", "LC_MESSAGES", "LANG"):
                res = _lang_from_token(vals.get(k, ""))
                if res is not None:
                    return res
        except OSError:
            continue
    return "en"


def get_configured_lang() -> str:
    env_override = os.environ.get("GAMETOOLS_LANG", "").strip().lower()
    if env_override in SUPPORTED_LANGS:
        return env_override
    now = time.monotonic()
    cfg_p = _cfg_path()
    p_str = str(cfg_p)
    if _CACHE["path"] == p_str and (now - float(_CACHE["ts"])) < 1.0:
        return str(_CACHE["cfg"])
    val = "auto"
    mtime = None
    try:
        if cfg_p.is_file():
            mtime = cfg_p.stat().st_mtime_ns
            if _CACHE["path"] == p_str and _CACHE["mtime"] == mtime:
                _CACHE["ts"] = now
                return str(_CACHE["cfg"])
            data = json.loads(cfg_p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cand = str(data.get("language", "auto")).strip().lower()
                if cand in SUPPORTED_LANGS:
                    val = cand
    except Exception:
        pass
    _CACHE.update({"ts": now, "mtime": mtime, "cfg": val, "path": p_str})
    return val


def get_lang() -> str:
    cfg = get_configured_lang()
    if cfg in ("en", "id"):
        return cfg
    return detect_system_lang()


def set_configured_lang(lang: str) -> str:
    code = str(lang or "auto").strip().lower()
    if code not in SUPPORTED_LANGS:
        raise ValueError(f"Unsupported language: {code}")
    cfg_p = _cfg_path()
    cfg_p.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, object] = {}
    try:
        if cfg_p.is_file():
            loaded = json.loads(cfg_p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
    except Exception:
        data = {}
    data["language"] = code
    fd, tmp_name = tempfile.mkstemp(prefix=".pro_cfg_", suffix=".tmp", dir=str(cfg_p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_name, cfg_p)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    _CACHE.update({"ts": 0.0, "mtime": None, "cfg": code, "path": str(cfg_p)})
    return code


def tr(text: str) -> str:
    if get_lang() == "id":
        return ID_DICT.get(text, text)
    return text


def trf(text: str, **kwargs: object) -> str:
    tpl = tr(text)
    try:
        return tpl.format(**kwargs)
    except Exception:
        return text.format(**kwargs)
