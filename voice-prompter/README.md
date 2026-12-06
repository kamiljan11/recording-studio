# Teleprompter głosowy (offline, PL)

Tekst przewija się sam, gdy go czytasz. Rozpoznawanie mowy działa lokalnie (Vosk, model `vosk-model-small-pl-0.22`), bez chmury.

## Użycie
1. Menu aplikacji -> **Teleprompter głosowy** (albo `./run.sh`).
2. `E` -> wklej tekst -> **Zapisz i od początku**.
3. Przeciągnij okno na ekran Elgato Prompter, naciśnij `F` (pełny ekran).
4. `Spacja` = zacznij słuchać / pauza.

| klawisz | akcja |
|---|---|
| `Spacja` | słuchaj / pauza |
| `←` `→` | słowo wstecz / dalej |
| `↑` `↓` / touchpad / kółko / `PgUp` `PgDn` | przewijanie jak w przeglądarce (przytrzymana strzałka = ciągle); po zatrzymaniu linia przy żółtym znaczniku staje się miejscem czytania i słuchanie idzie od niej |
| `Home` | na początek |
| klik w słowo | skocz do słowa |
| `M` / `V` | lustro poziome / pionowe (domyślnie wyłączone — Elgato Prompter go nie potrzebuje; zapamiętywane) |
| `+` / `-` | czcionka |
| `F` | pełny ekran |
| `H` | ukryj pasek stanu |
| `L` / klik w „skrypt:” na pasku | lista skryptów: `↑↓` wybór, `Enter` wczytaj (od początku), `Esc` zamknij |
| `E` | edycja tekstu |
| `R` / przycisk ● Nagrywaj | start/stop nagrania 2K MP4 (`../recorder`) |
| `P` | pokaż/schowaj podgląd nagrania |

Tekst: pusta linia = odstęp akapitu; `[notatki w nawiasach kwadratowych]` są pomijane (nie wyświetlają się i nie są czytane).

Zachowanie: czytasz -> przesuwa się słowo po słowie; improwizujesz -> tekst stoi; wracasz do tekstu -> łapie miejsce (szuka do 40 słów do przodu); powtarzasz wcześniejszy fragment (min. ~4 słowa) -> cofa się. Liczby zapisane cyframi („40”) nie są rozpoznawane jako słowa, więc dopasowanie je przeskakuje; lepiej pisać słownie.

## Architektura
- `voice_prompter/align.py` — tokenizacja i dopasowanie mowy do tekstu (czyste funkcje, tu stroi się zachowanie: `LOOKAHEAD`, progi).
- `voice_prompter/asr.py` — mikrofon z `../camera/mic.conf` (`pw-record --target`, 16 kHz mono; ten sam co nagrywarka) -> Vosk -> słowa. Wymiana silnika (np. Whisper) = tylko ten moduł.
- `voice_prompter/server.py` — HTTP + SSE na `127.0.0.1:8765`, stan pozycji, wątek mowy. POST odrzucany z obcego `Origin`.
- `voice_prompter/recording.py` — most do nagrywarki przez jej CLI (`status --json`, `toggle`, `preview`).
- `voice_prompter/studio.py` — gdzie leżą pozostałe części (domyślnie ten checkout, `STUDIO_ROOT` zmienia) i wspólne ustawienia (`../studio_config.py`).
- `voice_prompter/camera.py` — most do `../camera/active_profile.py --json` (co 3 s): na pasku „kamera: profil N” (zielony) albo „zmieniony” (pomarańczowy, różnice w podpowiedzi po najechaniu).
- `voice_prompter/library.py` — lista skryptów = pliki `scripts/*.txt` (nazwa = nazwa pliku, najnowsze na górze); `GET /scripts`, `POST /script/select`.
- `voice_prompter/ui/index.html` — widok promptera.
- Tekst zapisywany w `~/.local/share/voice-prompter/script.txt`; log serwera `~/.local/state/voice-prompter.log`.

## Testy
```bash
.venv/bin/python -m unittest discover -s tests -t .
```
`tests/fixtures/*.raw` = syntetyczna polska mowa (gTTS) 16 kHz s16le. Test ręczny bez mikrofonu: `.venv/bin/python -m voice_prompter.server --port 8766 --audio-file tests/fixtures/script.raw`.

## Problemy
- Kropka w pasku czerwona / „mikrofon przestał działać” -> Ustawienia -> Dźwięk -> Wejście: wybierz mikrofon i sprawdź, czy nie jest wyciszony.
- Nie nadąża / skacze -> mów wyraźnie, mikrofon bliżej; progi w `align.py`.
- Usunięcie: skasuj ten katalog, `~/.local/share/voice-prompter/` i `~/.local/share/applications/teleprompter-glosowy.desktop`.

## Instalacja od zera
`./install.sh` w katalogu głównym repozytorium (venv, `requirements.txt`, model z kontrolą SHA-256, potem `./doctor.py`). Szczegóły: README w katalogu głównym.

## Który skrypt jest wczytany (2026-10-20)
- Dolny pasek: `skrypt: <nazwa> · <godzina wczytania>` (dymek: data, liczba słów). Dane: `~/.local/share/voice-prompter/script.txt` + `script.json` (`voice_prompter/store.py`).
- Wczytanie pliku pod jego nazwą: `.venv/bin/python -m voice_prompter.load scripts/<plik>.txt [--name ...]` (serwer wyłączony -> zapis na następny start).
- Edytor (E): pole „Nazwa”; zmieniony tekst z niezmienioną nazwą zapisuje się jako `<nazwa> (zmieniony)`.
- Chrome nie proponuje już tłumaczenia strony (`translate="no"`).

## Lista skryptów (2026-10-22)
- `L` (albo klik w „skrypt:” na pasku) -> lista wszystkich plików `scripts/*.txt`, najnowsze na górze, z liczbą słów i datą; wczytany oznaczony „(wczytany)”. `Enter`/klik = wczytaj od początku (słuchanie się pauzuje).
- Nowy skrypt na listę: wrzuć `<nazwa>.txt` do `scripts/` (od razu widoczny) albo wklej w edytorze (E) — zapisany tekst też trafia do `scripts/`. Ta sama nazwa z innym tekstem -> `<nazwa> (2).txt` (nic nie jest nadpisywane). Usunięcie z listy = skasuj plik. Każda zmiana tekstu w edytorze = nowa pozycja (`… (zmieniony)`, `… (2)`): stare wersje sprzątaj ręcznie w `scripts/`.

## Czytanie głosem komputera (2026-11-28)
- `T` albo przycisk **🔊 Czytaj** na pasku: komputer czyta tekst na głos od żółtego znacznika, a pozycja przesuwa się słowo po słowie. Drugi raz `T` / **■ Stop czytania** = stop.
- **Domyślnie wyłączone.** edge-tts wysyła czytany tekst do usługi Microsoftu. Włączenie: `./install.sh --with-read-aloud` (ustawia `read_aloud = edge` w studio.conf); wyłączenie: `./studio_config.py set read_aloud off`.
- Głos `pl-PL-MarekNeural` (edge-tts, potrzebny internet), odtwarzanie `ffplay`. Słuchanie mikrofonu jest w tym czasie wyłączone; `Spacja` (słuchaj) zatrzymuje czytanie. Zmiana skryptu też je zatrzymuje.
- Kod: `voice_prompter/reader.py` (zdania do 40 słów, następne syntetyzowane w trakcie odtwarzania poprzedniego), endpoint `POST /read {"action": "toggle"|"stop"}`.
- Serwer uruchamiany spoza pulpitu (np. przez Claude) musi mieć `XDG_RUNTIME_DIR=/run/user/$(id -u)`, inaczej mikrofon i głośniki nie działają („pw_context_connect() failed: Host is down”).
- Szybkość (2026-11-28): lista obok przycisku Czytaj (1× do 1,7×, domyślnie 1,35×, zapamiętywana). Kawałki = cała linia skryptu (dzielone na zdaniu dopiero od 30 słów, max 70), cisza na końcu kawałka ucinana 0,12 s po ostatnim słowie, następny kawałek przygotowany w tle. Pierwsze słowo po kliknięciu: ok. 2 do 3 s (synteza pierwszego kawałka).
