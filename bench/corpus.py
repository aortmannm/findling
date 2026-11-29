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

DOCS += [
    # More everyday notes, so the relevance cutoff is tuned on more than a handful.
    Doc("dentist", "Zahnarzt Termin", "Kontrolle und professionelle Zahnreinigung am 14. März um 8:30, Bonusheft mitnehmen."),
    Doc("bike-chain", "Chain maintenance", "Clean the chain with degreaser every 300 km, lube it, wipe off the excess; replace at 0.5 % wear."),
    Doc("coffee", "Espressomaschine entkalken", "Alle zwei Monate mit Zitronensäure entkalken, danach zweimal mit klarem Wasser durchspülen."),
    Doc("plants", "Watering the house plants", "Monstera once a week, cactus once a month in summer, orchid by soaking the roots for ten minutes."),
    Doc("phone-contract", "Handyvertrag", "Laufzeit bis Juni, 20 GB Datenvolumen, Kündigung drei Monate vor Ablauf, Kundennummer im Kundenportal."),
    Doc("flight", "Flight to Lisbon", "Departure Friday 6:40, terminal 2, one checked bag up to 23 kg, seat 14A, return Tuesday evening."),
    Doc("grill", "Grillparty Einkauf", "Würstchen, Halloumi, Maiskolben, Kartoffelsalat, Holzkohle, Anzünder, genug Getränke für zwölf Leute."),
    Doc("vpn", "Setting up the VPN on the phone", "Install the client, scan the QR code from the router page, allow the VPN profile, test by opening the NAS page."),
    Doc("kids-school", "Elternabend Notizen", "Klassenfahrt im Mai, Kosten 180 Euro, Einverständniserklärung bis Freitag abgeben, Mathearbeit am Dienstag."),
    Doc("fridge", "Fridge making noise", "The compressor hums loudly at night; cleaned the coils at the back and checked that the door seal closes."),
    Doc("pension", "Rentenversicherung Auskunft", "Renteninformation vom Oktober: voraussichtliche Rente bei Regelaltersgrenze, Versicherungsnummer auf Seite eins."),
    Doc("running", "Half marathon training plan", "Three runs a week: intervals on Tuesday, tempo on Thursday, long run on Sunday increasing by 1 km each week."),
    Doc("wallpaper", "Tapezieren Flur", "Raufaser, Kleister über Nacht quellen lassen, Bahnen auf Stoß kleben, Steckdosen vorher abschrauben."),
    Doc("dog", "Dog sitter instructions", "Feed twice a day, 150 g each, walk at 7 and 18 o'clock, the vet's number is on the fridge, no chocolate."),
    Doc("bank", "Kontowechsel Checkliste", "Gehalt umstellen, Daueraufträge übertragen, Lastschriften der Versicherungen ändern, altes Konto nach drei Monaten kündigen."),
    Doc("laptop", "Laptop battery replacement", "Model needs a 52 Wh battery, unscrew ten T5 screws on the bottom, disconnect the battery cable first."),
    Doc("sauna", "Sauna Aufguss Zeiten", "Freitags um 18, 19 und 20 Uhr Aufguss, Handtuch und Bademantel mitnehmen, Badeschlappen nicht vergessen."),
    Doc("wifi-router", "Mesh network placement", "Second mesh node in the hallway upstairs, not behind the TV; check signal strength in the app after moving it."),
    Doc("cake-birthday", "Geburtstagstorte Kinder", "Schokoladenboden, Sahnefüllung mit Erdbeeren, Kerzen in Zahlenform, Tortenplatte bei der Nachbarin ausgeliehen."),
    Doc("car-insurance", "Car insurance renewal", "Premium rises next year; compare offers in November, the switch deadline is 30 November, no-claims class 12."),
]  # fmt: skip

#: Questions the corpus can't answer: a good result list for them is short or empty.
NO_ANSWER = [
    "Quantenphysik Vorlesung Skript",
    "how to tune a piano",
    "Vulkanausbruch Island Reise",
    "submarine sonar maintenance",
    "Steuerberater für Kryptowährung",
    "medieval castle architecture",
    "Hochzeitsrede Trauzeuge",
    "wine tasting notes Bordeaux",
    "Bienenstock überwintern",
    "chess opening repertoire",
]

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
    Query("dental cleaning appointment", "dentist"),
    Query("Fahrradkette ölen", "bike-chain"),
    Query("descale the espresso machine", "coffee"),
    Query("Zimmerpflanzen gießen", "plants"),
    Query("mobile contract cancellation", "phone-contract"),
    Query("Flug nach Lissabon Gepäck", "flight"),
    Query("barbecue shopping list", "grill"),
    Query("VPN auf dem Handy einrichten", "vpn"),
    Query("parents evening school trip", "kids-school"),
    Query("Kühlschrank brummt laut", "fridge"),
    Query("pension statement", "pension"),
    Query("Halbmarathon Trainingsplan", "running"),
    Query("hanging wallpaper in the hallway", "wallpaper"),
    Query("Hundesitter Fütterung", "dog"),
    Query("switching bank accounts checklist", "bank"),
    Query("Laptop Akku tauschen", "laptop"),
    Query("sauna infusion times", "sauna"),
    Query("Mesh WLAN Knoten aufstellen", "wifi-router"),
    Query("children's birthday cake", "cake-birthday"),
    Query("Kfz Versicherung wechseln", "car-insurance"),
]
