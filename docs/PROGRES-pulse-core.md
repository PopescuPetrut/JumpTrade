# PULSE core: ce am făcut cât ai fost plecat

> **Pe scurt:** core-ul de analiză Python e gata și testat. Are 4 comenzi `pulse` care merg pe fixtures și pe date reale, 69 de teste care trec și lint curat. Tot ce generează e acceptat de validatorul lui Mihai. Totul e pe branch-ul `pulse-core`, cu commit-uri **locale**. **N-am dat push.**

---

## 1. Starea branch-ului

```
1e02945 Add diagnosis, A/B comparison, regression check, live follower and CLI
9e4f720 Add window statistics: totals, tails, budgets, phases
3b0dc12 Add uv project and PULSE recording reader
c390556 docs: define PULSE architecture...            ← ultimul commit al lui Mihai
```

| Verificare | Rezultat |
|---|---|
| `uv run pytest` | ✅ 69 passed |
| `uv run ruff check pulse tests` | ✅ All checks passed |
| `docs/validate.py` pe fixtures | ✅ OK |
| `docs/validate.py` pe `analysis.json` **generat de noi** | ✅ OK (schemă + toate pointerii de dovezi se rezolvă) |
| `docs/validate.py results/calib.json` (date reale din observer) | ✅ OK |
| Clonă curată a branch-ului → `uv sync` → teste | ✅ merge fără fișiere locale |
| Tabelul de acceptare din `docs/README.md` | ✅ fiecare rând are test |

**Nu am atins:** `observer/`, `run.sh` și workload-urile (sunt ale lui Mihai), nici `docs/` (în afară de fișierul ăsta). `calibration/` și `results/` sunt tot necommise, pe disc.

---

## 2. Cum rulezi

```bash
git switch pulse-core
uv sync                      # creează .venv din uv.lock (o singură dată)

uv run pytest                # testele
uv run ruff check pulse tests

uv run pulse summary docs/fixtures/blocked --budget 100us
uv run pulse analyze docs/fixtures/runnable
uv run pulse compare docs/fixtures/blocked docs/fixtures/runnable
uv run pulse check   docs/fixtures/blocked docs/fixtures/runnable --metric max_syscall_ns
uv run pulse summary results/calib.json --budget 10us     # date reale
```

`PATH` poate fi **un director de înregistrare** (format PULSE) sau **un fișier de notare** (`results/*.json`, cu cele 7 câmpuri).

**Exit codes:** `0` ok/pass · `1` regresie · `2` inconcludent sau input invalid. Asta face `pulse check` utilizabil în CI.

---

## 3. Arhitectura

```
docs/pulse-v1.schema.json  ← contractul lui Mihai (sursa de adevăr pentru format)
          │
pulse/core/recording.py    citește + validează       (load, Follower)
          │
pulse/core/stats.py        cifre pe o fereastră     (totals, tail, budget, phases)
          │
     ┌────┴─────────────┐
diagnose.py         compare.py
findings + dovezi   A/B + verdict de regresie
     └────┬─────────────┘
pulse/cli.py               comanda `pulse` (strat subțire, zero calcule)
          │
   (următorul pas)  pulse/tui/  ·  pulse/api/ + web/  ·  AI
```

**Regula de aur, din planul lui Mihai:** toate interfețele (CLI, TUI, web, AI) folosesc **aceleași funcții** din `pulse/core`. Nu există a doua implementare de statistici, deci TUI-ul și web-ul nu pot da cifre diferite.

---

## 4. Ce face fiecare modul

### 4.1 `recording.py`: cititorul
- `load(path)` citește un director sau un fișier de notare și întoarce un `Recording` cu `samples`, `events`, `metadata` și `issues`.
- **`Follower`** (nou): urmărește o înregistrare **în timp ce observer-ul o scrie**. Fiecare `poll()` citește doar liniile noi și complete. Când `metadata.status` trece din `recording` în `complete`, aplică verificările de final. `load()` e doar un `poll()`, deci **replay și live folosesc exact același cod**, cum cere planul.
- **Verificări fatale** (eroare cu fișier:linie): schema, suma histogramei = `syscall_count`, sample-uri fără găuri, faze = durată, breakdown-ul pe syscall consistent, ID-uri de eveniment unice, PID-uri amestecate.
- **Dezvăluiri** (`issues`, afișate lângă cifre, nu fatale): captură live/parțială, `unmatched_exits`, `start_failures`, evenimente pierdute sau nereconciliate.

### 4.2 `stats.py`: cifrele
Ideea centrală e **exact vs. interval**:

| Sursă | Acoperă | Precizie |
|---|---|---|
| Histograma (5 căsuțe sau `duration_bins`) | toate apelurile | doar intervalul |
| Evenimente (≥ prag, fără pierderi) | doar apelurile lente | durată exactă |

- `window(rec, first, stop)`: interval de sample-uri. Un apel aparține sample-ului în care **s-a terminat**.
- `totals()`: apeluri, erori, histogramă, rata/s (suma apelurilor / timp total), breakdown pe syscall, scheduler.
- `tail(win, 0.99)`: rangul `ceil(p·N)`. Exact dacă rangul cade printre evenimente, altfel căsuța care îl conține. Flag „poorly sampled” când `N·(1−p) < 1`.
- `budget(win, B)`: încălcare = **strict** > B. Exact (număr + exces) cu evenimente fără pierderi, altfel limite min–max.
- `phase_totals()` + `dominant()`: running / blocked / runnable / unknown, iar faza dominantă e cea de peste 50%.

### 4.3 `diagnose.py`: findings deterministe *(partea „deterministă” pe care o voiai)*
Produce un obiect `analysis` exact în formatul din schemă. **Fiecare finding citează pointeri JSON** către cifrele pe care se bazează (de exemplu `/events/0/phases/blocked_ns`).

| Regulă | Când apare | Severitate |
|---|---|---|
| Fază dominantă pe un apel lent | blocked / runnable / running > 50% | warning (running: info) |
| Faze amestecate | nicio fază > 50% | info |
| Apel lent fără faze | eveniment fără `phases` | info, „nu putem spune de ce” |
| Evenimente pierdute | `dropped_events > 0` | warning |
| Start failures | map-ul de intrări plin | warning |
| Unmatched exits | apeluri deja în curs la atașare | info |
| Mostly waiting | > 50% din apeluri ≥ 1 ms | info |
| Syscall storm | > 50k/s și > 90% sub 10 µs | info, sugerează batching |
| Multe erori | > 30% eșuate (ex. EAGAIN) | info |
| Contenție CPU | runnable > 20% din timp | warning |

Pragurile sunt **constante cu nume**, la începutul fișierului, ca să le putem cita în raport. Sub 100 de apeluri nu raportăm procente, ci doar o limitare.

**Rezultat pe fixtures:** aceleași titluri, aceeași severitate, **aceleași dovezi și aceleași alternative** ca `analysis.json`-urile scrise de Mihai de mână.

### 4.4 `compare.py`: A/B și regresii
Două întrebări diferite, ținute separat intenționat:
- **`compare(a, b)`**, explorator: toate metricile disponibile pe cel puțin o parte, cu delta %, **fără verdict**. Arată și ce controale diferă între rulări.
- **`check(baseline, candidate, metric, limit)`**, verdict: `pass` / `fail` / `inconclusive`, cu motive. **Inconcludent** dacă: < 3 rulări pe parte, captură necompletă, controale diferite sau lipsă (`input_id`, `launch_delay_ns`, kernel...), revision diferit pe aceeași parte, evenimente pierdute (la metricile care le folosesc), metrică doar ca interval, sau baseline zero.

Metrici disponibile: `calls`, `calls_per_s`, `calls_per_message`, `errors`, `max_syscall_ns`, `p99_syscall_ns`, `cpu_ns`, `blocked_ns`, `runnable_ns`, `context_switches`.

**Pe fixtures:** mediane 12 ms vs 12 ms, delta 0%, `inconclusive` (o singură rulare pe parte) ✓, exact ca `comparison.json`.

### 4.5 `cli.py`: comanda `pulse`
Strat subțire, care doar formatează ce calculează core-ul. Acceptă durate ca `100us`, `12ms`, `1.5s` sau ns, și ferestre cu `--from N --to M`.

---

## 5. Bug-uri prinse de teste (și reparate)

1. **Virgulă mobilă la limita de regresie.** `100 × (11/10 − 1)` = `10.000000000000009` în float. O creștere de **exact** 10% ar fi ieșit „fail”, deși regula zice „strict peste limită”. Am trecut comparația pe **fracții exacte** (`Fraction`) și am adăugat teste pentru exact 10% (pass) și 10,00001% (fail).
2. **Un control lipsă la o singură rulare nu era detectat.** Dacă `threshold_ns` exista la o rulare și lipsea la alta, nu se raporta nicio diferență. Acum absența contează ca valoare.
3. **Paritate cu validatorul lui Mihai.** Cititorul nu verifica breakdown-ul pe syscall și PID-urile amestecate în fișierele de notare. Le-am adăugat.

---

## 6. Date reale: `results/calib.json`
Programul de calibrare, rulat de tine cu observer-ul:

```
Calls     737,286        Errors 66,000 (9.0%)     Unmatched 1
<10us 725,873 · <100us 6,726 · <1ms 3,301 · <10ms 1,320 · >=10ms 66
p50/p95 = [0, 10us)   p99 = [10us, 100us)   p99.9 = [1ms, 10ms)
Budget 10us: between 4,687 and 11,413 calls over (histogram bounds only)
```

E un fișier de notare, fără evenimente, deci totul e **interval**, nu valoare exactă. Exact ce trebuie să arate. Bugetul de 10 µs dă un interval, pentru că un apel din căsuța `[10us, 100us)` ar putea dura fix 10 µs, care **respectă** bugetul.

---

## 7. Ce rămâne și ce propun

| Prioritate | Ce | Cine |
|---|---|---|
| 1 | ~~TUI cu Textual~~ ✅ făcut, vezi secțiunea 8 | tu (B) |
| 2 | **Push `pulse-core`** + PR spre `main` sau merge, după ce te uiți tu | tu |
| 3 | Prima înregistrare reală de la Mihai în `results/recordings/<run_id>/`, rulată prin `pulse summary` și `pulse analyze` | amândoi |
| 4 | Tabele pentru `REPORT.md` din cele 18 rulări (pot face un `pulse report`) | B |
| 5 | Web (FastAPI + React + ECharts) și AI, doar dacă rămâne timp | B |

**De discutat cu Mihai:**
- `calibration/` (programul cu syscall-uri cunoscute și `check.py`) i-ar fi util pentru TODO-urile lui: e exact testul „known failed syscall, histogram sum” din planul lui. Îl punem într-un commit pe branch-ul lui?
- `market-data/updates.txt` are doar 100 de linii, iar consumer-ul se termină înainte să se atașeze observer-ul. Planul lui tratează asta (lansare cu țintă oprită + `--wait-exec`).

---

## 8. TUI-ul (Textual): adăugat după

```bash
uv run pulse replay docs/fixtures/blocked --compare docs/fixtures/runnable
uv run pulse replay results/calib.json            # fișier de notare: fără timp și fără evenimente
uv run pulse live   results/recordings/<run_id>   # urmărește o înregistrare în timp ce e scrisă
```

| Tastă | Ce face |
|---|---|
| `space` | replay: play/pauză (de la capăt dacă ești la final). Live: îngheață vizualizarea, **colectarea continuă** |
| `←` `→` | un sample înapoi/înainte (`shift`: 10) · `home` / `end` |
| `n` `p` | următorul/precedentul **incident** (apel peste buget), cu seek până la el |
| `enter` | detaliile apelului: faze, finding, cauze posibile, experiment, **dovezi rezolvate** |
| `b` | schimbă bugetul (ex. `12ms`); incidentele se recalculează |
| `d` | comparație A/B cu altă înregistrare (`--compare` sau o cale introdusă) |
| `?` / `q` | ajutor / ieșire |

**Ce arată ecranul:**
- **status:** run, capture, live/pauză, sample, timp, buget
- **intervalul curent:** histograma sample-ului
- **„up to this point”:** totaluri, p50–p99.9, buget, scheduler
- **sparkline:** apeluri/s pe sample
- **tabel:** incidente
- **note:** issues + ce **lipsește** (scheduler, breakdown, evenimente)

**Structură:** `pulse/tui/model.py` conține regulile de navigare, fără Textual, testate separat. `pulse/tui/app.py` conține doar afișarea, iar toate cifrele vin din `pulse/core`.

**Testat headless** cu pilotul Textual: toate tastele, buget invalid, live cu pauză și reluare, flux live corupt (aplicația nu cade, afișează nota), fișier de notare la 80×24 și la 200×60. Suita completă are **82 de teste**, rulată de 5 ori la rând fără erori.

---

## 9. Concepte de știut la prezentare

- **De ce „exact vs. interval”?** Histograma acoperă tot, dar e grosieră. Evenimentele sunt exacte, dar doar pentru apelurile lente. Nu prezentăm niciodată un interval ca valoare exactă.
- **De ce p99 vine din evenimente?** Dacă salvăm *toate* apelurile ≥ prag, ele sunt exact cele mai lente M apeluri. Rangul p99 cade printre ele, deci îl știm exact.
- **De ce „inconclusive” la o singură rulare?** O singură rulare poate fi zgomot. Verdictul cere ≥ 3 repetări și aceleași condiții.
- **De ce findings cu pointeri?** Orice concluzie trimite la cifra exactă pe care se bazează. Mai târziu, AI-ul va primi aceste findings, **nu** date brute, iar ce spune va fi verificabil.
