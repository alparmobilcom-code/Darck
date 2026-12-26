# DARCK ASCENSION — Adatbázis inicializálási jegyzetek (magyar)

A DARCK ASCENSION motor SQLite-adatbázisokat használ a `data/` mappa alatt a modulok állapotának tárolására. Minden adatbázist auto-start-ol a modul első indításakor.

## Adatbázis elérési utak

| Modul | Adatbázis fájl | Cél |
|-------|---------------|-----|
| Dark Shield | `data/dark_shield.db` | Biztonsági szabályok és védőfal állapot |
| Dark Evolution | `data/dark_evolution.db` | Önfejlesztési javaslatok és előzmények |
| Oracle Engine | `data/oracle_engine.db` | Kognitív döntések |
| Simulation Engine | `data/simulation_engine.db` | Szenáriók, eredmények, futások, jelentések |
| Multi-Model Intelligence | `data/multi_model_intelligence.db` | Modell használat és útválasztási rekordok |
| Cognitive Architect | `data/cognitive_architect.db` | Kognitív architektúra állapota |
| Continuous Evaluation | `data/continuous_evaluation.db` | Értékelési eredmények |
| Dark Autonomy | `data/dark_autonomy.db` | Ghost agent munkafolyamatok |
| Dark Dev Studio | `data/dark_dev_studio.db` | Kód javaslatok és jelentések |
| Dark Digital Twin | `data/dark_digital_twin.db` | Digitális ikon állapota |
| Dark Omniscience | `data/dark_omniscience.db` | Webes felvételek |
| Dark Personality Core | `data/dark_personality_core.db` | Személyiség állapota |
| Dark Reality Engine | `data/dark_reality_engine.db` | Valósulásmotor állapota |
| Dark Voice & Vision | `data/vision_intelligence.db` | Látóképességi állapota |
| Ghost Agent | `data/ghost_agent/` | Ügynök feladatok dokumentumai |
| Knowledge Vault | (fájl alapú) | Tudásarchívum |
| Shadow Memory | (fájl alapú) | Memória nyomaik |
| Auto Learn | (fájl alapú) | Tanulási ütemtervek |
| Deep Reader | (fájl alapú) | Kinyert dokumentumok |
| Code Intelligence | (fájl alapú) | Statikus elemzési eredmények |
| Web Hunter | (fájl alapú) | Forrásfigyelő lista |

## Inicializálás

Az adatbázisok lazán inicializálódnak — a modul első indításakor automatikusan létrehozja az SQLite fájlt és a séma szerkezetét. Nincs manuális `CREATE TABLE` lépés szükséges.

Az összes modul állapotának törléséhez állítsd le a szervert (`stop_hu.bat`), töröld a `.db` fájlokat a `data/` mappa alól, majd indítsd újra a szervert (`start_hu.bat`).

## Biztonsági állapot fájl

Ne committedd, ne bármakedd a `data/dark_shield.db` fájlt — ez biztonsági állapotot tartalmaz, amely minden telepítésnél helyi kell legyen.
