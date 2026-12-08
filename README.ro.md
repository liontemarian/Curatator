# Curățător

Aplicație locală pentru curățarea și organizarea fișierelor, cu asistent AI pentru căutare (Ollama).
Nu are dependențe: îți trebuie doar Python 3.9+.

## Pornire
1. Dezarhivează folderul oriunde (ex. `C:\Tools\curatator`).
2. Dublu-click pe `Porneste.bat` (sau `python app.py`). Se deschide http://127.0.0.1:8765
3. Tab **Prezentare** → verifică folderele → **Scanează**.

## Pentru căutarea cu AI
```
ollama pull qwen2.5:7b      (merge bine pe RTX 4060; alternativ llama3.1:8b)
```
Ollama trebuie să ruleze în fundal. Fără Ollama merge butonul „Caută fără AI”.

## Ce face
- **Sugestii de ștergere**: duplicate (verificate prin amprentă de conținut), fișiere din Temp,
  instalatoare vechi din Downloads, arhive deja dezarhivate, fișiere mari și neatinse,
  `node_modules` / `venv` / `.dart_tool` din proiecte vechi.
- **Ștergere** doar cu confirmare, în **Recycle Bin** (recuperabil).
- **Mutare** fișiere și **Organizare** folder (pe tipuri / ani / luni) cu previzualizare înainte → după.
- **Istoric + Undo** pentru mutări.

## Tab-ul Sistem (Windows, Program Files, ProgramData, AppData)
- Golește doar locații cunoscute ca sigure: Temp (doar ce e mai vechi de 24h), Windows Update descărcat,
  crash dumps, rapoarte de erori, cache Chrome/Edge/Firefox/Discord/Teams/Spotify, shadere NVIDIA,
  cache pip/npm/Gradle. Ștergerea aici e definitivă; fișierele în uz sunt sărite.
- Elementele „admin” cer `Porneste_Admin.bat`.
- Recycle Bin, Disk Cleanup din Windows (pentru Windows.old), programe instalate ordonate după mărime
  cu dezinstalare, și o listă cu ce ocupă loc în AppData/ProgramData (doar informativ).

## Siguranță
- Nu atinge niciodată `C:\Windows`, `Program Files`, `ProgramData`, `AppData` (cu excepția Temp)
  și nici fișiere care nu au fost scanate.
- Serverul ascultă doar pe 127.0.0.1 și cere un token generat la fiecare pornire.
- Indexul e în `index.db` lângă aplicație; îl poți șterge oricând.
