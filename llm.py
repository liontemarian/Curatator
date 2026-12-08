"""Cautare in index + asistent LLM local (Ollama)."""
import json
import os
import time
import unicodedata
import urllib.request

from core import connect, CATEGORIES, human

OLLAMA = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")


def _strip(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower()


def _post(path, payload, timeout=180):
    req = urllib.request.Request(OLLAMA + path, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def models():
    try:
        with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=3) as r:
            return [m["name"] for m in json.loads(r.read()).get("models", [])]
    except Exception:  # noqa
        return []


def search(f):
    """f: dict cu filtre (vezi FILTER_SPEC). Intoarce lista de fisiere ordonata dupa relevanta."""
    where, args = ["1=1"], []
    exts = [e.lower().lstrip(".") for e in f.get("extensions") or [] if e]
    if exts:
        where.append("ext IN (%s)" % ",".join("?" * len(exts)))
        args += exts
    cats = [c for c in f.get("categories") or [] if c]
    if cats:
        where.append("category IN (%s)" % ",".join("?" * len(cats)))
        args += cats
    if f.get("folder_contains"):
        where.append("folder LIKE ?")
        args.append(f"%{f['folder_contains']}%")
    if f.get("min_size_mb"):
        where.append("size >= ?")
        args.append(float(f["min_size_mb"]) * 1024 * 1024)
    if f.get("max_size_mb"):
        where.append("size <= ?")
        args.append(float(f["max_size_mb"]) * 1024 * 1024)
    for key, op in (("modified_after", ">="), ("modified_before", "<=")):
        if f.get(key):
            try:
                where.append(f"mtime {op} ?")
                args.append(time.mktime(time.strptime(f[key][:10], "%Y-%m-%d")))
            except ValueError:
                pass
    kws = [_strip(k) for k in f.get("keywords") or [] if k and len(k) > 1]
    con = connect()
    con.create_function("strip", 1, lambda s: _strip(s or ""))
    if kws:
        where.append("(" + " OR ".join(["strip(path) LIKE ?"] * len(kws)) + ")")
        args += [f"%{k}%" for k in kws]
    sql = f"SELECT path,name,folder,size,mtime,category FROM files WHERE {' AND '.join(where)} LIMIT 5000"
    rows = [dict(r) for r in con.execute(sql, args)]
    con.close()

    sort = f.get("sort") or "relevance"
    if kws:
        for r in rows:
            n = _strip(r["name"])
            r["score"] = sum(3 if k in n else 1 for k in kws if k in _strip(r["path"]))
    if sort == "largest":
        rows.sort(key=lambda r: -r["size"])
    elif sort == "oldest":
        rows.sort(key=lambda r: r["mtime"])
    elif sort == "recent" or not kws:
        rows.sort(key=lambda r: -r["mtime"])
    else:
        rows.sort(key=lambda r: (-r.get("score", 0), -r["mtime"]))
    limit = max(1, min(int(f.get("limit") or 30), 200))
    return rows[:limit], len(rows)


FILTER_SPEC = """Raspunde DOAR cu un obiect JSON cu cheile:
{"keywords": [cuvinte din numele/calea fisierului, include sinonime si variante RO+EN, fara diacritice, ex. pentru "factura" -> ["factura","facturi","invoice"]],
 "extensions": [ex. "pdf","docx"; gol daca nu conteaza],
 "categories": [din: %s; gol daca nu conteaza],
 "folder_contains": "text din calea folderului sau null (ex. "Downloads", "Desktop")",
 "min_size_mb": numar sau null, "max_size_mb": numar sau null,
 "modified_after": "YYYY-MM-DD" sau null, "modified_before": "YYYY-MM-DD" sau null,
 "sort": "relevance" | "recent" | "largest" | "oldest",
 "limit": numar (implicit 30)}
Nu pune cuvinte generice ca "fisier", "document", "poza" in keywords; foloseste categoriile pentru ele.""" % (
    ", ".join(list(CATEGORIES) + ["Altele", "Cache dezvoltare"]))


def chat(message, model, history=None):
    history = history or []
    today = time.strftime("%Y-%m-%d")
    sys1 = (f"Esti un motor care transforma cereri de cautare de fisiere in filtre. Data de azi: {today}. "
            "Utilizatorul foloseste Windows si scrie in romana. " + FILTER_SPEC)
    ctx = "\n".join(f"{h['role']}: {h['content']}" for h in history[-6:])
    prompt = (f"Conversatia anterioara:\n{ctx}\n\n" if ctx else "") + f"Cererea curenta: {message}"
    try:
        r = _post("/api/chat", {"model": model, "stream": False, "format": "json",
                                "options": {"temperature": 0},
                                "messages": [{"role": "system", "content": sys1},
                                             {"role": "user", "content": prompt}]})
        filters = json.loads(r["message"]["content"])
    except Exception as ex:  # noqa
        return {"error": f"Nu pot vorbi cu Ollama ({ex}). Porneste Ollama si verifica modelul '{model}'."}

    files, total = search(filters)
    if not files and filters.get("keywords") and (filters.get("extensions") or filters.get("categories")):
        relaxed = dict(filters, extensions=[], categories=[])
        files, total = search(relaxed)

    listing = "\n".join(
        f"{i + 1}. {f['name']} | {f['folder']} | {human(f['size'])} | "
        f"{time.strftime('%Y-%m-%d', time.localtime(f['mtime']))}" for i, f in enumerate(files[:25]))
    sys2 = ("Esti un asistent care ajuta utilizatorul sa-si gaseasca fisierele pe calculator. "
            "Raspunde scurt, in romana. Bazeaza-te DOAR pe lista de rezultate primita; nu inventa fisiere. "
            "Indica cele mai probabile 1-3 fisiere (cu numarul din lista) si de ce. "
            "Daca lista e goala, sugereaza alta formulare.")
    msgs = [{"role": "system", "content": sys2}] + history[-6:] + [
        {"role": "user", "content": f"{message}\n\nRezultate gasite ({total} total, primele {len(files[:25])}):\n"
                                    f"{listing or '(niciun rezultat)'}"}]
    try:
        answer = _post("/api/chat", {"model": model, "stream": False, "messages": msgs,
                                     "options": {"temperature": 0.3}})["message"]["content"]
    except Exception as ex:  # noqa
        answer = f"(Nu am putut genera raspunsul: {ex})"
    return {"answer": answer, "filters": filters, "files": files, "total": total}
