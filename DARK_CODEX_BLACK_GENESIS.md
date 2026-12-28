# DARK CODEX: BLACK GENESIS — Fejlesztési dokumentáció

Dátum: 2026-12-28

A BLACK GENESIS egy új, választható téma és vezérlőfelület a meglévő
DARCK ASCENSION (DARCK NEURAL CORE) rendszerhez. A régi CLASSIC DARK felület
és a meglévő modulok változatlanul működnek. A neurális mag nem változott.

## Biztonsági mentés

A módosítás előtti fájlok másolata:

`data/backups/black_genesis_theme_20261228_051704/`

Tartalma: `app.py`, `core/health.py`, `templates/base.html`,
`templates/overview.html`, `templates/settings.html`, `static/css/tokens.css`,
`static/css/components.css`, `static/js/core.js`, `static/js/ascension-chat.js`.

## Módosított fájlok

- `core/health.py` — valós CPU-terhelés mérés (Windows: `GetSystemTimes`, Linux: `/proc/stat`). Új `cpu_percent` mező a health snapshotban. Ha nem mérhető: `null` → a felület `N/A`-t mutat.
- `app.py` — új, csak olvasható végpont: `GET /api/codex/status`.
- `templates/base.html` — BLACK GENESIS CSS/JS betöltése, téma-váltó gomb a topbarban, modul-URL térkép.
- `templates/overview.html` — BLACK GENESIS szekció: digitális szem, BLACK CORE panel, 9 modulkártya, BLACK GENESIS terminál. Csak `black-genesis` témában látható.
- `templates/settings.html` — DARK CODEX téma választó (CLASSIC DARK / BLACK GENESIS).
- `static/css/black-genesis.css` — új témastílus (színek, üveg panelek, szem-keret, terminál, chat-buborékok, reszponzív és low-power szabályok).
- `static/js/black-genesis.js` — állapotkezelő, digitális szem (Canvas 2D), BLACK CORE metrikák, modulrács, valós naplóterminál, újracsatlakozás.
- `static/js/core.js` — parancspaletta BLACK GENESIS témaváltás.
- `static/js/pages.js` — a Settings téma-választó az új gombokkal is működik.
- `static/js/ascension-chat.js` — `dnc:ai-activity` esemény küldése (processing / success / error / idle), hogy a szem reagáljon a chatre.
- `tests/test_black_genesis.py` — új, fókuszált tesztek (7 db).

## Elkészült funkciók

### Központi digitális szem
- Animált Canvas 2D szem: függőleges fénylő pupilla, szivárványos írisz-szálak, koncentrikus energiagyűrűk, forgó holografikus HUD-ívek, elektromos kisülések, kozmikus részecskék, dinamikus fényudvar, reaktív neurális kapcsolatok.
- A szem a kurzort enyhén követi.
- Állapotok: IDLE, PROCESSING, LEARNING, SUCCESS, ERROR, OFFLINE, UNKNOWN.
- Az állapotot valós adat vezérli:
  - backend nem érhető el → OFFLINE
  - motor failed/degraded vagy modulhiba → ERROR
  - futó scheduler feladat vagy aktív chat-válasz → PROCESSING
  - auto_learn / deep_reader / knowledge_vault PROCESSING → LEARNING
  - chat válasz kész → rövid SUCCESS hullám
  - motor operational → IDLE
  - egyéb → UNKNOWN
- Teljesítmény: DPR max 1.5 (low-power: 1), ~30 fps (low-power: 15 fps), háttérfülön szünetel, csökkentett mozgásnál állókép, low-power módban kevesebb részecske és egyszerűbb szem.

### BLACK CORE panel
- Valós adatok: motor állapota, aktív/futó folyamatok, CPU %, RAM %, uptime, aktív modulok száma, utolsó futás ideje, scheduler futás/hiba szám, utolsó sikeres művelet és utolsó hiba a valós naplóból.
- Hiányzó adat helyén `N/A`.

### Modulok
- 9 valós modul, változatlan belső azonosítókkal:
  BLACK CORE (`neural_core`), SHADOW ARCHIVE (`shadow_memory`),
  CODEX ENGINE (`code_intelligence`), OBSIDIAN SHIELD (`dark_shield`),
  DEEP VOID (`deep_reader`), PHANTOM MATRIX (`simulation_engine`),
  NEURAL EVOLUTION (`auto_learn`), FORBIDDEN VAULT (`knowledge_vault`),
  BLACK BOX (`structured_logger` / system logs).
- Állapotok: OPERATIONAL, PROCESSING, INACTIVE, ERROR, UNKNOWN — a motor valós állapotából képezve.
- Kártya kattintásra részletes panel nyílik, onnan a valós modulnézet megnyitható.
- Ha a backend nem elérhető, a kártyák UNKNOWN állapotot mutatnak (nem hamis működést).

### BLACK GENESIS terminál
- Indítási sorok: INITIALIZING BLACK GENESIS..., CONNECTING TO NEURAL CORE..., LOADING SHADOW ARCHIVE..., ACTIVATING CODEX ENGINE...
- A `SYSTEM STATUS: ONLINE` csak akkor jelenik meg, ha a backend ténylegesen válaszolt. Offline esetén `SYSTEM STATUS: OFFLINE` látható.
- Valós naplók a `/api/engine/logs` végpontról: időbélyeg, szint, forrás, üzenet.
- Szint szerinti szűrés (ALL/INFO/WARNING/ERROR/DEBUG), keresés, automatikus görgetés, frissítés.
- Csak olvasható: nincs shell-hozzáférés és nincs parancsfuttatás.

### Chat
- A meglévő Ascension Chat marad (streamelés, Markdown, kódblokkok, másolás, előzmények, újrapróbálás).
- BLACK GENESIS témában: felhasználói buborék neonlila, AI-buborék sötétkék cián kerettel.
- Chat küldéskor a szem PROCESSING, kész válasznál SUCCESS, hibánál ERROR állapotba vált.

### Témaváltás
- CLASSIC DARK: a régi felület (Deep Violet és a többi korábbi variáns) változatlan.
- BLACK GENESIS: az új felület a főoldalon.
- Váltás: topbar gomb, Settings → DARK CODEX Theme, vagy Ctrl+K parancspaletta.
- A választás `localStorage`-ban marad (`dnc_ui_prefs`), újratöltés után is megmarad.
- A témaváltás nem indítja újra a motort.

### Biztonság
- A `/api/codex/status` csak olvasható, nem tartalmaz API-kulcsot, jelszót vagy tokent.
- A frontend minden szöveget `textContent` / HTML-escape útján jelenít meg.
- A terminál nem futtat parancsot és nem biztosít shellt.
- A meglévő biztonsági és jóváhagyási funkciók érintetlenek.

## Backend integráció

- `GET /api/codex/status` — új, csak olvasható összesített állapot (motor, health CPU/RAM, scheduler, 9 modul, utolsó sikeres művelet, utolsó hiba).
- `GET /api/engine/logs` — valós naplók a terminálhoz (szűrés: `level`, `q`, `limit`).
- `GET /api/engine/status`, `/api/engine/tasks`, `/api/engine/modules` — a meglévő felület továbbra is használja.
- Chat: `/api/chat/*` változatlanul (konverzációk, üzenetküldés, SSE stream, modellek).
- Modulnézet linkek: a meglévő Flask oldalak (`url_for`).

## Tesztek

- `tests/test_black_genesis.py` — 5 teszt (status végpont, 9 modul, főoldal markerek, assetek, biztonság).
- Meglévő tesztek: `tests.test_phase12_mcc_ui`, `tests.test_engine` — mind sikeres.
- `python -m compileall` — nincs szintaxis hiba.
- JS szintaxis: Bun build ellenőrzés — mind a 4 módosított JS fájl hibátlan.
- Böngésző (Chromium, 127.0.0.1:5000):
  - Főoldal BLACK GENESIS témában betölt, a szem IDLE állapotban animál.
  - Valós értékek: CPU %, RAM %, uptime, 9 modul állapota, valós naplósorok.
  - Terminál sorrend és keresés működik, `SYSTEM STATUS: ONLINE` a backend válasza után jelenik meg.
  - Szem reagál: PROCESSING → SUCCESS → IDLE eseményekre.
  - Modulkártya részletes panelt nyit.
  - Témaváltó gomb: CLASSIC DARK ↔ BLACK GENESIS, a választás mentődik.
  - Chat (local / darck-local-hu): üzenet elküldve, AI válasz megjelent, buborékszínek a témában helyesek.
  - Mobil 390×844: nincs vízszintes túlcsordulás, a szem és a modulrács egy oszlopba rendeződik.
  - Konzol: nincs JavaScript hiba.
- Nem ellenőrizve: külső AI provider (OpenAI/OpenRouter) válasz, mert a teszt a helyi offline modellel futott. Képernyőkép nem készült (a böngészőablak nem volt kirajzolva a rögzítéskor); a megjelenést DOM- és stílusértékekkel ellenőriztem.

## Ismert problémák / korlátok

- A csatolt látványterv képfájl nem volt megtalálható a munkaterületen (csak `static/img/1361673.png` és `static/wallpaper.png`), ezért a megjelenés a leírt szín- és elemlistára épül.
- A CPU első lekérdezése `N/A` lehet, mert két minta kell a százalékhoz (a következő frissítésnél megjelenik).
- A low-power módban a szem egyszerűbb (15 fps, kevesebb részecske), ez szándékos.
- A BLACK GENESIS szekciók csak a főoldalon vannak; a többi oldal a témaszíneket és a chat/buborék stílusokat veszi át.

## Indítás

```bash
venv/Scripts/python.exe app.py
```

Majd nyisd meg: http://127.0.0.1:5000/ — a topbaron a CLASSIC DARK / BLACK GENESIS gombbal válthatsz témát.

## Visszaállítás

1. Téma visszaállítása a régi felületre: topbar gomb → CLASSIC DARK, vagy Settings → DARK CODEX Theme → CLASSIC DARK. A motor nem áll le.
2. Teljes kódbeli visszaállítás: másold vissza a fájlokat a
   `data/backups/black_genesis_theme_20261228_051704/` mappából a projekt gyökérébe,
   majd töröld az új fájlokat:
   `static/css/black-genesis.css`, `static/js/black-genesis.js`,
   `tests/test_black_genesis.py`, `DARK_CODEX_BLACK_GENESIS.md`.
3. Adatbázis vagy memória nem lett átírva. A teszt során létrehozott teszt-beszélgetést töröltem.
