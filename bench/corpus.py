"""An invented personal corpus, half German, half English, and cross-language queries.

Every query is written in the other language than its target document (or with
different words), so keyword matching alone can't find it. Change nothing here
lightly: results are only comparable with the same data.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Doc:
    id: str
    title: str
    text: str


@dataclass(frozen=True)
class Query:
    text: str
    expected: str


DOCS = [
    Doc("fork", "Federgabel Einstellungen", "Luftdruck 80 psi, Rebound sechs Klicks offen, Druckstufe zwei Klicks."),
    Doc("tent", "Packing list hiking", "Tent, sleeping bag, stove, two water bottles, headlamp, first aid kit."),
    Doc("insurance", "Hausratversicherung Police", "Versicherungsschein, Deckungssumme 12.345 Euro, Selbstbeteiligung 99 Euro, jährliche Zahlung."),
    Doc("cake", "Apfelkuchen Rezept", "250 g Mehl, 125 g Butter, 100 g Zucker, vier Äpfel, Zimt. 45 Minuten bei 180 Grad backen."),
    Doc("router", "Router reset procedure", "Hold the reset button for ten seconds, wait for the LED to blink, then log in with the admin password from the label."),
    Doc("tax", "Steuererklärung 2025 Belege", "Handwerkerrechnungen, Spendenquittungen, Fahrtkosten zur Arbeit, Kontoauszüge Dezember."),
    Doc("vet", "Tierarzt Impfpass Katze", "Nächste Impfung gegen Katzenschnupfen im März, Entwurmung alle drei Monate."),
    Doc("boiler", "Heating maintenance", "The gas boiler was serviced in October; pressure should stay between 1.2 and 1.8 bar. Bleed the radiators in autumn."),
    Doc("car", "Kaufvertrag Gebrauchtwagen", "Kaufpreis 1.234 Euro, Kilometerstand 123.456, TÜV bis Mai, zwei Schlüssel übergeben."),
    Doc("passport", "Passport renewal", "Book an appointment at the citizen office, bring a biometric photo and the old passport. Takes about four weeks."),
    Doc("garden", "Tomaten pflanzen", "Nach den Eisheiligen auspflanzen, regelmäßig ausgeizen, morgens gießen, nicht über die Blätter."),
    Doc("backup", "Backup strategy", "Nightly snapshots to the NAS, weekly copy to an external disk kept at a friend's place, test a restore every quarter."),
    Doc("rent", "Mietvertrag Wohnung", "Kaltmiete 123 Euro, Nebenkosten 45 Euro, Kündigungsfrist drei Monate, Kaution drei Monatsmieten."),
    Doc("printer", "3D printer bed leveling", "Heat the bed to 60 degrees, use a sheet of paper at each corner, adjust the screws until it drags slightly."),
    Doc("doctor", "Hausarzt Blutwerte", "Cholesterin leicht erhöht, Vitamin D niedrig, Kontrolle in sechs Monaten empfohlen."),
    Doc("bike-tyre", "Tubeless tyre setup", "Seat the bead with a compressor, add 60 ml sealant, spin the wheel, ride at 1.8 bar."),
    Doc("wifi", "Gäste WLAN", "Netzwerkname Gast, Passwort hängt am Kühlschrank, nur Internet, kein Zugriff aufs Heimnetz."),
    Doc("bread", "Sourdough bread", "Feed the starter the night before, 500 g flour, 350 g water, 10 g salt, bake at 250 degrees with steam."),
    Doc("warranty", "Garantie Waschmaschine", "Zwei Jahre Herstellergarantie, Kaufbeleg in der Schublade, Hotline des Kundendienstes auf der Rückseite."),
    Doc("solar", "Solar panel yield", "The balcony panels produced 410 kWh last year; clean them in spring and check the inverter app."),
    # Long notes whose answer sits at the end, past a 128-token window.
    Doc("long-car", "Werkstatt Notizen Auto", "Ölwechsel im Frühjahr gemacht, Luftfilter ebenfalls getauscht. Die Bremsen vorne wurden geprüft und sind noch in Ordnung, hinten müssen die Beläge bald neu. Reifendruck vorne 2,3 bar, hinten 2,5 bar, mit voller Beladung jeweils 0,2 bar mehr. Die Klimaanlage wurde im Sommer gewartet und neu befüllt. Scheibenwischer gewechselt, Wischwasser mit Frostschutz aufgefüllt. Die Werkstatt hat empfohlen, beim nächsten Termin den Zahnriemen anzusehen, weil er laut Plan bei 120.000 Kilometern fällig ist. Außerdem quietscht der Keilriemen bei Kälte. Winterreifen lagern im Keller links neben dem Regal, Profiltiefe noch 5 mm."),
    Doc("long-house", "House notes", "The main water valve is in the basement behind the laundry shelf. The fuse box is in the hallway; circuit 7 is the kitchen, circuit 9 the garage. The smoke detectors were tested in January, batteries replaced in the bedroom one. The gutter on the north side clogs every autumn and needs clearing in November. The garage door opener uses a CR2032 battery. Paint for the living room is Sand Beige, two litres left in the garage. The neighbour has a spare key to the back door. The chimney sweep comes every year in September and needs access to the attic hatch, which sticks a little."),
    Doc("long-trip", "Reiseplanung Norwegen", "Fähre von Kiel nach Oslo gebucht, Abfahrt 14 Uhr, Kabine mit Fenster. Am ersten Tag Stadtrundgang, Opernhaus und Vigeland-Park. Danach mit dem Mietwagen über Lillehammer nach Ålesund, Übernachtung in Hütten, Bettwäsche selbst mitbringen. Für die Wanderung zur Trolltunga früh starten, Stirnlampe und Regenjacke einpacken, Parkplatz vorher reservieren. Mautgebühren werden automatisch über das Kennzeichen abgerechnet. Zurück über Bergen, dort Fischmarkt. Die Rückfahrt mit der Fähre ab Bergen nach Hirtshals ist noch nicht gebucht und muss bis Ende März erledigt werden."),
    Doc("long-server", "Homeserver runbook", "Updates are applied manually on Sundays after a snapshot. The reverse proxy renews certificates automatically; check the log if a renewal mail arrives. The media server transcodes on the CPU, so avoid more than two parallel streams. Disk temperatures are graphed on the dashboard; anything above 50 degrees needs a look at the fan curve. The UPS shuts the server down after five minutes on battery. If the database container fails to start after an update, roll back to the previous image tag and restore last night's dump from the backup share, then report the bug upstream."),
]  # fmt: skip

QUERIES = [
    Query("fork settings", "fork"),
    Query("Zelt Packliste Wandern", "tent"),
    Query("home contents insurance policy", "insurance"),
    Query("apple pie recipe", "cake"),
    Query("Router zurücksetzen", "router"),
    Query("tax return receipts", "tax"),
    Query("cat vaccination", "vet"),
    Query("Heizung Wartung Druck", "boiler"),
    Query("used car purchase contract", "car"),
    Query("Reisepass verlängern", "passport"),
    Query("planting tomatoes", "garden"),
    Query("Datensicherung Strategie", "backup"),
    Query("apartment lease notice period", "rent"),
    Query("3D Drucker Druckbett ausrichten", "printer"),
    Query("blood test results", "doctor"),
    Query("schlauchlos Reifen Dichtmilch", "bike-tyre"),
    Query("guest wifi password", "wifi"),
    Query("Sauerteigbrot backen", "bread"),
    Query("washing machine warranty", "warranty"),
    Query("Balkonkraftwerk Ertrag", "solar"),
    Query("when is the timing belt due", "long-car"),
    Query("Schornsteinfeger Dachboden Zugang", "long-house"),
    Query("return ferry from Bergen still to book", "long-trip"),
    Query("Datenbank Container startet nicht nach Update", "long-server"),
]
