# DeckSwitch

**DeckSwitch** ist ein **Decky-Loader-Plugin** für das Steam Deck (Gaming Mode), mit dem du **lautlos und per einem einzigen Tastendruck** zwischen deinem laufenden Spiel und **Google Chrome** (oder jeder anderen laufenden App) im **echten Vollbild** hin- und herwechseln kannst – ganz ohne Umweg über die Steam-Seitenleiste.

## Features

- **Smart-Toggle (Alt+Tab + Auto-Start):**
  - Laufen **2 oder mehr Apps** (z. B. Spiel + Google Chrome), wechselt DeckSwitch sofort zur zuletzt aktiven anderen App zurück.
  - Läuft nur **1 oder keine App**, startet DeckSwitch automatisch deine Begleit-App (Standard: **Google Chrome**).
- **Komplett lautlos:** Kein Toast-Popup, keine Ablenkung – sofortiger Vollbild-Wechsel.
- **Freie Tastenbelegung (Zero-Dependency Input-Engine):**
  - Interaktives **„Taste aufnehmen“** im Decky-Menü.
  - Unterstützt **Steam-Deck-Tasten inkl. L4, L5, R4, R5** (passiv über `/dev/hidraw*`, ohne Steam Input anzufassen) sowie **externe Bluetooth-/USB-Controller & Tastaturen** (`/dev/input/event*`).
  - Auslöse-Arten: **Einzelklick**, **Doppeltippen**, **Gedrückthalten** (einstellbare Dauer) und **2-Tasten-Kombination** (z. B. `L4 + R4`).
  - Standardbelegung direkt nach Installation: **`R5`** (jederzeit frei änderbar).
- **Google Chrome 100 % Vollbild-Helfer:**
  - **1-Klick-Setup** legt bei Bedarf die Chrome-Verknüpfung in Steam an (Flatpak `com.google.Chrome`), setzt `--start-fullscreen --window-size=1280,800` (optional `--kiosk` + Start-URL + Skalierung) und stellt die Gamescope-Auflösung auf `1280x800`.
  - **Optionale F11-Taste** (virtuelle `/dev/uinput`-Tastatur), um die Adress- und Tab-Leiste in Chrome jederzeit kurz ein- und wieder auszublenden – standardmäßig **nur aktiv, wenn Chrome im Fokus ist**.
- **Sicher für alle Spiele:** Laufende Spiele bleiben normal im Hintergrund aktiv (kein `SIGSTOP`, kein Risiko für Online- oder Anti-Cheat-Titel).
- **Komplett auf Deutsch.**

## Installation auf dem Steam Deck

### Option 1: Aus ZIP installieren (Decky Developer Mode)
1. `DeckSwitch.zip` (aus [Releases](https://github.com/roteweste-cloud/DeckSwitch/releases) oder lokal via `npm run package` erzeugt) aufs Steam Deck kopieren.
2. Im Gaming Mode **Quick Access Menu (`•••`) → Decky → Einstellungen → Entwickler** öffnen.
3. **Plugin aus ZIP-Datei installieren** wählen und `DeckSwitch.zip` auswählen.

### Option 2: Per SSH direkt deployen (Windows PowerShell)
```powershell
.\scripts\deploy.ps1 -HostName "steamdeck.local" -User "deck"
```

## Erste Einrichtung (Empfohlen)
1. Decky-Menü öffnen → **DeckSwitch**.
2. Im Bereich **Begleit-App & Chrome-Vollbild** einmal auf **„Chrome für 100 % Vollbild einrichten“** klicken.
3. Optional unter **Tastenbelegung** deine Wunsch-Taste (Standard: `R5`) oder eine **F11-Vollbild-Taste** (z. B. `L5`) aufnehmen.
4. Spiel starten → **`R5`** drücken → Chrome öffnet sich randlos im Vollbild. Erneut **`R5`** drücken → sofort zurück ins Spiel.

## Entwicklung & Tests

```powershell
# Abhängigkeiten installieren
npm.cmd install

# Python-Unit-Tests (Input-Parser, Hotkey-Engine, uinput, Chrome-Flags)
python -m unittest discover -s tests -v

# TypeScript prüfen & Frontend bauen
npm.cmd run typecheck
npm.cmd run build

# Fertige release/DeckSwitch.zip bauen
python scripts/package.py
```

## Architektur

- `main.py` – Decky-Backend (`api_version: 1`, `flags: ["root"]`).
- `py_modules/deckswitch/` – reine Python-Module ohne externe Pakete:
  - `hid_reader.py` – passiver 64-Byte-HIDRAW-Parser für Steam Deck (`28de:1205`, Bitmasken gemäß `linux/drivers/hid/hid-steam.c`).
  - `evdev_reader.py` – Linux-`input_event`-Reader für externe Controller & Tastaturen.
  - `hotkey_engine.py` – Zustandsmaschine für Einzelklick, Doppeltippen, Halten, 2-Tasten-Kombi & Recording.
  - `uinput_keys.py` – leichtgewichtige virtuelle `/dev/uinput`-Tastatur für `KEY_F11`.
  - `settings.py` – atomare JSON-Persistenz.
- `src/` – React/TypeScript-Frontend (`@decky/api` + `@decky/ui`), MRU-App-Switcher (`SteamUIStore` / `SteamClient`) und Chrome-Vollbild-Assistent.

## Hinweis zu `flags: ["root"]`
DeckSwitch benötigt Root-Rechte, um `/dev/hidraw*`, `/dev/input/event*` und `/dev/uinput` passiv nutzen zu können. Es werden keine Änderungen an Steam-Input-Profilen oder Systemdateien vorgenommen, und beim Entladen werden alle Dateideskriptoren sauber geschlossen.

## Lizenz
[MIT](LICENSE)
