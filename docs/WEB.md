# PULSE web

Din folderul dezarhivat rulează `python3 start.py web` și deschide [http://127.0.0.1:8000/](http://127.0.0.1:8000/). Dacă portul e ocupat, folosește `python3 start.py web --port 0` și deschide adresa afișată. Oprește serverul cu **Ctrl+C**.

```bash
uv run pulse web                 # http://127.0.0.1:8000/ , citește results/
uv run pulse web --port 8765 --results results
```

Interfața web e o vizualizare locală, doar pentru citire, peste aceleași înregistrări pe care le folosesc TUI-ul și CLI-ul. Toate cifrele afișate le calculează `pulse.core` (în `pulse/web/api.py`), iar browserul doar le desenează. Astfel, web-ul, TUI-ul, `pulse summary` și REPORT.md arată aceleași valori.

## Arhitectură

| Fișier | Rol |
|---|---|
| `pulse/web/api.py` | `Library`, care găsește înregistrările și le citește incremental prin `Follower`. `run_view` și `compare_view` construiesc JSON-ul. |
| `pulse/web/server.py` | Serverul HTTP, scris doar cu biblioteca standard (`ThreadingHTTPServer`). Expune API-ul JSON și fișierele statice. |
| `pulse/web/static/` | `index.html`, `app.js` și `style.css`, fără nicio bibliotecă externă sau CDN, deci merge și fără internet. Graficele sunt SVG desenate direct. |
| `tests/test_web.py` | 11 teste: vederile corespund cu `pulse.core`, rutele merg, iar căile periculoase sunt refuzate. |

### API

| Rută | Ce întoarce |
|---|---|
| `GET /api/runs` | lista înregistrărilor, cu metadata și `graded` (dacă fișierul de notare provine din ele) |
| `GET /api/matrix` | totalurile celor 18 fișiere de notare, plus `net-iovec` |
| `GET /api/runs/<run_id>` | totaluri, sample-uri, percentile, defalcarea pe syscall-uri, cele mai lente 50 de apeluri cu fazele lor și diagnosticul |
| `GET /api/compare?a=<id>&b=<id>` | metricile A/B și diferențele de configurație |

## Vederi

1. **Overview**: matricea workload × IPC × rol. Fiecare celulă arată numărul de apeluri și o bandă cu histograma, iar un click pe celulă deschide rularea.
2. **Runs**: în stânga, lista tuturor înregistrărilor, inclusiv cele eșuate, marcate ca atare. În dreapta, pentru rularea aleasă:
   - **„Where the time went”**: timpul din fiecare interval, împărțit în running, runnable și blocked, din hook-urile de scheduler;
   - syscall-urile per interval, pe bucket-uri de durată;
   - histograma și percentilele, cu sursa lor: exacte din evenimente sau doar intervalul de bin;
   - diagnosticul `pulse analyze`, cu pointeri de evidență pe care se poate da click;
   - cele mai lente apeluri, fiecare cu bara lui de faze, și detaliile la click;
   - tabelul pe syscall-uri, cu acoperirea defalcării afișată explicit.
3. **Compare**: două rulări alese din liste sau din exemplele gata făcute, de pildă *TCP vs vectored TCP*. Arată metricile cu Δ% și distribuția duratelor ca procente, ca să compare forma, nu numărul absolut de apeluri.

O înregistrare cu `status: "recording"` se reîncarcă singură la fiecare secundă. Pe ecran apare insigna **recording**.

## Siguranță

- Serverul ascultă implicit doar pe `127.0.0.1`. `--host 0.0.0.0` îl deschide în rețea, iar asta trebuie ales explicit.
- `run_id` din URL e acceptat doar dacă respectă formatul din schemă (`[A-Za-z0-9_-]`) și numește un director real, deci căile de tip `..` primesc 404.
- Răspunsurile au `Content-Security-Policy: default-src 'self'` și `nosniff`. Textul din date ajunge în pagină doar prin `textContent`, niciodată prin `innerHTML`.
- O înregistrare invalidă primește 422 cu mesajul de eroare, în loc să fie desenată pe jumătate.

## Aspect

Interfața are temă închisă, iar cifrele și etichetele sunt scrise cu font monospace. Graficele sunt clasice, cu scară liniară:
- **Syscalls over time.** O curbă cu puncte, câte un punct pentru fiecare interval de aproximativ 1 s. Are axe cu valori, grilă și o linie verticală care urmărește mouse-ul și arată valoarea exactă. În Overview, fiecare rulare are o versiune mică a curbei, scalată la propriul maxim, iar maximul e scris dedesubt.
- **Coloane per interval.** Timpul e împărțit în running, runnable și blocked, iar syscall-urile pe bucket-uri de durată.
- **Animații discrete, doar la prima afișare.** Cifrele cresc de la zero, barele cresc de la bază, iar linia se desenează treptat. Sunt oprite dacă sistemul are setat `prefers-reduced-motion`.
- **Culori.** Fazele folosesc cian (running), magenta (runnable) și chihlimbar (blocked), plus gri pentru unknown. Bucket-urile sunt verzi, mai aprinse pentru apelurile mai lente. Ambele palete au trecut validatorul de culori pe fundalul închis.
- **Alarme.** Alarmele cu același titlu sunt grupate, de exemplu „Blocked during fsync ×5”, cu link-uri către fiecare apel.

## Demo rapid

1. Deschide **Overview**. Diferența de scară se vede imediat: shm are ~40 de apeluri, TCP la cpu are 10.000, iar consumerii io au ~30.000.
2. Dă click pe **cpu-intensive / unix / consumer**. Graficul arată 11 s portocaliu (blocked în `readv`), apoi albastru (calcul). Explicația: producerul calculează tot înainte să trimită.
3. Dă click pe **io-intensive / net / consumer**. Tot timpul e portocaliu, iar o treime din apeluri cad în `<10ms`. Diagnosticul arată „Blocked during fsync”.
4. În **Compare**, alege exemplul *TCP vs vectored TCP*: numărul de apeluri scade cu 33%, dar timpul blocked nu scade, pentru că `fsync` rămâne limita.
