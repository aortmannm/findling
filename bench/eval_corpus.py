"""An invented multi-source corpus and labelled queries for ``bench.eval_search --corpus``.

It mirrors the failure modes found on a real installation (docs/search-relevance-diagnosis.md):
a retailer invoice in a document archive next to many mails from the same retailer that tie
with it on keywords, many invoice mails from other senders that sit close to "<retailer> bill"
in vector space, metadata that sits only in ``extra`` (correspondent, document type),
receipts from other senders, and build artefacts that sit close to every
short query in vector space. All names, numbers and addresses are made up. Change nothing
here lightly: results are only comparable with the same data.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Doc:
    source: str
    id: str
    kind: str
    title: str
    text: str
    tags: tuple[str, ...] = ()
    extra: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Case:
    query: str
    expected: tuple[tuple[str, str], ...]  # (source, id); any of them counts as found
    note: str = ""


def _mail(n: int, title: str, text: str) -> Doc:
    return Doc("mail", f"m{n}", "email", title, text)


def _file(n: int, title: str, text: str) -> Doc:
    return Doc("files", f"f{n}", "file", title, text)


_RETAILER_MAILS = [
    _mail(
        1,
        "Nordhaus - Lieferung zugestellt",
        "Hallo, deine Nordhaus Bestellung 1234 wurde heute zugestellt. Viel Freude mit deinen neuen Möbeln.",
    ),
    _mail(
        2,
        "Nordhaus - Lieferzeitfenster",
        "Dein Nordhaus Lieferzeitfenster: Dienstag zwischen 8 und 12 Uhr. Bitte sei zu Hause.",
    ),
    _mail(
        3,
        "Nordhaus - Versandbestätigung",
        "Deine Nordhaus Bestellung 1234 ist unterwegs. Sendungsnummer 0000-1111.",
    ),
    _mail(
        4,
        "Nordhaus - Bestellbestätigung",
        "Danke für deine Bestellung bei Nordhaus. Regal Buche, Sessel Grau, Lieferung in 5 Tagen.",
    ),
    _mail(
        5,
        "Nordhaus Club - neue Teilnahmebedingungen",
        "Die Teilnahmebedingungen für den Nordhaus Club ändern sich zum 1. Mai.",
    ),
    _mail(
        6, "Nordhaus - Lieferung in Zustellung", "Deine Nordhaus Lieferung ist heute in Zustellung."
    ),
    _mail(
        7,
        "Dein Nordhaus Chat",
        "Danke für deinen Chat mit Nordhaus. Thema: billige Ersatzschrauben für das Regal.",
    ),
    _mail(8, "Nordhaus - Termin bestätigt", "Dein Liefertermin bei Nordhaus ist bestätigt."),
]

_INVOICE_MAILS = [
    _mail(
        20,
        "Ihre Mobilfunk-Rechnung",
        "Ihre Rechnung für den Monat März liegt bereit. Rechnungsbetrag 12,34 Euro. Kundennummer 555.",
    ),
    _mail(
        21,
        "Ihre Mobilfunk-Rechnung",
        "Ihre Rechnung für den Monat April liegt bereit. Rechnungsbetrag 12,34 Euro. Kundennummer 555.",
    ),
    _mail(
        22,
        "Ihre Mobilfunk-Rechnung",
        "Ihre Rechnung für den Monat Mai liegt bereit. Rechnungsbetrag 12,34 Euro. Kundennummer 555.",
    ),
    _mail(
        23,
        "Rechnung Nr. 1001",
        "Anbei erhalten Sie die Rechnung Nr. 1001 für Ihren Internetanschluss. Betrag 23,45 Euro.",
    ),
    _mail(
        24,
        "Rechnung Nr. 1002",
        "Anbei erhalten Sie die Rechnung Nr. 1002 für Ihren Internetanschluss. Betrag 23,45 Euro.",
    ),
    _mail(
        25,
        "Ihre Stromrechnung",
        "Ihre Jahresabrechnung Strom ist da. Abschlag neu 45 Euro im Monat.",
    ),
    _mail(
        26,
        "Bestelleingangsbestätigung",
        "Wir haben Ihre Bestellung erhalten und senden Ihnen die Rechnung mit der Lieferung.",
    ),
    _mail(
        27,
        "Auftragsbestätigung 8800",
        "Vielen Dank für Ihren Auftrag. Die Rechnung folgt nach Versand.",
    ),
    _mail(28, "Zahlungsbeleg Online-Shop", "Beleg für Ihre Zahlung an Beispiel-Shop: 9,99 Euro."),
    _mail(
        29,
        "Your order receipt",
        "Thank you for your order. Your receipt for order 4711 is attached. Total 19.99 EUR.",
    ),
    _mail(
        30,
        "Ihre Versicherungsrechnung",
        "Beitragsrechnung Kfz-Versicherung für das kommende Jahr: 123,45 Euro.",
    ),
    _mail(
        31,
        "Ihre Hosting-Rechnung",
        "Rechnung für Webhosting Paket S, Zeitraum Januar. Betrag 5,00 Euro.",
    ),
]

# Receipts from other senders: keyword competition for "nordhaus quittung". (On the real
# installation "quittung" was the rarer word, so "frequency" dropped the retailer's name
# and its invoice vanished; this corpus is too small to reproduce that part.)
_RECEIPTS = [
    _mail(
        40, "Ihre Quittung", "Quittung für Ihren Einkauf im Gartencenter Beispiel: 18,90 Euro bar."
    ),
    _mail(
        41, "Quittung Paketannahme", "Quittung für die Annahme Ihres Pakets am Paketshop Muster."
    ),
    _mail(
        42,
        "Deine Quittung für die Fahrt",
        "Quittung: Fahrt vom Bahnhof zur Musterstraße, 14,20 Euro.",
    ),
    _mail(
        43,
        "Quittung Spende",
        "Quittung über Ihre Spende an den Tierschutzverein Muster: 25,00 Euro.",
    ),
    _mail(44, "Quittung Parkhaus", "Quittung Parkhaus Zentrum, 3 Stunden, 6,00 Euro."),
    _mail(
        45, "Quittung Reinigung", "Quittung Textilreinigung Muster: 2 Hemden, 1 Sakko, 21,50 Euro."
    ),
    _mail(46, "Quittung Bäckerei", "Quittung Bäckerei Beispiel: 4 Brötchen, 1 Kuchen, 9,80 Euro."),
    _mail(47, "Quittung Werkstatt", "Quittung Fahrradwerkstatt: Schlauch gewechselt, 15,00 Euro."),
    _mail(48, "Quittung Kiosk", "Quittung Kiosk am Markt: Zeitschrift, 5,50 Euro."),
    _mail(49, "Quittung Apotheke", "Quittung Apotheke Muster: Nasenspray, 4,95 Euro."),
    _mail(50, "Quittung Bücherei", "Quittung Stadtbücherei: Jahresgebühr 20,00 Euro."),
    _mail(
        51, "Quittung Hausmeister", "Quittung Hausmeisterdienst: Schlüssel nachgemacht, 12,00 Euro."
    ),
]

# Build artefacts of a hardware course: text without meaning, close to any short query.
_JUNK_FILES = [
    _file(
        1,
        "netz.svl",
        "VERSION 2 ; NET n1 n2 n3 ; CELL mux2 ( a b s y ) ; INST u1 mux2 n1 n2 n3 ; END",
    ),
    _file(
        2, "zaehler.sym", "SYMBOL zaehler PIN clk IN PIN rst IN PIN q0 OUT PIN q1 OUT GRID 10 END"
    ),
    _file(3, "zaehler.eq0", "q0.D = !q0 & q1 # rst ; q1.D = q0 $ clk ; q0.C = clk ; q1.C = clk ;"),
    _file(
        4,
        "addierer.abl",
        "MODULE addierer a0..a3 PIN ; b0..b3 PIN ; s0..s3 NODE ; EQUATIONS s = a + b ; END",
    ),
    _file(5, "mux.jhd", "JEDEC L0000 0101 1100 0011 L0016 1111 0000 C1A2F *"),
    _file(6, "fsm.abl", "MODULE fsm x0..x3 PIN ; gt NODE ; EQUATIONS gt = x > 5 ; END"),
    _file(7, "takt.hex", ":10000000 0C9434000C943E000C943E000C943E00 82"),
    _file(
        8,
        "lauflicht.bl0",
        "BLIF .model lauflicht .inputs clk .outputs l0 l1 l2 .latch n0 l0 re clk 0 .end",
    ),
]

DOCS: list[Doc] = [
    # The retailer invoice in the document archive (the case under test).
    Doc(
        "archive",
        "a1",
        "document",
        "Nordhaus Rechnung Februar - INV0001",
        "Rechnung Seite 1 Käufer: Max Mustermann Verkäufer: Nordhaus Möbel GmbH Musterstraße 1 "
        "12345 Musterstadt Bestelldatum 14.02. Artikel Regal Buche 1 Stück 49,00 "
        "Sessel Grau 1 Stück 129,00 Lieferung 29,00 Gesamtbetrag 207,00 EUR inkl. MwSt.",
        tags=("Rechnung", "Nordhaus"),
        extra={"correspondent": "Nordhaus Möbel GmbH", "document_type": "Rechnung"},
    ),
    _file(
        20,
        "Nordhaus Lieferschein.pdf",
        "Lieferschein Nordhaus Möbel Regal Buche Sessel Grau, geliefert am 20.02.",
    ),
    # Documents whose correspondent is only in metadata.
    Doc(
        "archive",
        "a2",
        "document",
        "Wartungsrechnung Kombi",
        "Inspektion nach Herstellervorgabe, Ölwechsel, Bremsflüssigkeit, Luftfilter. Summe 345,67 EUR.",
        tags=("Rechnung", "Auto"),
        extra={"correspondent": "Autohaus Beispiel GmbH", "document_type": "Rechnung"},
    ),
    Doc(
        "archive",
        "a3",
        "document",
        "Kassenbeleg Filiale 12",
        "Kassenbon Filiale 12 Bettwäsche 1 x 39,99 Handtuch 2 x 9,99 Summe 59,97 bar bezahlt.",
        tags=("Beleg",),
        extra={"correspondent": "Kaufhaus Muster", "document_type": "Beleg"},
    ),
    Doc(
        "archive",
        "a4",
        "document",
        "Rechnung zahnärztliche Behandlung August",
        "Behandlung vom 12.08. Füllung, professionelle Zahnreinigung. Rechnungsbetrag 98,76 EUR.",
        tags=("Rechnung", "Gesundheit"),
        extra={"correspondent": "Zahnarztpraxis Muster", "document_type": "Rechnung"},
    ),
    Doc(
        "archive",
        "a5",
        "document",
        "Hausratversicherung Beitragsinformation",
        "Ihre Hausratversicherung: Versicherungssumme 50.000 Euro, Jahresbeitrag 88,00 Euro, Fahrraddiebstahl eingeschlossen.",
        tags=("Versicherung",),
        extra={
            "correspondent": "Beispiel Versicherung AG",
            "document_type": "Versicherungsinformationen",
        },
    ),
    Doc(
        "archive",
        "a6",
        "document",
        "Verkaufsrechnung Fahrrad",
        "Verkaufsrechnung Lastenrad Modell Cargo 2, Rahmennummer XYZ123, Preis 3.210,00 EUR, Garantie 2 Jahre.",
        tags=("Rechnung", "Fahrrad"),
        extra={"correspondent": "Radladen Muster GmbH", "document_type": "Rechnung"},
    ),
    Doc(
        "archive",
        "a7",
        "document",
        "Lohnsteuerbescheinigung 2021",
        "Ausdruck der elektronischen Lohnsteuerbescheinigung für 2021. Bruttoarbeitslohn 12.345,00 Euro.",
        tags=("Steuer",),
        extra={"correspondent": "Beispiel AG", "document_type": "Lohnsteuerbescheinigung"},
    ),
    Doc(
        "archive",
        "a8",
        "document",
        "Einkommensteuererklärung 2019",
        "Mantelbogen ESt 1 A für 2019, Anlage N, Werbungskosten, Fahrten zur Arbeitsstätte 25 km.",
        tags=("Steuer",),
        extra={"correspondent": "Finanzamt", "document_type": "Einkommensteuererklärung"},
    ),
    Doc(
        "archive",
        "a9",
        "document",
        "Prüfbericht Rauchwarnmelder",
        "Jährliche Wartung der Rauchwarnmelder: 4 Melder geprüft, Batterien in Ordnung, nächste Prüfung in 12 Monaten.",
        tags=("Wohnung",),
        extra={"correspondent": "Hausverwaltung Muster", "document_type": "Prüfbericht"},
    ),
    # Recipes, photos, dashboard, smart home, notes.
    Doc(
        "recipes",
        "r1",
        "recipe",
        "Roasted Carrot Soup with Ginger",
        "Roast the carrots, simmer with onion, ginger and stock, blend until smooth.",
    ),
    Doc(
        "recipes",
        "r2",
        "recipe",
        "Lemon Tart",
        "Shortcrust base, lemon curd from lemons, eggs, sugar and butter, bake at 160 degrees.",
    ),
    Doc(
        "recipes",
        "r3",
        "recipe",
        "Chai Latte",
        "Simmer black tea with cinnamon, cardamom, cloves and ginger, add frothed milk.",
    ),
    Doc(
        "recipes",
        "r4",
        "recipe",
        "Kräuterquark Dip",
        "Quark, Joghurt, Schnittlauch, Petersilie, Salz, Zitronensaft verrühren.",
    ),
    Doc("photos", "album:porto", "album", "Porto Städtetrip im Herbst", "Album with 120 photos"),
    Doc("photos", "album:kreta", "album", "Kreta Strandtage", "Album with 80 photos"),
    Doc(
        "dashboard",
        "service:Nginx Proxy Manager",
        "service",
        "Nginx Proxy Manager",
        "Infrastructure",
    ),
    Doc("dashboard", "service:Backup Server", "service", "Backup Server", "Infrastructure"),
    Doc(
        "smarthome",
        "sensor.thermometer_wohnzimmer_temperature",
        "entity",
        "Thermometer Wohnzimmer Temperatur",
        "sensor in area Wohnzimmer, unit °C",
    ),
    Doc(
        "smarthome",
        "sensor.thermometer_bad_temperature",
        "entity",
        "Thermometer Bad Temperatur",
        "sensor in area Bad, unit °C",
    ),
    _file(
        30,
        "Praktikumsbericht-Datenbanken.pdf",
        "Praktikumsbericht März: Einarbeitung in PostgreSQL, Indexe, Abfragepläne, Volltextsuche.",
    ),
    *_RETAILER_MAILS,
    *_INVOICE_MAILS,
    *_RECEIPTS,
    *_JUNK_FILES,
]

_INVOICE = (("archive", "a1"),)
_DENTIST = (("archive", "a4"),)
_INSURANCE = (("archive", "a5"),)
_BIKE = (("archive", "a6"),)
_SOUP = (("recipes", "r1"),)
_LIVING = (("smarthome", "sensor.thermometer_wohnzimmer_temperature"),)

CASES: list[Case] = [
    Case("nordhaus", _INVOICE, "retailer invoice, single word"),
    Case("nordhaus rechnung", _INVOICE, "retailer invoice, German"),
    Case("nordhaus bill", _INVOICE, "retailer invoice, English word not in the document"),
    Case("nordhaus invoice", _INVOICE, "retailer invoice, English word not in the document"),
    Case("nordhaus receipt", _INVOICE, "retailer invoice, English word not in the document"),
    Case("nordhaus quittung", _INVOICE, "retailer invoice, German synonym not in the document"),
    Case("autohaus beispiel wartung", (("archive", "a2"),), "correspondent only in metadata"),
    Case("kaufhaus muster beleg", (("archive", "a3"),), "correspondent only in metadata"),
    Case("zahnarzt rechnung", _DENTIST, "correspondent only in metadata"),
    Case("dentist invoice", _DENTIST, "cross-language"),
    Case("hausratversicherung", _INSURANCE),
    Case("home contents insurance", _INSURANCE, "cross-language"),
    Case("fahrrad rechnung", _BIKE),
    Case("bike purchase invoice", _BIKE, "cross-language"),
    Case("lohnsteuerbescheinigung 2021", (("archive", "a7"),)),
    Case("income tax return 2019", (("archive", "a8"),), "cross-language"),
    Case("smoke detector inspection", (("archive", "a9"),), "cross-language"),
    Case("carrot soup", _SOUP),
    Case("karottensuppe", _SOUP, "cross-language"),
    Case("chai", (("recipes", "r3"),)),
    Case("lemon tart", (("recipes", "r2"),)),
    Case("porto städtetrip", (("photos", "album:porto"),)),
    Case("crete holiday", (("photos", "album:kreta"),), "cross-language"),
    Case("reverse proxy", (("dashboard", "service:Nginx Proxy Manager"),), "meaning only"),
    Case("backup server", (("dashboard", "service:Backup Server"),)),
    Case("wohnzimmer temperatur", _LIVING),
    Case("living room temperature", _LIVING, "cross-language"),
    Case("postgresql praktikumsbericht", (("files", "f30"),)),
]
