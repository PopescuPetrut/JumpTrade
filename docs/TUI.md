# PULSE TUI: documentație completă

> Interfața de terminal pentru observer: **`pulse replay`** (o înregistrare salvată) și **`pulse live`** (o înregistrare în curs de scriere). Documentul descrie exact ce face codul de pe branch-ul `pulse-core` (commit `b843871`), ce date îi trebuie de la collector și cum poate fi folosit într-un demo.

**Cuprins:** [1. Pornire](#1-pornire) · [2. Ecranul](#2-ecranul) · [3. Taste](#3-taste) · [4. Reguli de funcționare](#4-reguli-de-funcționare) · [5. Ferestrele de dialog](#5-ferestrele-de-dialog) · [6. Ce date îi trebuie: perspectiva collectorului](#6-ce-date-îi-trebuie-perspectiva-collectorului) · [7. Cazuri speciale](#7-cazuri-speciale) · [8. Cod și teste](#8-cod-și-teste) · [9. Limitări cunoscute](#9-limitări-cunoscute-și-îmbunătățiri-propuse) · [10. Demo](#10-scenarii-de-demo) · [11. Probleme frecvente](#11-probleme-frecvente)

---

## 1. Pornire

```bash
uv sync                                    # o singură dată

uv run pulse replay PATH [--budget 100us] [--compare OTHER]
uv run pulse live   DIR  [--budget 100us] [--compare OTHER]
```

| Argument | Înseamnă |
|---|---|
| `PATH` | un **director de înregistrare** (`metadata.json`, `samples.jsonl`, opțional `events.jsonl`) **sau** un **fișier de notare** (`results/*.json`, cele 7 câmpuri din temă) |
| `DIR` | doar director de înregistrare; `live` refuză fișierele de notare |
| `--budget` | bugetul de latență inițial. Acceptă `100us`, `12ms`, `1.5s` sau nanosecunde. **Implicit:** `threshold_ns` din metadata, altfel 100 µs |
| `--compare` | a doua înregistrare, deschisă direct de tasta `d` |

Exemple care merg acum:
```bash
uv run pulse replay docs/fixtures/blocked --compare docs/fixtures/runnable
uv run pulse replay docs/fixtures/runnable
uv run pulse replay results/calib.json     # date reale; fișierul e necommis, doar pe disc
```

Ieșire: `q`. Dacă înregistrarea e invalidă, programul nu pornește UI-ul. Afișează eroarea cu fișierul și linia (`pulse: .../samples.jsonl:3: ...`) și iese cu codul 2.

---

## 2. Ecranul

```
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ PULSE  demo-blocked  synthetic/none/other pid 4201  complete · launch          ← 1  │
│ ⏸ paused   sample 2/2   t = 1.05s of 1.05s   budget 100us                            │
├──────────────────────────────────────┬───────────────────────────────────────────────┤
│ This interval  1s – 1.05s      ← 2   │ Incidents: calls over 100us  1 shown of 1 ← 5 │
│ calls 2   errors 0                   │ #  exit at  syscall  duration  over by mostly │
│   <10us         1 ████████████       │ 1  1.007s   fsync    12ms      11.9ms  blocked│
│  <100us         0                    │                                               │
│    <1ms         0                    │                                               │
│   <10ms         0                    │                                               │
│  >=10ms         1 ████████████       │                                               │
│                                      │                                               │
│ Up to this point               ← 3   │                                               │
│ calls 5  5/s                         │                                               │
│ errors 0 (0.0%)                      │                                               │
│ p50 = (1.024us, 2.048us]             │                                               │
│ p95 = 12ms (poorly sampled)          │                                               │
│ p99 = 12ms (poorly sampled)          │                                               │
│ p99.9 = 12ms (poorly sampled)        │                                               │
│ over budget: 1/5 (20.00%), excess 11.9ms                                             │
│ cpu 1.0385s  blocked 11ms  runnable 500us                                            │
│ calls/s per sample             ← 4   │                                               │
│ ▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁████████       │                                               │
├──────────────────────────────────────┴───────────────────────────────────────────────┤
│ ! note și ce lipsește                                                          ← 6  │
│ space Play/Pause  n Next incident  p Prev incident  b Budget  d Compare  ? Help  q   │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

### ① Bara de status (2 rânduri)
**Rândul 1, identitatea:** `run_id`, `workload/ipc/role`, `pid`, apoi starea capturii, colorată (**complete** verde, **recording** cyan, **partial** galben, **failed** roșu) și tipul (`launch` = lansat sub observare, `attach` = atașat la un proces care rula deja). La un fișier de notare apare: `grading file · no timing or events`.

**Rândul 2, unde ești:**

| Indicator | Când |
|---|---|
| `⏸ paused` / `▶ PLAYING` | replay oprit / replay în derulare |
| `● LIVE` | live, vederea urmează ultimul sample |
| `⏸ VIEW PAUSED (collection continues)` | live, ai apăsat `space`: ecranul e înghețat, citirea continuă |
| `■ CAPTURE FINISHED (browse with arrows, n/p)` | live, iar înregistrarea s-a terminat între timp |
| `■ stopped following` | live, iar fluxul a devenit invalid (vezi zona ⑥) |
| `waiting for the first sample` | live, încă nu există niciun sample |
| `sample 2/2` | sample-ul de sub cursor / câte există |
| `t = 1.05s of 1.05s` | sfârșitul sample-ului curent / durata totală (doar cu timp; lipsește la fișiere de notare) |
| `+3 newer sample(s)` | există sample-uri după cursor (pauză live sau seek înapoi) |
| `budget 100us` | bugetul curent (magenta) |

### ② „This interval”: doar sample-ul de sub cursor
Intervalul de timp, apelurile, erorile și **histograma cu cele 5 căsuțe** a acelui sample, cu bare proporționale. E răspunsul la întrebarea „ce s-a întâmplat în secunda asta?”.

### ③ „Up to this point”: tot ce s-a înregistrat până la cursor (inclusiv)
- `calls N  X/s`: rata = total apeluri / timp observat
- `errors N (x%)`
- **p50 / p95 / p99 / p99.9**:
  - **bold** = valoare **exactă**, care vine din evenimente
  - normal = **interval**, care vine din histogramă: `[10us, 100us)` înseamnă „undeva între”
  - `(poorly sampled)` = prea puține apeluri ca percentila să spună ceva (`N·(1−p) < 1`)
- `over budget: 1/5 (20.00%), excess 11.9ms`: încălcări exacte. Sau `over budget: 4,687–11,413 of 737,286 (bounds)` când știm doar limitele.
- `cpu … blocked … runnable …`: doar dacă fiecare sample are date de scheduler
- În live, titlul are eticheta **`provisional`**: cifrele se pot schimba până la final.

### ④ Sparkline „calls/s per sample”
Un grafic mic cu rata de apeluri pentru fiecare sample, de la început până la cursor. La fișierele de notare (fără timp) arată numărul brut de apeluri pe sample.

### ⑤ Tabelul de incidente
**Incident = apel înregistrat individual (din `events.jsonl`) care a durat strict mai mult decât bugetul.** Apar doar cele terminate până la cursor. Titlul spune `N shown of M recorded`.

| Coloană | Conținut |
|---|---|
| `#` | ID-ul evenimentului |
| `exit at` | când s-a terminat apelul, față de începutul înregistrării |
| `syscall` | numele |
| `duration` | durata exactă |
| `over by` | cu cât a depășit bugetul |
| `mostly` | faza dominantă (> 50% din durată): **running** verde, **blocked** roșu, **runnable** galben, **unknown** gri; `mixed` dacă nicio fază nu trece de jumătate; `no phases` dacă nu există date de faze |

La fișierele de notare titlul spune `no event detail in a grading file`, iar tabelul rămâne gol.

### ⑥ Note (galben, maximum 6 rânduri)
Tot ce trebuie știut ca să nu interpretezi greșit cifrele:
- problemele detectate de cititor: captură parțială/live/eșuată, `unmatched exit(s)`, `start failure(s)`, evenimente pierdute sau nereconciliate
- **`Unavailable: …`**: ce **nu** a fost măsurat: `scheduler phases`, `per-syscall breakdown`, `fine histogram`, `slow-call events`, `exact tail (events incomplete)`
- `Stopped following: <eroare>`, dacă fluxul live s-a stricat

### Footer
Tastele principale. `^p palette` vine din Textual (paleta de comenzi) și nu face parte din aplicația noastră.

---

## 3. Taste

| Tastă | Replay | Live |
|---|---|---|
| `space` | play/pauză; la final, pornește **de la primul sample** | îngheață/reia vederea; la reluare sare la cel mai nou sample. **Colectarea nu se oprește niciodată** |
| `←` / `→` | un sample înapoi/înainte (pune pe pauză) | la fel; oprește urmărirea automată |
| `shift+←` / `shift+→` | 10 sample-uri | la fel |
| `home` / `end` | primul / ultimul sample | la fel |
| `n` / `p` | următorul / precedentul incident, cu seek până la el | la fel |
| `enter` | detaliile incidentului selectat | la fel |
| `b` | schimbă bugetul | la fel |
| `d` | comparație A/B | la fel |
| `?` | ajutor | la fel |
| `q` | ieșire | la fel |

În ferestrele de dialog: `esc` închide; la detalii merg și `enter` și `q`.

Tabelul de incidente răspunde și la `↑`/`↓` și la click.

---

## 4. Reguli de funcționare

### 4.1 Cursorul și „ce vezi”
Cursorul e **un sample**. Vederea arată **doar ce s-a înregistrat până la el, inclusiv**: zona ③ adună sample-urile `0..cursor`, iar tabelul arată doar incidentele terminate până atunci. Când derulezi înapoi, incidentele „viitoare” dispar. Playback-ul **nu inventează date**, doar mută cursorul prin sample-uri reale.

### 4.2 Un apel aparține secundei în care s-a **terminat**
Un `fsync` care începe la 995 ms și se termină la 1.007 ms aparține sample-ului 2 (`1s – 1.05s`). La sample-ul 1 nu apare. Regula vine din contract: observer-ul numără apelul abia la ieșire.

### 4.3 Replay
- Pornește **la ultimul sample, pe pauză**: vezi imediat tot.
- `space` la final repornește de la primul sample.
- Avansează **un sample pe secundă**, adică viteza reală, pentru că un sample = 1 s. Se oprește singur la final.
- Orice seek sau salt pune pe pauză.

### 4.4 Live
- Citește din nou directorul **o dată pe secundă**: metadata + liniile noi din `samples.jsonl` și `events.jsonl`. Ia doar liniile **complete**; o linie pe jumătate e așteptată.
- `● LIVE`: cursorul ține pasul cu ultimul sample.
- `space` îngheață doar ecranul, iar citirea continuă. Statusul arată `+N newer sample(s)`. Al doilea `space` sare la cel mai nou sample.
- Când `metadata.status` devine `complete`/`partial`/`failed`: verificările de final rulează, statusul devine `■ CAPTURE FINISHED`, iar citirea se oprește.
- Dacă fluxul devine invalid (linie coruptă, gol între sample-uri etc.): aplicația **nu cade**. Păstrează ce a citit, oprește urmărirea și afișează `Stopped following: …`.

### 4.5 Incidentele și `n`/`p`
- Lista de incidente = **toate** evenimentele cu `duration > budget`, în ordinea de replay (start, id).
- `n` / `p` pornesc de la incidentul **selectat** în tabel:
  1. aleg incidentul următor/precedent din **toată** înregistrarea
  2. mută cursorul la sample-ul în care s-a terminat
  3. pun pe pauză și îl selectează în tabel (`enter` îl deschide imediat)
- Fără selecție: `n` alege primul incident de după cursor, `p` ultimul vizibil.
- La primul/ultimul incident, tasta nu face nimic (vezi limitările, §9).
- Fără niciun incident: mesajul `No incidents over the current budget.`

### 4.6 Bugetul
- O încălcare înseamnă **strict** peste buget: un apel de exact 12 ms **respectă** un buget de 12 ms.
- **Exact** (număr + exces): doar când evenimentele sunt complete (înregistrare terminată, `dropped_events = 0`, reconciliată) **și** bugetul ≥ `threshold_ns`.
- Altfel, **limite** din histogramă (min–max), iar excesul nu e afișat.
- Schimbarea bugetului recalculează imediat incidentele și linia `over budget`.

### 4.7 Exact vs. interval: principiul de bază
| Sursa | Acoperă | Precizie | Unde se vede |
|---|---|---|---|
| Histograma (5 căsuțe) | toate apelurile | interval | zona ②, percentilele neîngroșate |
| `duration_bins` (fin, puteri ale lui 2) | toate apelurile | interval mai strâns | percentile ca `(1.024us, 2.048us]` |
| Evenimente (≥ prag, fără pierderi) | doar apelurile lente | **exact** | percentile **bold**, incidente, exces |

Un interval nu e afișat niciodată ca valoare exactă.

---

## 5. Ferestrele de dialog

### `enter`: Call detail
1. **Antet:** apel (`fsync (event #1, tid 4201)`), `start → exit`, `duration`, `over budget` (cu cât, sau `no`), `return` (cu `(error)` dacă e negativ), `switches`.
2. **Faze:** o bară colorată pentru running/blocked/runnable/unknown, cu valoare și procent. Urmează nota: *„Totals only: the order of transitions is not recorded.”* Fără faze: *„No phase data: a long call alone cannot show what it waited on.”*
3. **Finding-ul local** (din `pulse/core/diagnose.py`): titlu, severitate, explicație, `Possible causes`, `Next experiment`.
4. **Evidence:** pointerii JSON **cu valoarea reală** (de exemplu `/events/0/phases/blocked_ns = 11000000`). Fiecare concluzie trimite la cifra pe care se bazează.

### `b`: Latency budget
Câmp de text precompletat cu bugetul curent, **selectat**: tastezi direct și înlocuiești. `enter` aplică, `esc` anulează. O valoare invalidă afișează mesajul de eroare și lasă bugetul neschimbat.

### `d`: Compare
- Cu `--compare`: se deschide direct.
- Fără: cere o cale (director sau fișier de notare). O cale greșită afișează eroarea.
- Tabelul are o linie pe metrică (`calls`, `calls_per_s`, `errors`, `max_syscall_ns`, `p99_syscall_ns`, `cpu_ns`, `blocked_ns`, `runnable_ns`, `context_switches`, …), cu valorile A, B și schimbarea în %: **roșu** = mai rău (B mai mare), **verde** = mai bine. Apar doar metricile disponibile pe cel puțin o parte.
- `Also different: …` arată controalele care diferă (kernel, revision, workload…).
- Nota de final: *exploratory, single runs: no regression verdict*. Verdictul de regresie e altă comandă: `pulse check`, cu ≥ 3 rulări pe parte.

### `?`: Help
Lista tastelor.

---

## 6. Ce date îi trebuie: perspectiva collectorului

Secțiunea asta contează când preluăm partea lui Mihai (observer-ul C/eBPF + runner). Spune **ce câmp alimentează ce parte din UI** și ce se pierde dacă lipsește.

| Ce produce collectorul/runnerul | Unde se vede | Dacă lipsește |
|---|---|---|
| `metadata.json`: `run_id, workload, ipc, role, pid, status, capture, duration_ns` | bara de status | fără director de înregistrare doar fișier de notare: fără timp și fără identitate |
| `samples.jsonl`: cele 7 câmpuri + `start_ns`, `elapsed_ns` | zonele ②, ③, sparkline, timpul din status | **obligatoriu** |
| `metadata.threshold_ns` + `events.jsonl` (`id, tid, syscall, start_ns, duration_ns, ret`) | incidente, `n`/`p`, detalii, percentile exacte | tabel gol; percentile și buget doar ca intervale |
| `eligible_events`, `dropped_events` (la final) | permit valori **exacte** | fără ele (sau cu pierderi): doar intervale + notă |
| `events[].phases` (`running/blocked/runnable/unknown_ns`) | coloana `mostly`, barele din detalii, finding-ul | `no phases` / „Slow X without phase data”: **întrebarea demo-ului rămâne fără răspuns** |
| `events[].context_switches` | `switches` în detalii | `n/a` |
| `samples[].scheduler` | linia `cpu/blocked/runnable` din ③; metrici în compare | linia lipsește; `Unavailable: scheduler phases` |
| `samples[].syscalls` (breakdown pe nume) | `max_syscall_ns` exact în compare; findings despre erori | `Unavailable: per-syscall breakdown` |
| `samples[].duration_bins` | percentile cu intervale mai strânse | căsuțele de 10× |
| `metadata.status = "recording"` pe parcurs, apoi `complete` | modul live | live funcționează doar dacă runnerul scrie `recording` la start |

**Ordinea în care merită implementat pe partea de collector, pentru UI:**
1. TODO 1–6 + scrierea `samples.jsonl` cu `start_ns`/`elapsed_ns` + `metadata.json` → UI-ul merge, cu intervale.
2. Evenimente lente prin ring buffer + `threshold_ns`, `eligible_events`, `dropped_events` → incidente, valori exacte.
3. Fazele per apel (din tracepoint-urile de scheduler) → coloana `mostly` și **răspunsul la întrebarea demo-ului**.
4. Breakdown-ul pe syscall, `scheduler` pe sample, `duration_bins` → detalii suplimentare.

Formatul exact e în `docs/recording-schema.md` și `docs/pulse-v1.schema.json`. Validatorul e `uv run python docs/validate.py DIR`. Orice înregistrare care trece de validator se deschide în TUI.

---

## 7. Cazuri speciale

| Situație | Comportament |
|---|---|
| Fișier de notare (`results/*.json`) | status `grading file`, fără timp (`t =` lipsește), fără incidente, totul ca intervale, nota `Coverage unknown` |
| Înregistrare scurtă, un singur sample parțial (< 1 s) | funcționează; sample `1/1`, timpul afișat e cel real (de exemplu `t = 350ms`) |
| Live, încă fără sample-uri | `waiting for the first sample`, zonele goale |
| Live, linie pe jumătate scrisă | așteaptă restul; nu e eroare |
| Live, flux corupt | `■ stopped following` + notă; datele citite rămân navigabile |
| Evenimente pierdute | percentile/buget doar ca intervale; notă de avertizare |
| Fereastră fără apeluri | fără percentile, fără procent de încălcări |
| Terminal mic (80×24) | testat; se afișează, unele rânduri pot fi tăiate |

---

## 8. Cod și teste

```
pulse/tui/model.py   Playback: cursor, play/pause, live follow, incidente, salturi.
                     Fără Textual, deci testabil direct.
pulse/tui/app.py     PulseApp + dialogurile (CallDetail, AskText, CompareView, Help).
                     Doar afișare și taste.
pulse/cli.py         subcomenzile replay/live (Textual se încarcă doar pentru ele)
pulse/core/*         toate cifrele: recording (load/Follower), stats, diagnose, compare
```
Regula: **TUI-ul nu calculează nimic**. Cifrele vin din `pulse/core`, ca CLI-ul, web-ul și AI-ul să dea aceleași rezultate.

**Teste** (`tests/test_tui.py`, rulate cu `uv run pytest`):
- model: start la final, seek limitat care ascunde viitorul, play de la început, bugetul schimbă incidentele, salturi `n`/`p`, pauză live cu colectare continuă
- aplicația, headless (pilotul Textual): toate tastele pe fixture, buget invalid, live complet (gol → sample → pauză → reluare → finalizare), flux live corupt, fișier de notare la 80×24 și 200×60

Suita completă are 82 de teste, rulată de 5 ori la rând fără erori.

**Neverificat de mine:** rularea într-un terminal real, interactiv. Am testat doar headless și prin capturi de ecran.

---

## 9. Limitări cunoscute și îmbunătățiri propuse

| # | Limitare | Propunere | Efort |
|---|---|---|---|
| 1 | `n`/`p` la primul/ultimul incident nu dau niciun feedback | mesaj „Last incident (3 of 3)” | mic |
| 2 | Nu vezi la al câtelea incident ești | „incident 2/5” în status | mic |
| 3 | Fixture-urile au **un singur** incident, deci `n`/`p` nu se văd bine | fixture demo cu mai multe incidente în câteva secunde | mic |
| 4 | Viteza de replay e fixă (1 sample/s) | taste `[` / `]` pentru viteză | mic |
| 5 | După primul `d`, calea de comparație rămâne fixată până la repornire | `D` pentru o cale nouă | mic |
| 6 | Seek doar pe sample-uri, nu la un timp anume | „go to time” | mediu |
| 7 | Intervalul live de 1 s nu se poate configura din CLI | `--interval` | mic |
| 8 | Fazele sunt totaluri, nu o cronologie | intenționat: contractul interzice o ordine inventată | — |

---

## 10. Scenarii de demo

### Scenariul A: „Același apel lent, cauze diferite” *(povestea principală, ~2 min, merge acum)*
```bash
uv run pulse replay docs/fixtures/blocked --compare docs/fixtures/runnable
```
1. **Status:** „înregistrare completă, lansată sub observare, 1,05 s”.
2. **Zona ③:** „5 apeluri; p99 = 12 ms, **exact**, dar *poorly sampled*: nu ascundem că sunt puține date”.
3. `home` → tabelul e gol. „Vedem doar ce se știa la secunda 1.”
4. `n` → cursorul sare la secunda 2 și apare `fsync` 12 ms, **mostly blocked**.
5. `enter` → bara roșie 11 ms din 12 = blocat. „Dovada: pointerul spre valoarea exactă. Ipoteze, nu verdict: plus experimentul care le verifică.”
6. `esc`, apoi `d` → comparația: **aceeași** durată maximă (+0%), dar `blocked_ns −95%` și `runnable_ns +2100%`. „Același apel de 12 ms. Într-o rulare thread-ul aștepta disc sau un lock, în cealaltă aștepta CPU. Durata singură nu spune de ce.”
7. Opțional, în terminal: `uv run pulse replay docs/fixtures/runnable` → `n`, `enter` → bara galbenă, runnable.

### Scenariul B: „Bugetul de latență” (~30 s)
În același replay: `b` → `12ms` → incidentul dispare (12 ms **respectă** un buget de 12 ms). `b` → `1ms` → reapare, cu `over by 11ms`. „Bugetul e întrebarea pe care și-o pune un developer: am depășit X?”

### Scenariul C: „Onestitate cu date reale” (~1 min)
```bash
uv run pulse replay results/calib.json
```
- Programul de calibrare: 11.000 de apeluri/s cunoscute dinainte. Observer-ul le-a măsurat cu o eroare sub 0,02%.
- Toate percentilele apar ca **intervale**, pentru că fișierul de notare nu are evenimente. „Nu inventăm precizie pe care nu o avem.”
- `home` + `space` → playback secundă cu secundă, cu sparkline-ul de rată.

### Scenariul D: live *(după ce collectorul scrie înregistrări)*
```bash
# terminalul 1: runnerul pornește workload-ul cu observer-ul (comanda din planul lui Mihai)
# terminalul 2:
uv run pulse live results/recordings/<run_id>
```
`● LIVE` cu cifre `provisional` → `space`: „vederea e înghețată, colectarea continuă” (`+N newer`) → `space`: revine la zi → la final `■ CAPTURE FINISHED`, iar valorile devin exacte.

### Fraze-cheie pentru juriu
- „Fiecare cifră spune dacă e **exactă** sau un **interval**.”
- „Fiecare concluzie are **dovezi** care trimit la valoarea măsurată.”
- „Un apel lent nu-ți spune **de ce**. Fazele de scheduler îți spun.”
- „Același cod pentru replay și live, aceleași calcule în CLI și TUI.”

---

## 11. Probleme frecvente

| Simptom | Cauză și soluție |
|---|---|
| `pulse: command not found` | rulează prin `uv run pulse …` (sau `uv sync` întâi) |
| `n`/`p` „nu fac nimic” | ești deja la singurul/ultimul incident; încearcă `home` și apoi `n` (§4.5, §9) |
| Tabelul de incidente e gol | cursorul e înainte de incidente, bugetul e prea mare sau e un fișier de notare |
| Percentilele nu sunt bold | nu există evenimente complete: valorile sunt intervale, cum e corect |
| `live mode needs a recording directory` | `live` nu merge pe `results/*.json`; folosește `replay` |
| `■ stopped following` | fluxul live a devenit invalid; citește nota de jos, apoi verifică `docs/validate.py` |
| Simboluri ciudate în loc de bare | terminalul sau fontul nu are caracterele de bloc (`█`); folosește un terminal cu font Unicode |
