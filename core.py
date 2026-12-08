"""Index de fisiere (SQLite), scanare si reguli de protectie."""
import os
import sqlite3
import threading
import time

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "index.db")
IS_WIN = os.name == "nt"
HOME = os.path.expanduser("~")

CATEGORIES = {
    "Imagini": "jpg jpeg png gif bmp webp heic tif tiff svg raw cr2 nef ico",
    "Video": "mp4 mkv avi mov wmv flv webm m4v mpg mpeg 3gp",
    "Audio": "mp3 wav flac aac ogg m4a wma opus",
    "Documente": "pdf doc docx odt rtf txt md xls xlsx ods csv ppt pptx odp epub tex",
    "Arhive": "zip rar 7z tar gz bz2 xz tgz iso",
    "Instalatoare": "exe msi msix appx apk dmg",
    "Cod": "py js ts jsx tsx java c cpp h hpp cs dart go rs php html css json xml yaml yml ino sql ipynb kt swift sh bat ps1",
    "Temporare": "tmp temp bak old log dmp crdownload part partial",
}
EXT2CAT = {e: c for c, exts in CATEGORIES.items() for e in exts.split()}

# Foldere "grele" de dezvoltare: le indexam ca o singura intrare (dimensiune totala)
DEV_CACHE_DIRS = {"node_modules", "__pycache__", ".dart_tool", ".gradle", ".pytest_cache", ".mypy_cache"}
SKIP_DIRS = {"$recycle.bin", "system volume information", ".git", ".svn", ".hg", ".cache"}


def temp_dirs():
    out = set()
    for v in ("TEMP", "TMP"):
        p = os.environ.get(v)
        if p:
            out.add(os.path.normcase(os.path.abspath(p)))
    if IS_WIN:
        out.add(os.path.normcase(os.path.join(HOME, "AppData", "Local", "Temp")))
    return out


def protected_roots():
    roots = []
    if IS_WIN:
        windir = os.environ.get("WINDIR", r"C:\Windows")
        roots += [windir,
                  os.environ.get("ProgramFiles", r"C:\Program Files"),
                  os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                  os.environ.get("ProgramData", r"C:\ProgramData"),
                  os.path.join(HOME, "AppData")]
    else:
        roots += ["/bin", "/boot", "/etc", "/lib", "/lib64", "/proc", "/sbin", "/sys", "/usr", "/var", "/dev"]
    roots.append(APP_DIR)
    return [os.path.normcase(os.path.abspath(r)) for r in roots if r]


def _under(path, root):
    path = os.path.normcase(os.path.abspath(path))
    return path == root or path.startswith(root.rstrip("\\/") + os.sep)


def is_protected(path):
    """True daca aplicatia NU are voie sa stearga/mute acest fisier."""
    tmps = temp_dirs()
    if any(_under(path, t) for t in tmps):
        return False  # Temp e permis chiar daca e in AppData
    return any(_under(path, r) for r in protected_roots())


def connect():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def init_db():
    con = connect()
    con.executescript("""
    CREATE TABLE IF NOT EXISTS files(
        path TEXT PRIMARY KEY, name TEXT, ext TEXT, folder TEXT, size INTEGER,
        mtime REAL, atime REAL, category TEXT, is_dir INTEGER DEFAULT 0,
        hash TEXT, scan_id INTEGER);
    CREATE INDEX IF NOT EXISTS ix_name ON files(name);
    CREATE INDEX IF NOT EXISTS ix_size ON files(size);
    CREATE INDEX IF NOT EXISTS ix_folder ON files(folder);
    CREATE TABLE IF NOT EXISTS log(
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, batch TEXT,
        action TEXT, src TEXT, dst TEXT, size INTEGER, undone INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
    """)
    con.commit()
    con.close()


def default_roots():
    roots = [HOME]
    if IS_WIN:
        import string
        sysdrive = os.environ.get("SystemDrive", "C:").upper()
        for letter in string.ascii_uppercase:
            d = f"{letter}:\\"
            if f"{letter}:" != sysdrive and os.path.exists(d):
                roots.append(d)
    roots += [t for t in temp_dirs() if os.path.isdir(t)]
    return roots


def dir_size(path):
    total, newest = 0, 0.0
    stack = [path]
    while stack:
        p = stack.pop()
        try:
            with os.scandir(p) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            st = e.stat(follow_symlinks=False)
                            total += st.st_size
                            newest = max(newest, st.st_mtime)
                    except OSError:
                        pass
        except OSError:
            pass
    return total, newest


class Scanner:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"running": False, "files": 0, "current": "", "started": 0, "finished": 0, "error": ""}

    def start(self, roots):
        with self.lock:
            if self.state["running"]:
                return False
            self.state.update(running=True, files=0, current="", started=time.time(), finished=0, error="")
        threading.Thread(target=self._run, args=(roots,), daemon=True).start()
        return True

    def _run(self, roots):
        con = connect()
        scan_id = int(time.time())
        batch = []
        prot = protected_roots()
        tmps = temp_dirs()

        def flush():
            con.executemany("""
                INSERT INTO files(path,name,ext,folder,size,mtime,atime,category,is_dir,scan_id)
                VALUES(?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(path) DO UPDATE SET
                  size=excluded.size, atime=excluded.atime, category=excluded.category,
                  is_dir=excluded.is_dir, scan_id=excluded.scan_id,
                  hash=CASE WHEN files.mtime=excluded.mtime AND files.size=excluded.size THEN files.hash ELSE NULL END,
                  mtime=excluded.mtime""", batch)
            con.commit()
            batch.clear()

        try:
            seen_roots = set()
            for root in roots:
                root = os.path.abspath(os.path.expanduser(root))
                if os.path.normcase(root) in seen_roots or not os.path.isdir(root):
                    continue
                seen_roots.add(os.path.normcase(root))
                stack = [root]
                while stack:
                    d = stack.pop()
                    in_temp = any(_under(d, t) for t in tmps)
                    if not in_temp and any(_under(d, r) for r in prot):
                        continue  # nu intram in Windows, Program Files, AppData (Temp e scanat separat)
                    self.state["current"] = d
                    try:
                        it = os.scandir(d)
                    except OSError:
                        continue
                    with it:
                        for e in it:
                            try:
                                if e.is_symlink():
                                    continue
                                if e.is_dir():
                                    low = e.name.lower()
                                    if low in SKIP_DIRS:
                                        continue
                                    is_venv = os.path.exists(os.path.join(e.path, "pyvenv.cfg"))
                                    if low in DEV_CACHE_DIRS or is_venv:
                                        size, newest = dir_size(e.path)
                                        batch.append((e.path, e.name, "", d, size, newest, newest,
                                                      "Cache dezvoltare", 1, scan_id))
                                    else:
                                        stack.append(e.path)
                                elif e.is_file():
                                    st = e.stat()
                                    ext = os.path.splitext(e.name)[1].lower().lstrip(".")
                                    cat = EXT2CAT.get(ext, "Altele")
                                    if e.name.startswith("~$"):
                                        cat = "Temporare"
                                    batch.append((e.path, e.name, ext, d, st.st_size, st.st_mtime,
                                                  st.st_atime, cat, 0, scan_id))
                                    self.state["files"] += 1
                                    if len(batch) >= 2000:
                                        flush()
                            except OSError:
                                pass
            flush()
            # sterge din index ce nu mai exista sub radacinile scanate
            for r in seen_roots:
                con.execute("DELETE FROM files WHERE scan_id<>? AND path LIKE ?",
                            (scan_id, r.rstrip("\\/") + os.sep + "%"))
            con.execute("INSERT OR REPLACE INTO meta VALUES('last_scan', ?)", (str(time.time()),))
            con.execute("INSERT OR REPLACE INTO meta VALUES('roots', ?)", ("|".join(roots),))
            con.commit()
        except Exception as ex:  # noqa
            self.state["error"] = str(ex)
        finally:
            con.close()
            self.state.update(running=False, finished=time.time(), current="")


def human(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024
