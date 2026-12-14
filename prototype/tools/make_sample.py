#!/usr/bin/env python3
"""Generate a synthetic Eventbrite attendee export for tests and demos.

Every person, email, phone, order id, barcode and event id in the output is
invented. The file has the same layout as a real Eventbrite "Attendees"
export in Italian (28 columns, no BOM, LF line endings, no quoting, a final
"TOTALI" line) and the same shape: row count, tickets per order, shared
email addresses, buyer/attendee relations, order date spread, fill rate of
each column and a similar amount of messy input. The shape numbers below
were measured once on a real export and written here by hand; this script
reads no input file.

Usage (from the repository root):

    python3 prototype/tools/make_sample.py > prototype/attendees.sample.csv
    python3 prototype/tools/make_sample.py prototype/attendees.sample.csv
    python3 prototype/tools/make_sample.py prototype/attendees.sample.csv \
        prototype/checkins.sample.csv

The first two forms write the attendee export only; the third also writes the
check-in file. The output is deterministic (fixed seed, standard library only):
running it again gives the same bytes.

Check-ins (second file, optional): Eventbrite has no check-in column, so the
check-ins live in their own file and the attendee file stays a pure export.
Header "barcode,checked_in_at", one line per checked-in attendee: the
"Numero codice a barre" of the row and the time in RFC 3339 UTC, sorted by
time. They are drawn from a separate random generator, so the attendee file
is the same with or without them. Shape: 40% of the attendee rows, as if the
file were read in the middle of the main morning; people of one order check
in within a minute or two of each other; about a fifth on Thursday
2027-02-25 15:30-19:00 Europe/Rome (pre-meeting), the rest on Friday
2027-02-26 08:15-10:30 with a peak at 09:00-09:45 (UTC is one hour behind).
Fixed cases for testers (the asserts below keep them true):
- michelececcarelli+eventi@example.net is checked in (address with "+");
- assistenza@bytesys.example.net (a shared mailbox) is not: none of its rows;
- lucia.bianchi@linkwork.example.com (7 rows, same person): only the row
  that holds the email (the earliest order) is checked in;
- sergio.vitali@cloudsys.example.org (6 rows): only one row is checked in,
  and it is not the one that holds the email, so the lookup answers
  checked_in false for this address.

Invented values:
- names come from the lists below (common Italian names, written by hand);
- emails use only the reserved domains example.com, example.org and
  example.net, bare (personal "webmail" addresses) or with an invented
  company subdomain such as studio-ferri.example.org;
- phones always contain the subscriber block 5550NNN (for example
  3335550123, +39 347 5550123); mobile prefixes 3xx, landline area codes
  0xxx, one Czech +420 5550NNNNN; a few malformed values (555, 550, 555012,
  ...) like those typed by real people;
- order ids are 11 digits from 10000000000 up, increasing with the order
  date; attendee ids are 11 digits from 20000000000 up; a barcode is
  order id + attendee id + "001" (25 digits), as in Eventbrite;
- the event id is the invented 13-digit 1000020270225.

Shape of the data (measured on the real export):
- 202 attendee rows in 165 orders, plus the total line;
- tickets per order: 146 x 1, 11 x 2, 3 x 3, 2 x 4, 1 x 5, 2 x 6;
- 17 email addresses (case-insensitive) are used by more than one row,
  50 rows in all, group sizes 7, 6, 4, 4, 4, 3 and 11 x 2. Most groups are
  the same person registered more than once (in one order or in several);
  five groups are different people sharing one address (company mailbox);
  one group uses three spellings of the same address (upper/lower case);
- the buyer is the attendee (same name and email) in 161 rows, same email
  in 167 rows;
- order dates from 2026-10-20 to 2026-12-10, per-day counts below;
- phone filled in 171 rows; buyer city in 172, buyer province in 176;
  buyer country IT in 198 rows, one row each for SM, GB, ES, CZ.
"""

import csv
import datetime
import io
import random
import sys
import unicodedata

SEED = 20270225
CHECKIN_SEED = SEED + 1  # separate stream: the attendee file does not depend on it

HEADER = [
    "ID dell'ordine", "Data dell'ordine", "Nome del partecipante",
    "Cognome del partecipante", "E-mail del partecipante",
    "Numero di telefono", "Nome dell'evento", "ID evento",
    "Data di inizio dell'evento", "Ora di inizio dell'evento",
    "Fuso orario dell'evento", "Località dell'evento",
    "Quantità di biglietti", "Fascia del biglietto", "Tipo di biglietto",
    "Valuta", "Prezzo del biglietto", "Numero codice a barre",
    "Nome dell'acquirente", "Cognome dell'acquirente",
    "E-mail dell'acquirente", "Città dell'acquirente",
    "Stato dell'acquirente", "Paese dell'acquirente",
    "Posizione del posto a sedere 1", "Posizione del posto a sedere 2",
    "Posizione del posto a sedere 3", "Ospite",
]

# Constant, non-personal values of the event (same in every row).
EVENT_NAME = "Meeting Eroi Digitali 2027 - Nethesis"
EVENT_ID = "1000020270225"  # invented, 13 digits like the real one
EVENT_DATE = "2027-02-25"
EVENT_TIME = "17:00:00"
EVENT_TZ = "Europe/Rome"
EVENT_VENUE = "Palacongressi di Rimini - IEG Expo"
TICKET_TYPE = "Meeting Eroi Digitali"
CURRENCY = "EUR"
PRICE = "0.00"
GUEST = "No"

ORDER_ID_BASE = 10_000_000_000
ORDER_ID_PER_SECOND = 72  # real ids span ~318.5 million over the 51 days
ATTENDEE_ID_BASE = 20_000_000_000
ATTENDEE_ID_PER_SECOND = 12  # real attendee ids span ~52.6 million

# Orders per day (165 in all: 81 in October, 77 in November, 7 in December).
DAY_COUNTS = [
    ("2026-10-20", 3), ("2026-10-21", 20), ("2026-10-22", 8),
    ("2026-10-23", 10), ("2026-10-24", 1), ("2026-10-26", 3),
    ("2026-10-27", 4), ("2026-10-28", 16), ("2026-10-29", 7),
    ("2026-10-30", 9), ("2026-11-02", 1), ("2026-11-03", 5),
    ("2026-11-05", 1), ("2026-11-06", 4), ("2026-11-09", 9),
    ("2026-11-10", 3), ("2026-11-13", 15), ("2026-11-15", 1),
    ("2026-11-16", 2), ("2026-11-17", 2), ("2026-11-18", 5),
    ("2026-11-19", 3), ("2026-11-20", 2), ("2026-11-23", 12),
    ("2026-11-24", 4), ("2026-11-25", 5), ("2026-11-26", 1),
    ("2026-11-27", 2), ("2026-12-02", 1), ("2026-12-03", 1),
    ("2026-12-07", 4), ("2026-12-10", 1),
]
# Orders per hour of the day.
HOUR_WEIGHTS = {
    0: 1, 7: 1, 8: 4, 9: 18, 10: 10, 11: 15, 12: 22, 13: 12, 14: 18,
    15: 10, 16: 20, 17: 14, 18: 10, 19: 4, 20: 1, 21: 4, 22: 1,
}

# Phone formats and how many rows use each (202 rows, 31 empty).
PHONE_FORMATS = [
    ("mobile", 112),        # 3335550123
    ("landline", 2),        # 0721555012
    ("plus39", 29),         # +393335550123
    ("plus39_space", 6),    # +39 3335550123
    ("mobile_space", 5),    # 333 5550123
    ("landline11", 4),      # 05415550123
    ("short9", 3),          # 333555012
    ("plus39_3_7", 2),      # +39 333 5550123
    ("plus39_3_3_4", 2),    # +39 333 555 0123
    ("junk3", 2),           # 555
    ("junk6", 1),           # 555012
    ("junk8", 1),           # 55501234
    ("junk16", 1),          # 3335550123333555
    ("empty", 31),
]
# +420 (Czech) is one more "+ and 12 digits" row: it goes to the CZ buyer.

MOBILE_PREFIXES = [
    "320", "328", "329", "333", "335", "338", "339", "340", "342", "345",
    "346", "347", "348", "349", "366", "380", "388", "389", "391", "392",
    "393",
]
AREA_CODES = ["0721", "0541", "0547", "0543", "0544", "0731", "0733", "0734"]

MALE_NAMES = [
    "Alessandro", "Andrea", "Antonio", "Davide", "Emanuele", "Fabio",
    "Federico", "Francesco", "Gabriele", "Giorgio", "Giovanni", "Giuseppe",
    "Lorenzo", "Luca", "Marco", "Matteo", "Mattia", "Michele", "Nicola",
    "Paolo", "Pietro", "Riccardo", "Roberto", "Simone", "Stefano",
    "Tommaso", "Valerio", "Vincenzo", "Daniele", "Massimo", "Claudio",
    "Enrico", "Filippo", "Leonardo", "Alberto", "Diego", "Edoardo",
    "Fabrizio", "Gianluca", "Ivan", "Mirko", "Niccolò", "Raffaele",
    "Samuele", "Sergio", "Umberto", "Walter", "Cristiano", "Dario",
    "Ettore", "Franco", "Gianni", "Igor", "Loris", "Manuel", "Omar",
    "Renato", "Ruggero", "Gian Marco", "Pier Paolo",
]
FEMALE_NAMES = [
    "Alessia", "Anna", "Beatrice", "Chiara", "Cristina", "Elena", "Elisa",
    "Federica", "Francesca", "Giulia", "Ilaria", "Laura", "Martina",
    "Monica", "Paola", "Roberta", "Sara", "Silvia", "Valentina",
    "Veronica", "Barbara", "Serena", "Elisabetta", "Marta", "Irene",
    "Lucia", "Simona", "Daniela", "Michela", "Erica", "Maria Grazia",
    "Anna Maria",
]
SURNAMES = [
    "Rossi", "Russo", "Ferrari", "Esposito", "Bianchi", "Romano", "Colombo",
    "Ricci", "Marino", "Greco", "Bruno", "Gallo", "Conti", "De Luca",
    "Mancini", "Costa", "Giordano", "Rizzo", "Lombardi", "Moretti",
    "Barbieri", "Fontana", "Santoro", "Mariani", "Rinaldi", "Caruso",
    "Ferrara", "Galli", "Martini", "Leone", "Longo", "Gentile",
    "Martinelli", "Vitale", "Lombardo", "Serra", "Coppola", "De Santis",
    "D'Angelo", "Marchetti", "Parisi", "Villa", "Conte", "Ferraro", "Ferri",
    "Fabbri", "Bianco", "Marini", "Grasso", "Valentini", "Messina", "Sala",
    "De Angelis", "Gatti", "Pellegrini", "Palumbo", "Sanna", "Farina",
    "Rizzi", "Monti", "Cattaneo", "Morelli", "Amato", "Silvestri", "Mazza",
    "Testa", "Grassi", "Pellegrino", "Carbone", "Giuliani", "Benedetti",
    "Barone", "Rossetti", "Caputo", "Montanari", "Guerra", "Palmieri",
    "Bernardi", "Martino", "Fiore", "De Rosa", "Ferretti", "Bellini",
    "Basile", "Riva", "Donati", "Piras", "Vitali", "Battaglia", "Sartori",
    "Neri", "Costantini", "Milani", "Pagano", "Ruggiero", "Sorrentino",
    "D'Amico", "Orlando", "Negri", "Mattei", "Bassi", "Tosi", "Zanetti",
    "Pozzi", "Bertolini", "Guidi", "Bonetti", "Cavalli", "Santini",
    "Ruggeri", "Valenti", "Marchi", "Fumagalli", "Brambilla", "Zanella",
    "Magnani", "Rocchi", "Pace", "Lucchesi", "Righi", "Baldini", "Bertoni",
    "Ceccarelli", "Gori", "Tarantino", "Venturi", "Paoletti", "Rota",
    "Pagani", "Bonfanti", "Di Stefano", "La Rosa", "Lo Bianco",
    "Dell'Orto", "Cantù", "Pirrò",
]

# Words for invented company names (used as subdomains of example.*).
COMPANY_HEADS = [
    "info", "net", "data", "tecno", "web", "sistemi", "rete", "cloud",
    "digit", "soft", "micro", "server", "link", "smart", "logic", "byte",
    "omni", "alfa", "delta", "nova", "punto", "studio", "centro", "adriatica",
]
COMPANY_TAILS = [
    "lab", "service", "tech", "point", "sys", "office", "group",
    "informatica", "solutions", "net", "work", "team", "consulting", "it",
]
GENERIC_LOCALS = [
    "info", "amministrazione", "commerciale", "tecnico", "assistenza",
    "ufficio", "segreteria", "it", "helpdesk", "acquisti", "supporto",
    "ufficio.tecnico",
]
WEBMAIL = ["example.com", "example.net", "example.org"]

# Real Italian places (not personal data), with province code.
CITIES = [
    ("Pesaro", "PU"), ("Fano", "PU"), ("Urbino", "PU"), ("Rimini", "RN"),
    ("Riccione", "RN"), ("Santarcangelo di Romagna", "RN"),
    ("Sant'Agata Feltria", "RN"), ("Cesena", "FC"), ("Forlì", "FC"),
    ("Ravenna", "RA"), ("Faenza", "RA"), ("Bologna", "BO"), ("Imola", "BO"),
    ("Casalecchio di Reno", "BO"), ("San Lazzaro di Savena", "BO"),
    ("Modena", "MO"), ("Carpi", "MO"), ("Reggio nell'Emilia", "RE"),
    ("Parma", "PR"), ("Piacenza", "PC"), ("Ferrara", "FE"),
    ("Ancona", "AN"), ("Jesi", "AN"), ("Senigallia", "AN"),
    ("Macerata", "MC"), ("Civitanova Marche", "MC"), ("Fermo", "FM"),
    ("Sant'Elpidio a Mare", "FM"), ("Porto San Giorgio", "FM"),
    ("Ascoli Piceno", "AP"), ("San Benedetto del Tronto", "AP"),
    ("Milano", "MI"), ("Sesto San Giovanni", "MI"), ("Monza", "MB"),
    ("Bergamo", "BG"), ("Brescia", "BS"), ("Como", "CO"), ("Cantù", "CO"),
    ("Varese", "VA"), ("Lecco", "LC"), ("Cremona", "CR"), ("Mantova", "MN"),
    ("Pavia", "PV"), ("Torino", "TO"), ("Novara", "NO"),
    ("Alessandria", "AL"), ("Cuneo", "CN"), ("Genova", "GE"),
    ("La Spezia", "SP"), ("Verona", "VR"), ("Vicenza", "VI"),
    ("Padova", "PD"), ("Treviso", "TV"), ("Venezia", "VE"),
    ("Trento", "TN"), ("Bolzano", "BZ"), ("Udine", "UD"), ("Trieste", "TS"),
    ("Firenze", "FI"), ("Prato", "PO"), ("Pisa", "PI"), ("Livorno", "LI"),
    ("Lucca", "LU"), ("Arezzo", "AR"), ("Siena", "SI"), ("Perugia", "PG"),
    ("Terni", "TR"), ("Roma", "RM"), ("Latina", "LT"), ("Viterbo", "VT"),
    ("Pescara", "PE"), ("Chieti", "CH"), ("L'Aquila", "AQ"),
    ("Teramo", "TE"), ("Napoli", "NA"), ("Salerno", "SA"),
    ("Caserta", "CE"), ("Bari", "BA"), ("Lecce", "LE"), ("Foggia", "FG"),
    ("Taranto", "TA"), ("Potenza", "PZ"), ("Cosenza", "CS"),
    ("Reggio Calabria", "RC"), ("Palermo", "PA"), ("Catania", "CT"),
    ("Messina", "ME"), ("Cagliari", "CA"), ("Sassari", "SS"),
    ("Campobasso", "CB"),
]
# Cities near the venue and the organiser come up more often.
NEAR_PROVINCES = ["PU", "RN", "FC", "RA", "BO", "AN", "MC", "FM", "AP"]
FOREIGN = [  # (country, city, state): one single-ticket order each
    ("SM", "Serravalle", "07"), ("GB", "Manchester", "MAN"),
    ("ES", "", ""), ("CZ", "Brno", "64"),
]
# One-letter "names" typed instead of a real name (8 rows, 3 distinct).
PLACEHOLDERS = [("k", "k")] * 5 + [("Q", "Q")] * 2 + [("j", "w")]


def name_weight(name, multiword):
    """Draw weight: no accents or apostrophes (those are placed on purpose,
    see messy()), fewer multi-word surnames."""
    if any(ord(c) > 127 for c in name) or "'" in name:
        return 0
    return multiword if " " in name else 1


class Generator:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.used_names = set()   # (first, last) lower-case, distinct people
        self.used_emails = set()  # lower-case
        self.used_phones = set()
        self.used_slugs = set()
        self.company_generic = {}  # domain -> generic locals already used
        self.placeholders = list(PLACEHOLDERS)

    # ---- people -----------------------------------------------------------

    def draw_name(self, first=None, last=None):
        rng = self.rng
        while True:
            f, l = first, last
            if f is None:
                pool = MALE_NAMES if rng.random() < 0.8 else FEMALE_NAMES
                f = rng.choices(pool, [name_weight(n, 0.8) for n in pool])[0]
            if l is None:
                l = rng.choices(SURNAMES, [name_weight(n, 0.7) for n in SURNAMES])[0]
            key = (f.lower(), l.lower())
            if key not in self.used_names:
                self.used_names.add(key)
                return f, l

    def rename(self, p, first=None, last=None):
        p["first"], p["last"] = self.draw_name(first, last)
        p["email"] = self.make_email(p["first"], p["last"], p["email"].split("@")[1])

    def new_phone(self):
        while True:
            base = self.rng.choice(MOBILE_PREFIXES) + "5550" + "%03d" % self.rng.randrange(1000)
            if base not in self.used_phones:
                self.used_phones.add(base)
                return base

    def person(self, domain, initials=False, email=None, personal=False):
        first, last = self.placeholders.pop(0) if initials else self.draw_name()
        p = {
            "first": first, "last": last, "style": "title", "pad": None,
            "phone": self.new_phone(),
        }
        p["email"] = email if email is not None else self.make_email(
            first, last, domain, personal=personal or initials and is_webmail(domain))
        return p

    def make_email(self, first, last, domain, personal=False):
        rng = self.rng
        f, l = slug(first), slug(last)
        for _ in range(50):
            r = rng.random()
            if not is_webmail(domain) and not personal and r < 0.20:
                used = self.company_generic.setdefault(domain, [])
                free = [g for g in GENERIC_LOCALS if g not in used]
                if not free:
                    continue
                local = rng.choice(free)
                used.append(local)
            elif r < 0.47:
                local = f + "." + l
            elif r < 0.50:
                local = f + l
            elif r < 0.53:
                local = l + "." + f
            elif r < 0.63:
                local = f[0] + "." + l
            elif r < 0.80:
                local = l
            else:
                local = f
            if is_webmail(domain) and local in (f, l):
                local = f + "." + l
            addr = local + "@" + domain
            if addr not in self.used_emails:
                self.used_emails.add(addr)
                return addr
        for n in range(2, 100):
            addr = "%s.%s%d@%s" % (f, l, n, domain)
            if addr not in self.used_emails:
                self.used_emails.add(addr)
                return addr
        raise RuntimeError("no free email")

    def generic_email(self, domain):
        used = self.company_generic.setdefault(domain, [])
        free = [g for g in GENERIC_LOCALS if g not in used]
        local = self.rng.choice(free)
        used.append(local)
        addr = local + "@" + domain
        self.used_emails.add(addr)
        return addr

    def company(self):
        rng = self.rng
        while True:
            if rng.random() < 0.05:
                s = "studio-" + slug(rng.choice(SURNAMES))
            else:
                sep = "-" if rng.random() < 0.03 else ""
                s = rng.choice(COMPANY_HEADS) + sep + rng.choice(COMPANY_TAILS)
            if s not in self.used_slugs:
                self.used_slugs.add(s)
                return s + "." + rng.choice(WEBMAIL)


def is_webmail(domain):
    return domain in WEBMAIL


def slug(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if c.isascii() and c.isalnum())


def show(p, field):
    """The name as the person typed it (casing style and stray spaces)."""
    value = p[field]
    if p["style"] == "upper":
        value = value.upper()
    elif p["style"] == "lower":
        value = value.lower()
    if p["pad"] == field + "_trail":
        value = value + " "
    elif p["pad"] == field + "_lead":
        value = " " + value
    return value


def mixed_case_email(addr):
    local, domain = addr.split("@")
    return ".".join(x[:1].upper() + x[1:] for x in local.split(".")) + "@" + domain


# ---- orders -------------------------------------------------------------
#
# An order is {"buyer": (first, last, email), "rows": [row, ...]} and a row
# is {"p": person, "first": str, "last": str, "email": str}. The builders
# below reproduce, one by one, the order patterns measured on the real file.

def row(p, first=None, last=None, email=None):
    return {
        "p": p,
        "first": show(p, "first") if first is None else first,
        "last": show(p, "last") if last is None else last,
        "email": p["email"] if email is None else email,
    }


def buyer_of(p):
    return (show(p, "first"), show(p, "last"), p["email"])


def order(buyer, rows, **extra):
    o = {"buyer": buyer, "rows": rows}
    o.update(extra)
    return o


def build(gen, rng):
    blocks = []  # (needs own company, n orders, builder(domain) -> [orders])

    # -- single-ticket orders (146) --------------------------------------
    def self_single(domain, initials=False, **extra):
        p = gen.person(domain, initials=initials)
        return [order(buyer_of(p), [row(p)], plain=not initials, **extra)]

    for _ in range(103):
        blocks.append((False, 1, self_single))
    for _ in range(6):  # one-letter first and last name, bought by themselves
        blocks.append((False, 1, lambda d: self_single(d, initials=True)))

    def bought_for_other(domain, initial_surname=False):
        b = gen.person(domain)
        p = gen.person(domain)
        if initial_surname:
            p["last"] = p["last"][0]
        return [order(buyer_of(b), [row(p)])]

    blocks.append((False, 1, bought_for_other))
    blocks.append((False, 1, bought_for_other))
    blocks.append((False, 1, lambda d: bought_for_other(d, initial_surname=True)))

    def same_email_other_name(domain):
        b = gen.person(domain)  # e.g. an assistant registering a colleague
        p = gen.person(domain, email=b["email"])
        return [order(buyer_of(b), [row(p)])]

    for _ in range(4):
        blocks.append((False, 1, same_email_other_name))

    def name_case_differs(domain):
        p = gen.person(domain)
        return [order(buyer_of(p), [row(p, first=p["first"].upper(), last=p["last"].upper())])]

    def email_case_differs(domain):
        p = gen.person(domain)
        return [order(buyer_of(p), [row(p, first=p["first"].lower(), last=p["last"].lower(),
                                        email=mixed_case_email(p["email"]))])]

    blocks.append((False, 1, name_case_differs))
    blocks.append((False, 1, email_case_differs))

    # -- groups of rows sharing one email address (17 groups, 50 rows) ----

    def g1(domain):  # 7 rows, same person, 6 orders, 3 spellings
        p = gen.person(domain, personal=True)
        v1 = p["email"]
        v2 = mixed_case_email(v1)
        v3 = v1.split("@")[0].upper() + "@" + v1.split("@")[1]
        b1, b2 = gen.person(domain), gen.person(domain)
        return [
            order(buyer_of(p), [row(p), row(p)]),
            order(buyer_of(p), [row(p)]),
            order((show(p, "first"), show(p, "last"), v2), [row(p, email=v2)]),
            order(buyer_of(p), [row(p)]),
            order(buyer_of(b1), [row(p, email=v3)]),
            order(buyer_of(b2), [row(p, email=v2)]),
        ]

    def same_person_one_order(n):
        def build_it(domain):
            p = gen.person(domain, personal=True)
            return [order(buyer_of(p), [row(p) for _ in range(n)])]
        return build_it

    def colleagues_one_address(domain):  # 4 people, 1 order, + buyer's own row
        b = gen.person(domain)
        shared = gen.generic_email(domain)
        rows = [row(gen.person(domain, email=b["email"]))]  # buyer email, other name
        rows += [row(gen.person(domain, email=shared)) for _ in range(4)]
        return [order(buyer_of(b), rows)]

    def colleagues_separate_orders(n):
        def build_it(domain):
            shared = gen.generic_email(domain)
            out = []
            for _ in range(n):
                p = gen.person(domain, email=shared)
                out.append(order(buyer_of(p), [row(p)]))
            return out
        return build_it

    def same_person_two_orders(domain):
        p = gen.person(domain, personal=True)
        return [order(buyer_of(p), [row(p)]), order(buyer_of(p), [row(p)])]

    def same_person_self_and_colleague(domain):  # one own order, one in a 2-ticket order
        p = gen.person(domain, personal=True)
        b = gen.person(domain)
        return [order(buyer_of(p), [row(p)]),
                order(buyer_of(b), [row(b), row(p)])]

    def two_people_bought_by_others(domain):  # one single, one in a 3-ticket order
        shared = gen.generic_email(domain)
        x = gen.person(domain, email=shared)
        y = gen.person(domain, email=shared)
        bx = gen.person(domain)
        by = gen.person(domain)
        c = gen.person(domain)
        return [order(buyer_of(bx), [row(x)]),
                order(buyer_of(by), [row(by), row(y), row(c)])]

    def six_for_others(domain):  # buyer not attending; 2 of 6 share an address
        b = gen.person(domain)
        shared = gen.generic_email(domain)
        rows = [row(gen.person(domain, email=shared)) for _ in range(2)]
        rows += [row(gen.person(domain)) for _ in range(3)]
        rows.append(row(gen.person(rng.choice(WEBMAIL))))  # private address
        return [order(buyer_of(b), rows)]

    blocks.append((True, 6, g1))
    blocks.append((False, 1, same_person_one_order(6)))
    blocks.append((True, 1, colleagues_one_address))
    blocks.append((True, 4, colleagues_separate_orders(4)))
    blocks.append((False, 1, same_person_one_order(4)))
    blocks.append((True, 3, colleagues_separate_orders(3)))
    blocks.append((False, 1, same_person_one_order(2)))
    for _ in range(7):
        blocks.append((True, 2, same_person_two_orders))
    blocks.append((True, 2, same_person_self_and_colleague))
    blocks.append((True, 2, two_people_bought_by_others))
    blocks.append((True, 1, six_for_others))

    # -- other multi-ticket orders: buyer plus colleagues ------------------
    def buyer_and_colleagues(n, initials=0, private=0, same_phone=False):
        def build_it(domain):
            b = gen.person(domain)
            rows = [row(b)]
            for i in range(n - 1):
                if i < initials:
                    c = gen.person(domain, initials=True)
                elif i < initials + private:
                    c = gen.person(rng.choice(WEBMAIL))
                else:
                    c = gen.person(domain)
                if same_phone:  # colleague left the buyer's phone
                    c["phone"] = b["phone"]
                rows.append(row(c))
            return [order(buyer_of(b), rows)]
        return build_it

    for i in range(8):
        blocks.append((False, 1, buyer_and_colleagues(
            2, initials=1 if i < 2 else 0, same_phone=2 <= i < 6)))
    blocks.append((False, 1, buyer_and_colleagues(3, private=1)))
    blocks.append((False, 1, buyer_and_colleagues(3)))
    blocks.append((False, 1, buyer_and_colleagues(4, private=1)))

    # -- domains -----------------------------------------------------------
    # Independent orders draw from a bag that gives a few domains to several
    # orders (one "webmail" domain for 10 orders, like the real file).
    n_free = sum(n for own, n, _ in blocks if not own)
    bag = ["example.com"] * 10 + ["example.net"] * 6
    for count, times in ((4, 2), (3, 5), (2, 12)):
        for _ in range(times):
            bag += [gen.company()] * count
    while len(bag) < n_free:
        bag.append(gen.company())
    rng.shuffle(bag)

    orders = []
    for own, n, builder in blocks:
        domain = gen.company() if own else bag.pop()
        orders.extend(builder(domain))
    return orders


def messy(orders, gen, rng):
    """Apply typing quirks to some people who are their own buyer."""
    plain = [o for o in orders if o.get("plain")]
    picks = rng.sample(plain, 31)
    people = [o["rows"][0]["p"] for o in picks]
    # all upper-case / all lower-case (plus the two case-only variants and
    # the one-letter names elsewhere: 12 upper and 14 lower rows in all)
    for p, style in zip(people[:16], ["upper"] * 9 + ["lower"] * 7):
        p["style"] = style
    for p, pad in zip(people[16:18], ["first_trail", "last_lead"]):
        p["pad"] = pad
    people[18]["email"] += " "  # an email typed with a trailing space
    for p in people[19:21]:  # emails typed with capitals
        p["email"] = mixed_case_email(p["email"])
    for o, place in zip(picks[21:25], FOREIGN):  # foreign buyers
        o["foreign"] = place
    picks[24]["czech_phone"] = True
    # accents, apostrophes (one typographic), multi-word and double surnames
    gen.rename(people[25], first="Niccolò")
    gen.rename(people[26], last="D'Amico")
    gen.rename(people[27], last="Dell'Orto")
    people[27]["last"] = people[27]["last"].replace("'", "\u2019")
    gen.rename(people[28], last="Cantù")
    gen.rename(people[29], last="De Luca")
    plain_surnames = [s for s in SURNAMES if name_weight(s, 0) == 1]
    gen.rename(people[30], last=" ".join(rng.sample(plain_surnames, 2)))
    # plus-addressing and digits: personal addresses
    webmail_plain = [o for o in plain if o not in picks
                     and is_webmail(o["rows"][0]["p"]["email"].split("@")[1])]
    extra = rng.sample(webmail_plain, 6)
    for o in extra[:2]:
        local, domain = o["rows"][0]["p"]["email"].split("@")
        o["rows"][0]["p"]["email"] = local + "+eventi@" + domain
    for o in extra[2:]:
        local, domain = o["rows"][0]["p"]["email"].split("@")
        o["rows"][0]["p"]["email"] = "%s%02d@%s" % (local, rng.randrange(70, 100), domain)
    # refresh the strings of the touched rows and of their buyer
    for o in picks + extra:
        r = o["rows"][0]
        p = r["p"]
        r["first"], r["last"], r["email"] = show(p, "first"), show(p, "last"), p["email"]
        o["buyer"] = buyer_of(p)


def phone_text(base, fmt):
    prefix, rest = base[:3], base[3:]
    area = AREA_CODES[int(rest) % len(AREA_CODES)]
    return {
        "mobile": base,
        "landline": area + rest[:6],
        "plus39": "+39" + base,
        "plus39_space": "+39 " + base,
        "mobile_space": prefix + " " + rest,
        "landline11": area + rest,
        "short9": base[:-1],
        "plus39_3_7": "+39 " + prefix + " " + rest,
        "plus39_3_3_4": "+39 " + prefix + " " + rest[:3] + " " + rest[3:],
        "junk3": ["555", "550"][int(rest) % 2],
        "junk6": "555" + rest[-3:],
        "junk8": "5550" + rest[-3:] + "1",
        "junk16": base + base[:6],
        "empty": "",
    }[fmt]


def order_times(rng):
    hours = list(HOUR_WEIGHTS)
    weights = [HOUR_WEIGHTS[h] for h in hours]
    times = set()
    out = []
    for day, count in DAY_COUNTS:
        d = datetime.datetime.strptime(day, "%Y-%m-%d")
        n = 0
        while n < count:
            t = d + datetime.timedelta(hours=rng.choices(hours, weights)[0],
                                       minutes=rng.randrange(60),
                                       seconds=rng.randrange(60))
            if t not in times:
                times.add(t)
                out.append(t)
                n += 1
    return sorted(out)


def location(o, rng):
    if "foreign" in o:
        country, city, state = o["foreign"]
        return city, state, country
    city, prov = rng.choice(CITIES)
    if rng.random() < 0.45:
        city, prov = rng.choice([c for c in CITIES if c[1] in NEAR_PROVINCES])
    if o.get("no_place") == "both":
        return "", "", "IT"
    if o.get("no_place") == "city":
        return "", prov, "IT"
    return city, prov, "IT"


def generate():
    rng = random.Random(SEED)
    gen = Generator(SEED + 1)
    orders = build(gen, rng)
    messy(orders, gen, rng)
    assert len(orders) == sum(c for _, c in DAY_COUNTS)
    rng.shuffle(orders)
    # Buyer place left empty: 25 Italian single-ticket orders (plus the
    # Spanish one) have neither city nor province, 4 have no city.
    singles = [o for o in orders if len(o["rows"]) == 1 and "foreign" not in o]
    for i, o in enumerate(rng.sample(singles, 29)):
        o["no_place"] = "both" if i < 25 else "city"
    times = order_times(rng)
    t0 = times[0].replace(hour=0, minute=0, second=0)

    n_rows = sum(len(o["rows"]) for o in orders)
    formats = []
    for fmt, count in PHONE_FORMATS:
        formats += [fmt] * count
    assert len(formats) == n_rows - 1  # the Czech phone is the last one
    rng.shuffle(formats)

    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(HEADER)
    total = 0
    phone_seen = {}  # phone base -> first format used
    for o, t in zip(orders, times):
        sec = int((t - t0).total_seconds())
        order_id = ORDER_ID_BASE + sec * ORDER_ID_PER_SECOND + rng.randrange(ORDER_ID_PER_SECOND)
        att_id = ATTENDEE_ID_BASE + sec * ATTENDEE_ID_PER_SECOND
        city, state, country = location(o, rng)
        rows = list(enumerate(o["rows"]))
        if len(rows) > 1 and rng.random() < 0.4:
            rng.shuffle(rows)
        for i, r in rows:
            if o.get("czech_phone"):
                phone = "+420" + r["p"]["phone"][3:] + "%02d" % rng.randrange(100)
            else:
                # The same person (or a colleague who left the buyer's
                # number) often types the number the same way again.
                base = r["p"]["phone"]
                fmt = formats.pop()
                if base in phone_seen and phone_seen[base] != fmt \
                        and phone_seen[base] in formats and rng.random() < 0.6:
                    formats[formats.index(phone_seen[base])] = fmt
                    fmt = phone_seen[base]
                phone_seen.setdefault(base, fmt)
                phone = phone_text(base, fmt)
            barcode = "%d%d001" % (order_id, att_id + i)
            assert len(barcode) == 25
            bf, bl, be = o["buyer"]
            w.writerow([
                order_id, t.strftime("%Y-%m-%d %H:%M:%S"), r["first"], r["last"],
                r["email"], phone, EVENT_NAME, EVENT_ID, EVENT_DATE, EVENT_TIME,
                EVENT_TZ, EVENT_VENUE, "1", "", TICKET_TYPE, CURRENCY, PRICE,
                barcode, bf, bl, be, city, state, country, "", "", "", GUEST,
            ])
            total += 1
    totals = [""] * len(HEADER)
    totals[0] = "TOTALI"
    totals[HEADER.index("Quantità di biglietti")] = str(total)
    totals[HEADER.index("Prezzo del biglietto")] = PRICE
    w.writerow(totals)
    return out.getvalue().encode("utf-8")


CHECKIN_SHARE = 0.4
CHECKIN_SAME_ORDER = 0.85  # chance that each person of a checked-in order is there
CHECKIN_THURSDAY = 0.2     # share of the orders that check in on Thursday
UTC = datetime.timezone.utc
# Windows in UTC (Europe/Rome is UTC+1 in February): (start, end).
THURSDAY = (datetime.datetime(2027, 2, 25, 14, 30, tzinfo=UTC),
            datetime.datetime(2027, 2, 25, 18, 0, tzinfo=UTC))
FRIDAY = (datetime.datetime(2027, 2, 26, 7, 15, tzinfo=UTC),
          datetime.datetime(2027, 2, 26, 9, 30, tzinfo=UTC))
FRIDAY_PEAK = (datetime.datetime(2027, 2, 26, 8, 0, tzinfo=UTC),
               datetime.datetime(2027, 2, 26, 8, 45, tzinfo=UTC))
FRIDAY_PEAK_SHARE = 0.45
SAME_ORDER_GAP = (20, 150)  # seconds after the first person of the order
FIXED_IN = "michelececcarelli+eventi@example.net"
FIXED_OUT = "assistenza@bytesys.example.net"
SHARED_HOLDER_IN = "lucia.bianchi@linkwork.example.com"
SHARED_OTHER_IN = "sergio.vitali@cloudsys.example.org"


def make_checkins(data):
    """Check-in file (bytes) for the attendee export `data` (bytes)."""
    rng = random.Random(CHECKIN_SEED)
    lines = list(csv.reader(io.StringIO(data.decode("utf-8"))))
    col = {name: i for i, name in enumerate(lines[0])}
    people = []
    for pos, r in enumerate(lines[1:-1]):  # the last line is the total
        people.append({
            "pos": pos,
            "order": r[col["ID dell'ordine"]],
            "ordered": r[col["Data dell'ordine"]],
            "email": r[col["E-mail del partecipante"]].strip().lower(),
            "barcode": r[col["Numero codice a barre"]],
        })
    # Rows with the same email, earliest order first: the first one holds it.
    by_email = {}
    for p in sorted(people, key=lambda p: (p["ordered"], p["pos"])):
        by_email.setdefault(p["email"], []).append(p)
    orders = {}
    for p in people:
        orders.setdefault(p["order"], []).append(p)

    forced_in = [by_email[FIXED_IN][0], by_email[SHARED_HOLDER_IN][0],
                 by_email[SHARED_OTHER_IN][1]]
    forced_out = {p["barcode"] for p in by_email[FIXED_OUT]}
    forced_out |= {p["barcode"] for p in by_email[SHARED_HOLDER_IN][1:]}
    forced_out |= {p["barcode"] for p in by_email[SHARED_OTHER_IN] if p is not forced_in[2]}
    forced_bc = {p["barcode"] for p in forced_in}

    target = round(len(people) * CHECKIN_SHARE)
    order_ids = list(orders)
    rng.shuffle(order_ids)
    first = [p["order"] for p in forced_in]
    order_ids = first + [o for o in order_ids if o not in first]

    checkins = []
    for oid in order_ids:
        room = target - len(checkins)
        if room <= 0:
            break
        here = [p for p in orders[oid] if p["barcode"] not in forced_out
                and (p["barcode"] in forced_bc or rng.random() < CHECKIN_SAME_ORDER)]
        here.sort(key=lambda p: p["barcode"] not in forced_bc)  # forced ones first
        here = here[:room]
        if not here:
            continue
        if rng.random() < CHECKIN_THURSDAY:
            start, end = THURSDAY
        elif rng.random() < FRIDAY_PEAK_SHARE:
            start, end = FRIDAY_PEAK
        else:
            start, end = FRIDAY
        span = int((end - start).total_seconds()) - SAME_ORDER_GAP[1]
        t0 = start + datetime.timedelta(seconds=rng.randrange(span))
        for i, p in enumerate(here):
            gap = 0 if i == 0 else rng.randrange(*SAME_ORDER_GAP)
            checkins.append((t0 + datetime.timedelta(seconds=gap), p["barcode"]))

    done = {bc for _, bc in checkins}
    assert len(checkins) == target == len(done)
    assert forced_bc <= done and not forced_out & done
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["barcode", "checked_in_at"])
    for t, bc in sorted(checkins):
        w.writerow([bc, t.strftime("%Y-%m-%dT%H:%M:%SZ")])
    return out.getvalue().encode("utf-8")


def main():
    args = sys.argv[1:]
    if len(args) > 2:
        sys.exit("usage: make_sample.py [ATTENDEES.csv [CHECKINS.csv]]")
    data = generate()
    if not args:
        sys.stdout.buffer.write(data)
        return
    with open(args[0], "wb") as f:
        f.write(data)
    if len(args) == 2:
        with open(args[1], "wb") as f:
            f.write(make_checkins(data))


if __name__ == "__main__":
    main()
