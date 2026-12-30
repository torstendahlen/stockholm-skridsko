# ⛸️ Allmänhetens skridskoåkning i Stockholm – Tider & Kalenderprenumeration

Ett automatiserat verktyg och webbgränssnitt som kontinuerligt scannar **Stockholms stads** tider för allmänhetens skridskoåkning från [`motionera.stockholm/skridskoakning`](https://motionera.stockholm/skridskoakning/) och [`motionera.stockholm/hitta-skridskois`](https://motionera.stockholm/hitta-skridskois/) och publicerar **prenumererbara iCalendar-flöden (`.ics`)** för **Google Kalender**, **Outlook** och **Apple Kalender**.

🌐 **Öppna webbtjänsten (välj plats & prenumerera):**  
👉 **[https://torstendahlen.github.io/stockholm-skridsko/](https://torstendahlen.github.io/stockholm-skridsko/)**

---

## Funktioner

- **Välj exakt din isbana:** Täckning av både stadens bokningsbara ishallar/idrottsplatser med veckoscheman (t.ex. *Östermalms IP*, *Zinkensdamms IP*, *Spånga IP*, *Farsta IP*, *Stora Mossens IP*, *Kärrtorps IP*, *Mälarhöjdens IP*, *Grimsta IP*, *Gubbängens IP*, *Husby ishall*) och stadens konstfrusna parkisar (t.ex. *Kungsträdgårdens isbana*, *Vasaparkens skridskoplan*, *Eriksdal*, *Bäverdalen*, *Sköndal*, *Aspudden*, *Skärholmstorget*, *Medborgarplatsen*).
- **Filtrera på isyta och klubba/puck:**
  - Prenumerera på hela anläggningen eller en enskild isyta (t.ex. enbart *Rundbana och innerplan* på Östermalms IP eller *Bandyplanen* på Zinkensdamm).
  - Välj mellan **Alla tider**, **Åkning utan klubba (inkl. delad is)**, **Endast helt klubbfritt** eller **Spel med klubba tillåtet (inkl. delad is)**.
  - På *Vasaparkens skridskoplan* delas dagen automatiskt upp runt de dagliga spolnings-/servicetiderna (`12:00–13:00` och `17:00–18:00`) samt kvällstiden då klubba är tillåten (`19:00–21:00`).
- **Kontinuerligt uppdaterad kalenderprenumeration:**
  - En GitHub Action körs automatiskt **var 4:e timme** och scannar `motionera.stockholm`.
  - När Stockholms stad lägger upp nästa veckas tider, markerar sena ändringar i **fet text** eller stänger/öppnar en konstfrusen isbana uppdateras `.ics`-filerna automatiskt (med fullständiga gatuadresser i `LOCATION`, `Europe/Stockholm`-tidszon och `REFRESH-INTERVAL`/`X-PUBLISHED-TTL`).
  - Passerade veckors tider bevaras i en rullande 30-dagarshistorik medan aktuella och framtida veckor ersätts vid ändringar, så inställda tider tas bort direkt ur kalendern.

---

## Så prenumererar du i Google Kalender eller Outlook

1. Gå till **[https://torstendahlen.github.io/stockholm-skridsko/](https://torstendahlen.github.io/stockholm-skridsko/)**.
2. Välj önskad **skridskoplats** (samt valfri **isyta** och **klubbregel**).
3. Klicka direkt på:
   - **Lägg till i Google Kalender** (eller kopiera `.ics`-länken och välj *Andra kalendrar → + → Från webbadress* i Google Kalender).
   - **Outlook.com (Privat)** eller **Outlook 365 (Jobb/Skola)** (eller välj *Lägg till kalender → Prenumerera från webben* i Outlook).
   - **Apple Kalender / App (`webcal://`)** för direktprenumeration i macOS/iOS eller skrivbordsappen.

> **Tips:** Importera inte `.ics`-filen som en nedladdad engångsfil om du vill ha löpande uppdateringar – använd **prenumeration via webbadress (URL)** så hämtar Google Kalender och Outlook nya tider automatiskt.

---

## Kör lokalt

Projektet använder ren **Python 3.11+ standardbibliotek** (inga externa paket krävs):

```bash
# Kör enhetstester
PYTHONPATH=src python3 -m unittest discover -s tests -v

# Scanna motionera.stockholm och generera docs/data/rinks.json + docs/calendars/*.ics
PYTHONPATH=src python3 -m stockholm_skridsko.cli --output-dir docs --force

# Förhandsgranska webbgränssnittet lokalt
python3 -m http.server 8000 --directory docs
```

Öppna sedan `http://localhost:8000` i webbläsaren.

---

## Projektstruktur

```text
stockholm-skridsko/
├── .github/workflows/
│   └── update-calendars.yml     # Automatisk scanning var 4:e timme via GitHub Actions
├── docs/                        # GitHub Pages-webbplats + genererade flöden
│   ├── index.html               # Webbgränssnitt för platsval & prenumeration
│   ├── styles.css               # Responsiv stilmall (ljust & mörkt läge)
│   ├── app.js                   # Klientlogik, sök/filter & prenumerationslänkar
│   ├── data/
│   │   ├── rinks.json           # Aktuell anläggnings- och schemadata för webben
│   │   └── events_history.json  # Rullande 30-dagarshistorik
│   └── calendars/
│       └── *.ics                # Förgenererade RFC 5545 iCalendar-flöden
├── src/stockholm_skridsko/
│   ├── models.py                # Datamodeller och slug-generering
│   ├── parser.py                # HTML- och JSON-LD-parser för motionera.stockholm
│   ├── ics_writer.py            # RFC 5545 / RFC 7986 iCalendar-generator
│   └── cli.py                   # CLI som bygger JSON- och .ics-filer
└── tests/                       # Enhetstester för parser och .ics-formatering
```

## Licens & Datakälla

- Källkod: [MIT](LICENSE).
- Skridskotider och anläggningsinformation kommer från [Stockholms stad – motionera.stockholm](https://motionera.stockholm/skridskoakning/). Kontrollera alltid eventuella sena ändringar vid osäker väderlek.
