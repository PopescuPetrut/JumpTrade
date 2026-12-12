# PULSE TUI: documentație completă

PULSE poate porni un executabil, poate urmări o înregistrare în curs sau poate redeschide una salvată.

**Cuprins:** [1. Pornire](#1-pornire) · [2. Ecranul](#2-ecranul) · [3. Taste](#3-taste) · [4. Reguli de funcționare](#4-reguli-de-funcționare) · [5. Ferestrele de dialog](#5-ferestrele-de-dialog) · [6. Ce date îi trebuie: perspectiva collectorului](#6-ce-date-îi-trebuie-perspectiva-collectorului) · [7. Cazuri speciale](#7-cazuri-speciale) · [8. Cod și teste](#8-cod-și-teste) · [9. Limitări cunoscute](#9-limitări-cunoscute-și-îmbunătățiri-propuse) · [10. Demo](#10-scenarii-de-demo) · [11. Probleme frecvente](#11-probleme-frecvente)

---

## 1. Pornire

Din arhiva PULSE dezarhivată, comanda `python3 start.py tui` deschide înregistrarea consumatorului CPU pe socket UNIX. **D** o compară cu rularea TCP. Pentru o captură nouă folosește `python3 start.py profile` după instalarea instrumentelor eBPF.

```bash
uv sync                                    # o singură dată
uv run pulse                               # alege un executabil

uv run pulse replay PATH [--budget 100us] [--compare OTHER]
uv run pulse live   DIR  [--budget 100us] [--compare OTHER]
```

Dacă ai deja mediul instalat, pornește direct cu `.venv/bin/pulse`.

1. Introdu calea executabilului sau apasă **F2** pentru a căuta fișierul. Scrie o parte din nume, apoi folosește **↑ ↓** și **Enter**.
2. Apasă **Tab** pentru argumentele opționale. După selecția din browser ajungi direct la argumente. Încearcă `/usr/bin/sleep` cu argumentul `2`. Pentru alt director de lucru, alege **Change** sau apasă **Ctrl+W**.
3. Apasă **Enter** pentru a porni. Doar observerul cere sudo. Se deschide automat **Overview**. Apasă **Enter** din nou pentru explicația celui mai lent apel înregistrat, apoi **E** pentru valorile exacte.
4. **Esc** te duce cu un pas înapoi. Din **Overview** revii la formular cu programul și argumentele completate. **Q** închide aplicația din ecranul principal. Dacă programul rulează încă, PULSE cere confirmare înainte de a opri grupul de procese.

Folosește acest mod pentru programe care nu cer date de la tastatură. Pentru perechile producător–consumator folosește în continuare `run.sh`.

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

Poți alege o filă cu mouse-ul sau cu tastele **1**, **2** și **3**. Toate filele folosesc același cursor de timp și același buget. În partea de sus vezi programul și starea capturii. **I** deschide detaliile înregistrării și lista completă a avertismentelor.

### 1 · Overview

Începe cu timpul scurs, numărul de apeluri și câte au depășit bugetul. Un interval de valori înseamnă că avem doar limite pentru acel număr.

Bara **Thread time** apare când avem date de la scheduler. Verdele indică timpul pe CPU, albastrul timpul blocat, iar galbenul timpul în care un fir era pregătit să ruleze și aștepta CPU. Duratele sunt însumate pe toate firele, deci pot depăși timpul scurs.

Panoul de jos arată cel mai lent apel înregistrat individual. **Enter** îl deschide chiar dacă se încadrează în buget. În lipsa evenimentelor individuale, panoul poate arăta apelul cu cel mai mare timp cumulat, iar **Enter** deschide **Timeline**.

### 2 · Slow calls

Aici vezi apelurile înregistrate individual care au depășit strict bugetul și s-au terminat până la cursor. Lista este în ordine cronologică. La prima deschidere este selectat cel mai lent apel. Folosește **↑ ↓** și **Enter** pentru a inspecta alt rând. **B** modifică bugetul.

Într-un terminal îngust apar numele și durata. De la 70 de coloane vezi și faza dominantă (peste 50% din durată) și momentul încheierii. La 96 de coloane apar și depășirea bugetului și ID-ul. Eticheta `mixed` indică lipsa unei faze dominante, iar `no phases` lipsa datelor de la scheduler pentru acel apel.

### 3 · Timeline

**← →** schimbă intervalul. Prima bară indică poziția în înregistrare. La intervalul 1 din 5 este completată o cincime. Poți da click pentru a sări la alt interval. Rândul de dedesubt arată separat rata apelurilor până la cursor sau numărul de apeluri pe interval pentru fișierele fără timpi. Un punct marchează un interval fără apeluri. Spațiul gol indică intervalele viitoare. Sub grafic apar două grupuri de statistici.

- **This interval** arată apelurile, erorile și histograma cu cinci categorii din intervalul selectat.
- **Up to this point** adună intervalele până la cursor inclusiv. Vezi rata, erorile, percentilele și depășirile de buget. Valorile exacte ale percentilelor sunt îngroșate. Parantezele delimitează intervale, iar un asterisc semnalează prea puține observații pentru o estimare stabilă. În timpul colectării valorile sunt provizorii.

Într-un terminal îngust cele două grupuri apar unul sub altul. Poți derula cu **↑ ↓** sau cu rotița mouse-ului.

---

## 3. Taste

| Tastă | Replay | Live |
|---|---|---|
| `1` / `2` / `3` | Overview / Slow calls / Timeline | la fel |
| `i` | detalii și avertismente | la fel |
| `o` | ieșirea programului pornit din formular | la fel |
| `esc` | pas înapoi | la fel |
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
Cursorul e **un sample**. Vederea arată **doar ce s-a înregistrat până la el, inclusiv**: Overview și Timeline adună sample-urile `0..cursor`, iar tabelul arată doar incidentele terminate până atunci. Când derulezi înapoi, incidentele „viitoare” dispar. Playback-ul **nu inventează date**, doar mută cursorul prin sample-uri reale.

### 4.2 Un apel aparține secundei în care s-a **terminat**
Un `fsync` care începe la 995 ms și se termină la 1.007 ms aparține sample-ului 2 (`1s – 1.05s`). La sample-ul 1 nu apare. Regula vine din contract: observer-ul numără apelul abia la ieșire.

### 4.3 Replay
- Pornește **la ultimul sample, pe pauză**: vezi imediat tot.
- `space` la final repornește de la primul sample.
- Avansează cu un interval pe secundă în `pulse replay` și cu un interval la 250 ms după pornirea din formular. Se oprește singur la final.
- Orice seek sau salt pune pe pauză.

### 4.4 Live
- Citește din nou directorul la fiecare secundă în `pulse live` sau la 250 ms pentru un program pornit din formular. Urmărește metadata + liniile noi din `samples.jsonl` și `events.jsonl`. Ia doar liniile **complete**; o linie pe jumătate e așteptată.
- `● LIVE`: cursorul ține pasul cu ultimul sample.
- `space` îngheață doar ecranul, iar citirea continuă. Statusul arată `+N newer`. Al doilea `space` sare la cel mai nou sample.
- Când `metadata.status` devine `complete`/`partial`/`failed`: verificările de final rulează, statusul devine `CAPTURE FINISHED`, iar citirea se oprește. Pentru un program pornit din formular, PULSE trece automat în replay la final.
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
| Histograma (5 căsuțe) | toate apelurile | interval | This interval, percentilele neîngroșate |
| `duration_bins` (fin, puteri ale lui 2) | toate apelurile | interval mai strâns | percentile ca `(1.024us, 2.048us]` |
| Evenimente (≥ prag, fără pierderi) | doar apelurile lente | **exact** | percentile **bold**, incidente, exces |

Un interval nu e afișat niciodată ca valoare exactă.

---

## 5. Ferestrele de dialog

### Detaliile apelului

**Enter** arată durata, depășirea bugetului, distribuția pe faze când este disponibilă și explicația locală cu un experiment de verificare. Pentru un `clock_nanosleep` petrecut în principal în stare blocată, verifică întâi cât a cerut programul să aștepte.

**E** comută între explicație și **Evidence**. Aici găsești ID-ul, firul de execuție, timpii exacți, rezultatul apelului și valorile citate de diagnostic, de exemplu `/events/0/phases/blocked_ns = 11000000`. Fiecare fază reprezintă un total. Ordinea tranzițiilor rămâne necunoscută.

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
| `samples.jsonl`: cele 7 câmpuri + `start_ns`, `elapsed_ns` | Overview și Timeline | **obligatoriu** |
| `metadata.threshold_ns` + `events.jsonl` (`id, tid, syscall, start_ns, duration_ns, ret`) | incidente, `n`/`p`, detalii, percentile exacte | tabel gol; percentile și buget doar ca intervale |
| `eligible_events`, `dropped_events` (la final) | permit valori **exacte** | fără ele (sau cu pierderi): doar intervale + notă |
| `events[].phases` (`running/blocked/runnable/unknown_ns`) | coloana `mostly`, barele din detalii, finding-ul | `no phases` / „Slow X without phase data”: **întrebarea demo-ului rămâne fără răspuns** |
| `events[].context_switches` | `switches` în detalii | `n/a` |
| `samples[].scheduler` | bara Thread time din Overview; metrici în compare | linia lipsește; `Unavailable: scheduler phases` |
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
| Live, flux corupt | `Stopped` + notă; datele citite rămân navigabile |
| Evenimente pierdute | percentile/buget doar ca intervale; notă de avertizare |
| Fereastră fără apeluri | fără percentile, fără procent de încălcări |
| Terminal mic (80×24) | Overview pe un ecran, tabel cu patru coloane în Slow calls |

---

## 8. Cod și teste

```
pulse/tui/model.py   Playback: cursor, play/pause, live follow, incidente, salturi.
                     Fără Textual, deci testabil direct.
pulse/tui/app.py     PulseApp + dialogurile (CallDetail, AskText, CompareView, Help).
                     Doar afișare și taste.
pulse/tui/launcher.py   formularul de pornire, selecția fișierului și ieșirea programului
pulse/tui/style.py      paleta și comenzile comune
pulse/cli.py            pornire, replay și live
pulse/core/*         toate cifrele: recording (load/Follower), stats, diagnose, compare
```
Regula: **TUI-ul nu calculează nimic**. Cifrele vin din `pulse/core`, ca CLI-ul, web-ul și AI-ul să dea aceleași rezultate.

**Teste** (`tests/test_tui.py`, rulate cu `uv run pytest`):
- model: start la final, seek limitat care ascunde viitorul, play de la început, bugetul schimbă incidentele, salturi `n`/`p`, pauză live cu colectare continuă
- aplicația, headless (pilotul Textual): toate tastele pe fixture, buget invalid, live complet (gol → sample → pauză → reluare → finalizare), flux live corupt, fișier de notare la 80×24 și 200×60

`tests/test_launcher.py` verifică selecția fișierului, pornirea, trecerea la replay, clickurile, tastele și redimensionarea terminalului.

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
1. **Overview** arată o înregistrare completă de 1,05 s.
2. **3 · Timeline** „5 apeluri; p99 = 12 ms, **exact**, dar *poorly sampled*: nu ascundem că sunt puține date”.
3. `home` → tabelul e gol. „Vedem doar ce se știa la secunda 1.”
4. `n` → cursorul sare la secunda 2 și apare `fsync` 12 ms, **mostly blocked**.
5. `enter` → bara albastră 11 ms din 12 = blocat. „Tasta E arată valoarea exactă. Ipoteze, nu verdict: plus experimentul care le verifică.”
6. `esc`, apoi `d` → comparația: **aceeași** durată maximă (+0%), dar `blocked_ns −95%` și `runnable_ns +2100%`. „Același apel de 12 ms. Într-o rulare thread-ul aștepta disc sau un lock, în cealaltă aștepta CPU. Durata singură nu spune de ce.”
7. Opțional, în terminal: `uv run pulse replay docs/fixtures/runnable` → `n`, `enter` → bara galbenă, runnable.

### Scenariul B: „Bugetul de latență” (~30 s)
În același replay: `b` → `12ms` → incidentul dispare (12 ms **respectă** un buget de 12 ms). `b` → `1ms` → reapare, cu o depășire de 11 ms. „Bugetul e întrebarea pe care și-o pune un developer: am depășit X?”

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
`● LIVE` cu cifre `provisional` → `space`: „vederea e înghețată, colectarea continuă” (`+N newer`) → `space`: revine la zi → la final `CAPTURE FINISHED`, iar valorile devin exacte.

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
| `Stopped` | fluxul live a devenit invalid; citește nota de jos, apoi verifică `docs/validate.py` |
| Simboluri ciudate în loc de bare | terminalul sau fontul nu are caracterele de bloc (`█`); folosește un terminal cu font Unicode |
