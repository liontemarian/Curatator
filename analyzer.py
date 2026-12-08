"""Statistici si sugestii de stergere."""
import hashlib
import os
import time

from core import connect, temp_dirs, is_protected, HOME

DAY = 86400


def stats():
    con = connect()
    total = con.execute("SELECT COUNT(*) n, COALESCE(SUM(size),0) s FROM files").fetchone()
    cats = [dict(r) for r in con.execute(
        "SELECT category, COUNT(*) n, SUM(size) s FROM files GROUP BY category ORDER BY s DESC")]
    biggest = [dict(r) for r in con.execute(
        "SELECT path, name, size, mtime, category FROM files ORDER BY size DESC LIMIT 25")]
    folders = [dict(r) for r in con.execute(
        "SELECT folder, COUNT(*) n, SUM(size) s FROM files GROUP BY folder ORDER BY s DESC LIMIT 15")]
    con.close()
    return {"count": total["n"], "size": total["s"], "categories": cats, "biggest": biggest, "folders": folders}


def _hash(path, full=False):
    h = hashlib.blake2b(digest_size=16)
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        if full or size <= 4 * 1024 * 1024:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        else:  # fisiere mari: inceput + mijloc + sfarsit
            for off in (0, size // 2, size - 1024 * 1024):
                f.seek(off)
                h.update(f.read(1024 * 1024))
    h.update(str(size).encode())
    return h.hexdigest()


def duplicates(con, min_size):
    rows = con.execute("""
        SELECT path, name, folder, size, mtime, hash FROM files
        WHERE is_dir=0 AND size>=? AND size IN (
            SELECT size FROM files WHERE is_dir=0 AND size>=? GROUP BY size HAVING COUNT(*)>1)
        ORDER BY size DESC""", (min_size, min_size)).fetchall()
    groups = {}
    for r in rows:
        h = r["hash"]
        if not h:
            try:
                h = _hash(r["path"])
                con.execute("UPDATE files SET hash=? WHERE path=?", (h, r["path"]))
            except OSError:
                continue
        groups.setdefault(h, []).append(dict(r))
    con.commit()
    out = []
    for h, files in groups.items():
        if len(files) < 2:
            continue
        # pastram originalul: cel mai vechi, preferand fisiere din afara Downloads/Temp
        def score(f):
            low = f["path"].lower()
            penalty = ("download" in low) + ("temp" in low) + (" (1)" in f["name"] or " - copy" in f["name"].lower())
            return (penalty, f["mtime"])
        files.sort(key=score)
        keep = files[0]
        for f in files[1:]:
            out.append({"path": f["path"], "size": f["size"], "mtime": f["mtime"],
                        "reason": f"Duplicat al: {keep['path']}", "risk": "safe"})
    return out


def suggestions(min_dup_mb=1, big_mb=500, old_days=365):
    con = connect()
    now = time.time()
    tmps = temp_dirs()
    groups = {}

    def add(group, item):
        if not is_protected(item["path"]):
            groups.setdefault(group, []).append(item)

    for it in duplicates(con, int(min_dup_mb * 1024 * 1024)):
        add("Duplicate", it)

    for r in con.execute("SELECT path, name, folder, size, mtime, category, ext FROM files WHERE is_dir=0"):
        p, low = r["path"], r["path"].lower()
        age = (now - r["mtime"]) / DAY
        in_temp = any(os.path.normcase(p).startswith(t + os.sep) for t in tmps)
        in_dl = (os.sep + "downloads" + os.sep) in low
        base = {"path": p, "size": r["size"], "mtime": r["mtime"]}
        if in_temp and age > 2:
            add("Fisiere temporare", {**base, "reason": f"In folderul Temp, vechi de {age:.0f} zile", "risk": "safe"})
        elif r["name"].startswith("~$") or r["ext"] in ("tmp", "temp", "dmp"):
            add("Fisiere temporare", {**base, "reason": "Fisier temporar / de recuperare", "risk": "safe"})
        elif r["ext"] in ("crdownload", "part", "partial") and age > 3:
            add("Fisiere temporare", {**base, "reason": "Descarcare neterminata", "risk": "safe"})
        elif r["name"].lower() == "thumbs.db":
            add("Fisiere temporare", {**base, "reason": "Cache de miniaturi Windows", "risk": "safe"})
        elif in_dl and r["category"] == "Instalatoare" and age > 30:
            add("Instalatoare vechi", {**base, "reason": f"Kit de instalare descarcat acum {age:.0f} zile",
                                       "risk": "safe"})
        elif in_dl and r["category"] == "Arhive":
            stem = os.path.splitext(r["name"])[0]
            if os.path.isdir(os.path.join(r["folder"], stem)):
                add("Arhive deja dezarhivate", {**base, "reason": f"Exista deja folderul dezarhivat '{stem}'",
                                                "risk": "safe"})
        if r["size"] >= big_mb * 1024 * 1024 and age > old_days and not in_temp:
            add("Fisiere mari si vechi", {**base, "reason": f"{r['size'] / 1024**3:.1f} GB, neatins de "
                                          f"{age / 365:.1f} ani - verifica inainte", "risk": "review"})

    for r in con.execute("SELECT path, size, mtime FROM files WHERE is_dir=1"):
        age = (now - r["mtime"]) / DAY if r["mtime"] else 9999
        if age > 90 and r["size"] > 50 * 1024 * 1024:
            add("Cache de dezvoltare", {"path": r["path"], "size": r["size"], "mtime": r["mtime"],
                                        "reason": f"Proiect neatins de {age:.0f} zile; se regenereaza "
                                                  "(npm install / pip install / flutter pub get)",
                                        "risk": "review"})
    con.close()
    result = []
    for g, items in groups.items():
        items.sort(key=lambda x: -x["size"])
        result.append({"group": g, "items": items, "total": sum(i["size"] for i in items)})
    result.sort(key=lambda g: -g["total"])
    return result
