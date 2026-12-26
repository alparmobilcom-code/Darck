# DARCK ASCENSION — README (magyar)

## Mi az a DARCK ASCENSION?

A DARCK ASCENSION egy moduláris AI platform, amelyet egy központi motor-orchestrátorra (NeuralCoreEngine, 02. fázis) építve készítettek. A modul életciklus-kezelést, a feladatütemezést, az eseménybuszt, az állapotfigyelést, a strukturált naplózást és a graciós leállítást végzi — nehéz függőségek (például psutil) nélkül.

## Projektstruktúra

```
C:\Darck_neural_core\
├── app.py                      Flask alkalmazás és belépési pont
├── config/engine.json          Motorbeállítások (app_name, host, port, ...)
├── .env.example                Környezeti változó sablon (másolás .env-re)
├── .env.hu.example             Magyar környezeti változó sablon
├── requirements.txt            Python függőségek
├── install.bat                 Windows telepítés: venv + függőségek + .env
├── install_hu.bat              Windows telepítés (magyar kiírásokkal)
├── start.bat                   Windows indítás: venv aktiválás + app.py futtatása
├── start_hu.bat                Windows indítás (magyar kiírásokkal)
├── stop.bat                    Windows leállítás: szerver leállítása a 5000-es porton
├── stop_hu.bat                 Windows leállítás (magyar kiírásokkal)
├── DB_INIT.md                  Adatbázis inicializálási jegyzetek
├── DB_INIT_HU.md               Adatbázis inicializálási jegyzetek (magyar)
├── core/                       02. fázis motor (config, engine, registry, ...)
├── core/hu_formatter.py        Magyar jelentés/állapot-formázó
├── static/                     CSS, JS, képek
├── templates/                  Jinja2 HTML nézetek
├── tests/                      Egyetestek
├── data/                       SQLite-adatbázisok (gitignore-al kizárva)
├── logs/                       Struktúrált JSONL naplók (gitignore-al kizárva)
└── .gitignore                  Git-kizárási szabályok
```

## Gyorsindítás (Windows 10/11)

1. **Telepítés:**
   ```
   install_hu.bat
   ```

2. **Indítás:**
   ```
   start_hu.bat
   ```
   Nyisd meg a böngészőben: http://127.0.0.1:5000

3. **Leállítás:**
   ```
   stop_hu.bat
   ```

## Beállítások

Szerkessd a `.env` fájlt (ami `.env.example` vagy `.env.hu.example`-ből jön létre):
- `DNC_HOST` / `DNC_PORT` — Címezési cím
- `DNC_MAX_WORKERS` — Ütemező feldolgozók (4 GB RAM-hez ajánlott: 2)
- `DNC_LOW_MEM_MB` — Alacsony-memória figyelmeztetési küszöb
- `DNC_DISABLED_MODULES` — Kikapcsolandó modulok vessővel elválasztva

## Alacsony-memória mód

A felület tartalmaz egy alacsony-energy módot (felső sáv "Balanced" gomb), amely kikapcsolja az üvegláthatóságot, az ambient hálókat, a világulást és a nagy canvas mozgást 4 GB RAM-os gépeken. A motor stdlib-csak állapotfigyelést használ (ctypes Windowson), nincs `psutil` függősége.

## Modulok

Az összes modult egyedileg regisztrálják — a megvalósított modulok futnak, a tervezett/nem megvalósított modulok UNAVAILABLE-ként vannak megjelölve. A Neural Core nézet (`/neural-core`) segítségével elindíthatod, leállíthatod, újraindíthatod, engedélyezheted vagy tiltasz egyes modulokat az élő API-n keresztül (`/api/engine/modules/<name>/*`).

## Tesztelés

```
python -m unittest discover -s tests -p "test_*.py"
```

## Licenc

Belső projekt — DARCK ASCENSION.
