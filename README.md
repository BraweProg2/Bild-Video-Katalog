# Bild-Video-Katalog

Ein kleines Windows-Desktop-Programm (Python + Tkinter), das Bild- und Videodateien
in Jahresordnern katalogisiert und durchsuchbar macht.

## Funktionen

- **Katalogisieren per Verzeichnis oder Laufwerk**
  - Uebergeordnetes Verzeichnis waehlen -> alle direkten Unterordner werden erfasst.
  - Laufwerk waehlen -> der gesamte Laufwerksbaum wird nach Jahresordnern durchsucht
    (Systemordner wie "Windows", "Program Files" werden uebersprungen).
- **Jahrgang und Titel**: Beginnt ein Ordnername mit vier Ziffern, gilt das als Jahrgang,
  der Rest als Titel. Ordner ohne Jahreszahl werden ebenfalls erfasst - dann bleibt der
  Jahrgang leer und der Ordnername ist der Titel.
- **Titel-Aufbereitung**: "-", "_" und Leerzeichen werden zu einzelnen Leerzeichen
  (2023-Sommer_Fest -> "Sommer Fest"). Bei der Suche werden diese Zeichen ignoriert.
- **Suche** nach Jahrgang und Titel, kombinierbar.
- **Sortierung** durch Klick auf die Spaltenkoepfe Jahr (numerisch) und Titel
  (alphabetisch), jeweils auf- und absteigend.
- **Dateiansicht**: Klick auf einen Ordner zeigt Bilder und Videos mit Typ, Groesse und
  Aenderungsdatum; Doppelklick oeffnet Ordner im Explorer bzw. Datei im Standardprogramm.
- **Stop** bricht einen laufenden Scan ab; bereits erfasste Ordner bleiben erhalten.
- **Auswahl aus Katalog entfernen** loescht markierte Ordner (Mehrfachauswahl) nach
  Rueckfrage aus der Datenbank - Dateien auf der Festplatte bleiben unberuehrt.
- **Datenbank loeschen** leert den kompletten Katalog nach Warnhinweis.
- **Fenstergroesse und -position** werden gespeichert und beim naechsten Start
  wiederhergestellt.

## Voraussetzungen

- Python 3.9 oder neuer, nur Standardbibliothek (kein "pip install" noetig).
- Tkinter ist bei der Standardinstallation enthalten; falls nicht, bei der
  Python-Installation "tcl/tk and IDLE" aktivieren.

## Start

    python bildvideokatalog.py
    bildvideokatalog.exe - bildvideokatalog.pyw converted with PyInstaller

## Daten

| Datei                                          | Zweck                                      |
| ---------------------------------------------- | ------------------------------------------ |
| %LOCALAPPDATA%\BildVideoKatalog\katalog.db     | SQLite-Datenbank mit Ordnern und Dateien   |
| %LOCALAPPDATA%\BildVideoKatalog\settings.json  | Fenstergroesse und -position               |

Ein aelterer Ordner "Bildkatalog" wird beim ersten Start automatisch umbenannt.

## Unterstuetzte Dateitypen

- **Bilder**: JPG, JPEG, PNG, GIF, BMP, TIF/TIFF, WEBP, HEIC/HEIF, AVIF
- **Videos**: MP4, M4V, MOV, AVI, MKV, WMV, MPG/MPEG, WEBM, FLV, 3GP, MTS, M2TS, TS, OGV, VOB

## Programmstruktur (Ueberblick)

- scan_directory() / find_year_folders() - Ordner suchen und Dateien erfassen (im
  Hintergrund-Thread, abbrechbar).
- CatalogApp - Oberflaeche: Suche, Sortierung, Listen, Loeschen einzelner Eintraege
  oder der gesamten Datenbank.

## Hinweis zur Laufwerksfunktion

Bei "Laufwerk katalogisieren" werden nur Ordner mit Jahreszahl am Namensanfang
aufgenommen; Ordner ohne Jahr werden lediglich durchsucht, damit auf C: oder D:
nicht "Users", "Temp" oder Programmordner im Katalog landen. Sollen auch Ordner
ohne Jahreszahl erfasst werden, das uebergeordnete Verzeichnis direkt auswaehlen.

## Lizenz

Frei nutzbar und anpassbar.
