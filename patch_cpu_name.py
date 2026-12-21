from pathlib import Path
import re
import shutil

PKG_DIR = Path("/home/yuda/niri-gamemode-src")
UI_PATH = PKG_DIR / "ui.py"
PB_PATH = PKG_DIR / "PKGBUILD"
BAK_DIR = PKG_DIR / "_backup_lama"

HELPER = r'''
def _get_cpu_model_name() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.lower().startswith("model name"):
                _, val = line.split(":", 1)
                name = val.strip()
                name = re.sub(r"\(R\)|\(TM\)|CPU\s*@.*|@.*$", "", name, flags=re.I)
                name = re.sub(r"\s+", " ", name).strip()
                if name:
                    return name
    except Exception:
        pass
    return "CPU"
'''

def main() -> int:
    txt = UI_PATH.read_text(encoding="utf-8")
    if "_get_cpu_model_name" in txt:
        print("Patch nama CPU sudah terpasang di ui.py.")
        return 0

    BAK_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(UI_PATH, BAK_DIR / "ui.py.pre-cpuname")

    # Pastikan modul re tersedia
    if "import re\n" not in txt:
        txt = "import re\n" + txt

    # Sisipkan fungsi helper sebelum class pertama
    m_cls = re.search(r"^class\s+\w+", txt, re.MULTILINE)
    if not m_cls:
        print("Gagal menemukan titik class di ui.py.")
        return 1
    txt = txt[: m_cls.start()] + HELPER + "\n\n" + txt[m_cls.start() :]

    # Ganti label judul kartu CPU statis -> dinamis
    replaced = False
    for pat, repl in [
        (r'("CPU"\s*,)', r'_get_cpu_model_name() + " (",'),
        (r'label\s*=\s*"CPU"', r'label=_get_cpu_model_name()'),
        (r'set_text\(\s*"CPU"\s*\)', r'set_text(_get_cpu_model_name())'),
        (r'title\s*=\s*"CPU"', r'title=_get_cpu_model_name()'),
    ]:
        if re.search(pat, txt):
            txt_new, n = re.subn(pat, repl, txt, count=1)
            if n:
                txt = txt_new
                replaced = True
                break

    if not replaced:
        print("Pola label 'CPU' spesifik tidak otomatis cocok. Kirim hasil grep langkah 1 agar saya sesuaikan baris pastinya.")
        return 1

    compile(txt, str(UI_PATH), "exec")
    UI_PATH.write_text(txt, encoding="utf-8")
    print("ui.py berhasil dipatch untuk menampilkan model CPU asli.")

    # Naikkan pkgrel di PKGBUILD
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
