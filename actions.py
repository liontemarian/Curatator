"""Stergere (Recycle Bin), mutare, organizare cu previzualizare, undo."""
import os
import shutil
import subprocess
import time
import uuid

from core import connect, is_protected, IS_WIN, HOME, EXT2CAT, APP_DIR

TRASH_FALLBACK = os.path.join(HOME, ".curatator_trash")  # doar pe Linux/macOS (pentru teste)


def _in_index(con, path):
    return con.execute("SELECT 1 FROM files WHERE path=?", (path,)).fetchone() is not None


def _check(con, path):
    if is_protected(path):
        return "Cale protejata (sistem/programe) - refuzat"
    if not _in_index(con, path):
        return "Fisierul nu e in index - scaneaza din nou"
    if not os.path.exists(path):
        return "Fisierul nu mai exista"
    return None


def _recycle_windows(path):
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
                    ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                    ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW(None, FO_DELETE, os.path.abspath(path) + "\0", None,
                         FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI, False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted:
        raise OSError(f"SHFileOperation a returnat {rc}")


def _recycle(path):
    if IS_WIN:
        _recycle_windows(path)
        return "Recycle Bin"
    os.makedirs(TRASH_FALLBACK, exist_ok=True)
    dst = _free_name(os.path.join(TRASH_FALLBACK, os.path.basename(path)))
    shutil.move(path, dst)
    return dst


def delete(paths):
    con = connect()
    batch = "del-" + uuid.uuid4().hex[:8]
    ok, errors, freed = [], [], 0
    for p in dict.fromkeys(paths):  # fara dubluri
        err = _check(con, p)
        if err:
            errors.append({"path": p, "error": err})
            continue
        try:
            size = con.execute("SELECT size FROM files WHERE path=?", (p,)).fetchone()["size"] or 0
            where = _recycle(p)
            con.execute("DELETE FROM files WHERE path=?", (p,))
            con.execute("INSERT INTO log(ts,batch,action,src,dst,size) VALUES(?,?,?,?,?,?)",
                        (time.time(), batch, "delete", p, where, size))
            ok.append(p)
            freed += size
        except Exception as ex:  # noqa
            errors.append({"path": p, "error": str(ex)})
    con.commit()
    con.close()
    return {"ok": ok, "errors": errors, "freed": freed}


def _free_name(dst):
    if not os.path.exists(dst):
        return dst
    root, ext = os.path.splitext(dst)
    i = 1
    while os.path.exists(f"{root} ({i}){ext}"):
        i += 1
    return f"{root} ({i}){ext}"


def _do_moves(con, moves, batch):
    ok, errors = [], []
    for m in moves:
        src, dst = m["src"], m["dst"]
        err = _check(con, src)
        if not err and is_protected(dst):
            err = "Destinatie protejata - refuzat"
        if err:
            errors.append({"path": src, "error": err})
            continue
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            dst = _free_name(dst)
            shutil.move(src, dst)
            con.execute("UPDATE files SET path=?, name=?, folder=? WHERE path=?",
                        (dst, os.path.basename(dst), os.path.dirname(dst), src))
            con.execute("INSERT INTO log(ts,batch,action,src,dst,size) VALUES(?,?,?,?,?,0)",
                        (time.time(), batch, "move", src, dst))
            ok.append({"src": src, "dst": dst})
        except Exception as ex:  # noqa
            errors.append({"path": src, "error": str(ex)})
    con.commit()
    return {"ok": ok, "errors": errors, "batch": batch}


def move(paths, dest):
    dest = os.path.abspath(os.path.expanduser(dest))
    con = connect()
    res = _do_moves(con, [{"src": p, "dst": os.path.join(dest, os.path.basename(p))} for p in paths],
                    "mv-" + uuid.uuid4().hex[:8])
    con.close()
    return res


# ---------- Organizare cu previzualizare ----------
def organize_plan(folder, mode="category"):
    """Nu muta nimic: intoarce lista de mutari propuse + arborele inainte/dupa."""
    folder = os.path.abspath(os.path.expanduser(folder))
    if is_protected(folder):
        return {"error": "Folder protejat"}
    con = connect()
    rows = con.execute("SELECT path, name, size, mtime, category FROM files WHERE folder=? AND is_dir=0",
                       (folder,)).fetchall()
    con.close()
    moves = []
    for r in rows:
        if mode == "year":
            sub = time.strftime("%Y", time.localtime(r["mtime"]))
        elif mode == "year-month":
            sub = os.path.join(time.strftime("%Y", time.localtime(r["mtime"])),
                               time.strftime("%m", time.localtime(r["mtime"])))
        else:
            sub = r["category"] or "Altele"
        dst = os.path.join(folder, sub, r["name"])
        moves.append({"src": r["path"], "dst": dst, "name": r["name"], "size": r["size"], "to": sub})

    def tree(paths):
        t = {}
        for p in paths:
            rel = os.path.relpath(p, folder).split(os.sep)
            node = t
            for part in rel[:-1]:
                node = node.setdefault(part + "/", {})
            node.setdefault("__files__", []).append(rel[-1])
        return t

    before = tree([m["src"] for m in moves])
    after = tree([m["dst"] for m in moves])
    summary = {}
    for m in moves:
        s = summary.setdefault(m["to"], {"n": 0, "size": 0})
        s["n"] += 1
        s["size"] += m["size"]
    return {"folder": folder, "moves": moves, "before": before, "after": after, "summary": summary}


def apply_moves(moves):
    con = connect()
    res = _do_moves(con, moves, "org-" + uuid.uuid4().hex[:8])
    con.close()
    return res


def history(limit=200):
    con = connect()
    rows = [dict(r) for r in con.execute("SELECT * FROM log ORDER BY id DESC LIMIT ?", (limit,))]
    con.close()
    return rows


def undo(batch):
    """Anuleaza un lot de mutari. Stergerile se recupereaza din Recycle Bin."""
    con = connect()
    rows = con.execute("SELECT * FROM log WHERE batch=? AND action='move' AND undone=0 ORDER BY id DESC",
                       (batch,)).fetchall()
    ok, errors = 0, []
    for r in rows:
        try:
            if os.path.exists(r["src"]):
                raise OSError("La locul original exista deja un fisier")
            os.makedirs(os.path.dirname(r["src"]), exist_ok=True)
            shutil.move(r["dst"], r["src"])
            con.execute("UPDATE files SET path=?, name=?, folder=? WHERE path=?",
                        (r["src"], os.path.basename(r["src"]), os.path.dirname(r["src"]), r["dst"]))
            con.execute("UPDATE log SET undone=1 WHERE id=?", (r["id"],))
            ok += 1
            # sterge folderele ramase goale create de organizare
            d = os.path.dirname(r["dst"])
            while d and d != os.path.dirname(r["src"]) and os.path.isdir(d) and not os.listdir(d):
                os.rmdir(d)
                d = os.path.dirname(d)
        except Exception as ex:  # noqa
            errors.append({"path": r["dst"], "error": str(ex)})
    con.commit()
    con.close()
    return {"undone": ok, "errors": errors}


def open_path(path, reveal=False):
    if not os.path.exists(path):
        return {"error": "Nu exista"}
    if IS_WIN:
        if reveal:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            os.startfile(path)  # noqa
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path) if reveal else path])
    return {"ok": True}
