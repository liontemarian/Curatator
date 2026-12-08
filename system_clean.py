"""Curatare sistem: DOAR locatii cunoscute ca sigure (cache-uri, temp, dump-uri),
programe instalate (dezinstalare prin uninstaller-ul lor) si o privire in AppData/ProgramData."""
import glob
import os
import shutil
import subprocess
import time

from core import IS_WIN, dir_size

E = os.path.expandvars
LOCAL, ROAMING = "%LOCALAPPDATA%", "%APPDATA%"

# (id, nume, [modele de cale], necesita admin, nota, "inchide aplicatia" )
TARGETS = [
    ("user_temp", "Temp utilizator", [r"%TEMP%"], False, "Fisiere temporare ale programelor", ""),
    ("win_temp", "Temp Windows", [r"%WINDIR%\Temp"], True, "Fisiere temporare ale sistemului", ""),
    ("wu_dl", "Descarcari Windows Update", [r"%WINDIR%\SoftwareDistribution\Download"], True,
     "Kituri de update deja instalate; se descarca din nou daca e nevoie", ""),
    ("do_cache", "Delivery Optimization", [
        r"%WINDIR%\ServiceProfiles\NetworkService\AppData\Local\Microsoft\Windows\DeliveryOptimization\Cache"],
     True, "Cache de partajare a update-urilor", ""),
    ("dumps", "Crash dumps", [LOCAL + r"\CrashDumps", r"%WINDIR%\Minidump", r"%WINDIR%\MEMORY.DMP",
                              r"%WINDIR%\LiveKernelReports"], True, "Rapoarte de crash (utile doar la depanare)", ""),
    ("wer", "Rapoarte de erori Windows", [r"%PROGRAMDATA%\Microsoft\Windows\WER\ReportArchive",
                                         r"%PROGRAMDATA%\Microsoft\Windows\WER\ReportQueue",
                                         LOCAL + r"\Microsoft\Windows\WER"], True, "", ""),
    ("chrome", "Cache Chrome", [LOCAL + r"\Google\Chrome\User Data\*\Cache",
                                LOCAL + r"\Google\Chrome\User Data\*\Code Cache",
                                LOCAL + r"\Google\Chrome\User Data\*\GPUCache"], False,
     "Nu sterge parole, istoric sau tab-uri", "Chrome"),
    ("edge", "Cache Edge", [LOCAL + r"\Microsoft\Edge\User Data\*\Cache",
                            LOCAL + r"\Microsoft\Edge\User Data\*\Code Cache",
                            LOCAL + r"\Microsoft\Edge\User Data\*\GPUCache"], False,
     "Nu sterge parole, istoric sau tab-uri", "Edge"),
    ("firefox", "Cache Firefox", [LOCAL + r"\Mozilla\Firefox\Profiles\*\cache2"], False, "", "Firefox"),
    ("nvidia", "Cache shadere NVIDIA / DirectX", [LOCAL + r"\NVIDIA\DXCache", LOCAL + r"\NVIDIA\GLCache",
                                                  LOCAL + r"\D3DSCache"], False,
     "Se reconstruiesc automat (primul start al jocurilor poate fi putin mai lent)", ""),
    ("nvidia_dl", "Kituri vechi de driver NVIDIA", [r"%PROGRAMDATA%\NVIDIA Corporation\Downloader"], True, "", ""),
    ("discord", "Cache Discord", [ROAMING + r"\discord\Cache", ROAMING + r"\discord\Code Cache"], False, "",
     "Discord"),
    ("teams", "Cache Teams", [ROAMING + r"\Microsoft\Teams\Cache", LOCAL +
                              r"\Packages\MSTeams_8wekyb3d8bbwe\LocalCache\Microsoft\MSTeams\EBWebView\Default\Cache"],
     False, "", "Teams"),
    ("spotify", "Cache Spotify", [LOCAL + r"\Spotify\Data"], False, "Melodiile descarcate offline se pierd", "Spotify"),
    ("pip", "Cache pip", [LOCAL + r"\pip\Cache"], False, "Pachetele se descarca din nou la nevoie", ""),
    ("npm", "Cache npm", [LOCAL + r"\npm-cache"], False, "Pachetele se descarca din nou la nevoie", ""),
    ("gradle", "Cache Gradle", [r"%USERPROFILE%\.gradle\caches"], False,
     "Mare la proiecte Flutter/Android; primul build dupa e mai lent", ""),
]


def is_admin():
    if not IS_WIN:
        return os.geteuid() == 0 if hasattr(os, "geteuid") else False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa
        return False


def _paths(patterns):
    out = []
    for p in patterns:
        p = E(p)
        if "%" in p:  # variabila de mediu inexistenta
            continue
        out += [x for x in glob.glob(p) if os.path.exists(x)]
    return out


def _size(p):
    if os.path.isfile(p):
        try:
            return os.path.getsize(p)
        except OSError:
            return 0
    return dir_size(p)[0]


def targets():
    admin = is_admin()
    res = []
    for tid, name, pats, need_admin, note, app in TARGETS:
        paths = _paths(pats)
        if not paths:
            continue
        size = sum(_size(p) for p in paths)
        res.append({"id": tid, "name": name, "paths": paths, "size": size, "admin": need_admin,
                    "can": admin or not need_admin, "note": note, "app": app})
    res.sort(key=lambda t: -t["size"])
    return {"admin": admin, "targets": res, "recycle": recycle_bin_size()}


def _wipe(path, cutoff=None):
    """Sterge CONTINUTUL unui folder (folderul ramane). Fisierele blocate sau mai noi decat
    `cutoff` (timestamp) sunt sarite."""
    freed = skipped = 0
    if os.path.isfile(path):
        try:
            s = os.path.getsize(path)
            os.remove(path)
            return s, 0
        except OSError:
            return 0, 1
    try:
        entries = list(os.scandir(path))
    except OSError:
        return 0, 1
    for e in entries:
        try:
            if cutoff:
                newest = dir_size(e.path)[1] if e.is_dir(follow_symlinks=False) else e.stat().st_mtime
                if newest > cutoff:
                    continue
            if e.is_dir(follow_symlinks=False):
                s = dir_size(e.path)[0]
                shutil.rmtree(e.path)
                freed += s
            else:
                s = e.stat(follow_symlinks=False).st_size
                os.remove(e.path)
                freed += s
        except OSError:
            # folder partial blocat: incearca ce se poate din el
            if e.is_dir(follow_symlinks=False):
                f, sk = _wipe(e.path, cutoff)
                freed += f
                skipped += sk + 1
            else:
                skipped += 1
    return freed, skipped


def clean(ids):
    admin = is_admin()
    by_id = {t[0]: t for t in TARGETS}
    report = []
    for tid in ids:
        t = by_id.get(tid)
        if not t:
            continue
        if t[3] and not admin:
            report.append({"id": tid, "name": t[1], "freed": 0, "skipped": 0,
                           "error": "Necesita administrator (porneste Porneste_Admin.bat)"})
            continue
        freed = skipped = 0
        cutoff = time.time() - 86400 if tid in ("user_temp", "win_temp") else None  # temp: doar > 24h
        for p in _paths(t[2]):
            f, s = _wipe(p, cutoff)
            freed += f
            skipped += s
        report.append({"id": tid, "name": t[1], "freed": freed, "skipped": skipped})
    return {"report": report, "freed": sum(r["freed"] for r in report)}


# ---------- Recycle Bin ----------
def recycle_bin_size():
    if not IS_WIN:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class SHQUERYRBINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong),
                        ("i64NumItems", ctypes.c_longlong)]
        info = SHQUERYRBINFO(ctypes.sizeof(SHQUERYRBINFO), 0, 0)
        ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
        return {"size": info.i64Size, "items": info.i64NumItems}
    except Exception:  # noqa
        return None


def empty_recycle_bin():
    if not IS_WIN:
        return {"error": "Doar pe Windows"}
    import ctypes
    before = recycle_bin_size() or {"size": 0}
    SHERB_NOCONFIRMATION, SHERB_NOPROGRESSUI, SHERB_NOSOUND = 1, 2, 4
    ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND)
    return {"freed": before["size"]}


def disk_cleanup():
    """Porneste Disk Cleanup din Windows (pentru Windows.old, update-uri vechi etc.)."""
    if not IS_WIN:
        return {"error": "Doar pe Windows"}
    subprocess.Popen(["cleanmgr.exe", "/d", os.environ.get("SystemDrive", "C:")])
    return {"ok": True}


# ---------- Programe instalate ----------
def programs():
    if not IS_WIN:
        return []
    import winreg
    roots = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
    seen, out = set(), []
    for hive, key in roots:
        try:
            k = winreg.OpenKey(hive, key)
        except OSError:
            continue
        for i in range(winreg.QueryInfoKey(k)[0]):
            try:
                sk = winreg.OpenKey(k, winreg.EnumKey(k, i))
            except OSError:
                continue

            def v(name):
                try:
                    return winreg.QueryValueEx(sk, name)[0]
                except OSError:
                    return None
            name = v("DisplayName")
            if not name or v("SystemComponent") == 1 or v("ParentKeyName") or not v("UninstallString"):
                continue
            if name in seen:
                continue
            seen.add(name)
            size = (v("EstimatedSize") or 0) * 1024
            loc = v("InstallLocation")
            out.append({"name": name, "publisher": v("Publisher") or "", "version": v("DisplayVersion") or "",
                        "size": size, "date": v("InstallDate") or "", "location": loc or "",
                        "uninstall": v("UninstallString")})
    out.sort(key=lambda p: -p["size"])
    return out


def uninstall(name):
    """Porneste uninstaller-ul oficial al programului (cu fereastra lui, nu silentios)."""
    for p in programs():
        if p["name"] == name:
            subprocess.Popen(p["uninstall"], shell=True)
            return {"ok": True}
    return {"error": "Program negasit"}


# ---------- Ce ocupa loc in AppData / ProgramData (doar vizualizare) ----------
def heavy_folders(limit=40):
    bases = [E(LOCAL), E(ROAMING), E(r"%PROGRAMDATA%"), E(r"%USERPROFILE%\AppData\LocalLow")]
    out = []
    for b in bases:
        if "%" in b or not os.path.isdir(b):
            continue
        try:
            for e in os.scandir(b):
                if e.is_dir(follow_symlinks=False):
                    s, newest = dir_size(e.path)
                    out.append({"path": e.path, "size": s, "mtime": newest})
        except OSError:
            pass
    out.sort(key=lambda x: -x["size"])
    return out[:limit]
