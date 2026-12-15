#!/usr/bin/env python3
"""Generate synthetic Eventbrite attendees for tests and demos.

Every person, email, company, VAT number, order id, attendee id, barcode and
event id in the output is invented. The file has the shape of the JSON
written by tools/eventbrite_attendees.py (the Eventbrite API attendees, one
JSON array, listed by attendee id) and the shape of the real data: attendee
count, tickets per order, shared email addresses, order date spread, fill
rate of each field and a similar amount of messy input. The shape numbers
below were measured once on real data and written here by hand; this script
reads no input file.

Usage (from the repository root):

    python3 prototype/tools/make_sample.py > prototype/attendees.sample.json
    python3 prototype/tools/make_sample.py prototype/attendees.sample.json
    python3 prototype/tools/make_sample.py prototype/attendees.sample.json \
        prototype/checkins.sample.csv

The first two forms write the attendees only; the third also writes the
check-in file. The output is deterministic (fixed seeds, standard library
only): running it again gives the same bytes.

Each attendee has id, created (order time, RFC 3339 UTC), status, cancelled,
refunded, ticket_class_name, order_id, profile (name, email, company when
known), one barcode and the answers to the six questions the prototype reads
(role, VAT number, four consents); an unanswered question has no "answer"
key, as in the API. No phones, no city or province.

Check-ins (second file, optional): Eventbrite has no check-in column, so the
check-ins live in their own file and the attendee file stays a pure export.
Header "barcode,checked_in_at", one line per checked-in attendee: the
barcode of the attendee and the time in RFC 3339 UTC, sorted by
time. They are drawn from a separate random generator, so the attendee file
is the same with or without them. Cancelled attendees are never checked
in. Shape: 40% of the attending attendees, as if the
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
- companies come from the email's company subdomain (bytesys.example.net
  gives "Bytesys", plus a random legal form) or from the company words;
- VAT numbers are 11 random digits, 10% typed in a messy way;
- order ids are 11 digits from 10000000000 up, increasing with the order
  date; attendee ids are 11 digits from 20000000000 up; a barcode is
  order id + attendee id + "001" (25 digits), as in Eventbrite;
- the event id is the invented 13-digit 1000020270225.

Shape of the data (measured on the real export, then on the API output):
- 202 attending attendees in 165 orders, plus 7 cancelled single-ticket
  orders: 4 "Not Attending" (cancelled and refunded), 3 "Deleted";
- tickets per order: 146 x 1, 11 x 2, 3 x 3, 2 x 4, 1 x 5, 2 x 6;
- 17 email addresses (case-insensitive) are used by more than one attendee,
  50 attendees in all, group sizes 7, 6, 4, 4, 4, 3 and 11 x 2. Most groups
  are the same person registered more than once (in one order or in
  several); five groups are different people sharing one address (company
  mailbox); one group uses three spellings of the same address;
- order dates from 2026-10-20 to 2026-12-10, per-day counts below;
- 18% of attendees answered no question and have no company;
- role among the others: Tecnico 40%, Titolare 37%, Commerciale 23%;
- the consent questions were added on 2026-11-25: only attendees created
  from that day answer them. Privacy always "S\u00ec"; photo "Autorizzo"
  94%, marketing "Autorizzo" 88%, sponsor "Acconsento" 75%, otherwise the
  negative answer.
"""

import datetime
import json
import random
import re
import sys
import unicodedata
import zoneinfo

SEED = 20270225
CHECKIN_SEED = SEED + 1  # separate stream: the attendee file does not depend on it

# Constant values of the event (same for every attendee).
EVENT_ID = "1000020270225"  # invented, 13 digits like the real one
TICKET_TYPE = "Meeting Eroi Digitali"
TICKET_CLASS_ID = "1000000001"  # invented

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

MOBILE_PREFIXES = [
    "320", "328", "329", "333", "335", "338", "339", "340", "342", "345",
    "346", "347", "348", "349", "366", "380", "388", "389", "391", "392",
    "393",
]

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
            # Not written any more, but drawn so that the random stream, and
            # with it every name and email, stays as it was.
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
    def buyer_and_colleagues(n, initials=0, private=0):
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
                rows.append(row(c))
            return [order(buyer_of(b), rows)]
        return build_it

    for i in range(8):
        blocks.append((False, 1, buyer_and_colleagues(2, initials=1 if i < 2 else 0)))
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


# ---- fields that only the Eventbrite API carries ---------------------------
#
# Shares measured on the real API output (213 attendees, 2026-12-15).

EXTRA_SEED = SEED + 2  # own stream: the people above do not depend on it
ROME = zoneinfo.ZoneInfo("Europe/Rome")
NO_ANSWERS_SHARE = 0.18  # answered nothing and have no company
ROLES = [("Tecnico", 40), ("Titolare", 37), ("Commerciale", 23)]
VAT_MESSY_SHARE = 0.10
VAT_MESSY = ["0", "IT{}", "IT {}", "RSSMRA80A01H501U", "personale", "{} "]
CONSENTS_FROM = datetime.datetime(2026, 11, 25)  # questions added that day
COMPANY_SUFFIXES = ["Srl", "S.r.l.", "Spa", "Snc", "Sas", ""]
# Cancelled attendees added on top: (status, cancelled, refunded, count).
CANCELLED = [("Not Attending", True, True, 4), ("Deleted", True, False, 3)]

# Custom questions, with the ids and texts of the real form (not personal).
Q_ROLE = ("324124247", "Ruolo aziendale", "multiple_choice")
Q_VAT = ("324124248", "P.IVA Aziendale / personale", "text")
Q_PRIVACY = ("324896668", "Ho preso visione dell’Informativa Privacy su "
             "https://www.nethesis.it/info/informativa-meeting", "multiple_choice")
Q_PHOTO = ("324896716", "Autorizzo Nethesis alla raccolta e utilizzo delle mie "
           "immagini raccolte durante l’evento per le finalità di cui "
           "all’informativa privacy (finalità e)", "multiple_choice")
Q_MARKETING = ("324896743", "Accetto di ricevere comunicazioni commerciali da "
               "Nethesis, con tracciamento delle interazioni tramite tracking "
               "pixel, come da Informativa (finalità b e c).", "multiple_choice")
Q_SPONSOR = ("324896768", "Acconsento che Nethesis possa comunicare dati a TERZI "
             "per finalità commerciali e di marketing da parte di questi "
             "ultimi (finalità d).", "multiple_choice")
QUESTIONS = [Q_ROLE, Q_VAT, Q_PRIVACY, Q_PHOTO, Q_MARKETING, Q_SPONSOR]
# (question, positive answer, negative answer, share of positive answers)
CONSENTS = [
    (Q_PRIVACY, "Sì", None, 1.0),
    (Q_PHOTO, "Autorizzo", "Non autorizzo", 0.94),
    (Q_MARKETING, "Autorizzo", "Non autorizzo", 0.88),
    (Q_SPONSOR, "Acconsento", "Non acconsento", 0.75),
]


def company_name(domain, rng):
    """An invented company name, from the email domain when it is a company's."""
    if is_webmail(domain):
        words = rng.choice(COMPANY_HEADS) + rng.choice(COMPANY_TAILS)
    else:
        words = domain.split(".")[0].replace("-", " ")
    name = " ".join(w[:1].upper() + w[1:] for w in words.split())
    suffix = rng.choice(COMPANY_SUFFIXES)
    return (name + " " + suffix).strip()


def vat_number(rng):
    digits = "%011d" % rng.randrange(10 ** 11)
    if rng.random() < VAT_MESSY_SHARE:
        return rng.choice(VAT_MESSY).format(digits)
    return digits


def utc_text(local):
    """A naive Europe/Rome time as Eventbrite gives it: RFC 3339 UTC with Z."""
    return local.replace(tzinfo=ROME).astimezone(datetime.timezone.utc) \
        .strftime("%Y-%m-%dT%H:%M:%SZ")


def attendee(att_id, order_id, local_time, first, last, email):
    created = utc_text(local_time)
    return {
        "id": str(att_id),
        "changed": created,
        "created": created,
        "quantity": 1,
        "ticket_class_id": TICKET_CLASS_ID,
        "ticket_class_name": TICKET_TYPE,
        "profile": {"first_name": first, "last_name": last,
                    "name": first + " " + last, "email": email},
        "barcodes": [{
            "barcode": "%d%d001" % (order_id, att_id),
            "status": "unused", "checkin_type": 0,
            "created": created, "changed": created, "is_printed": False,
        }],
        "answers": [{"question_id": q, "question": text, "type": kind}
                    for q, text, kind in QUESTIONS],
        "checked_in": False,
        "cancelled": False,
        "refunded": False,
        "status": "Attending",
        "event_id": EVENT_ID,
        "order_id": str(order_id),
        "_local": local_time,  # removed before writing
    }


def answer(a, question, value):
    for q in a["answers"]:
        if q["question_id"] == question[0]:
            q["answer"] = value


def fill_answers(attendees, rng):
    """Company, role, VAT number and consents, in the measured shares."""
    silent = set(rng.sample(range(len(attendees)), round(len(attendees) * NO_ANSWERS_SHARE)))
    roles, weights = zip(*ROLES)
    for i, a in enumerate(attendees):
        if i in silent:
            continue
        domain = a["profile"]["email"].strip().split("@")[1].lower()
        a["profile"]["company"] = company_name(domain, rng)
        answer(a, Q_ROLE, rng.choices(roles, weights)[0])
        answer(a, Q_VAT, vat_number(rng))
        if a["_local"] >= CONSENTS_FROM:
            for question, yes, no, share in CONSENTS:
                answer(a, question, yes if rng.random() < share else no)


def cancelled_attendees(gen, rng, times, used_ids):
    """New single-ticket orders, then cancelled on Eventbrite."""
    out = []
    t0 = times[0].replace(hour=0, minute=0, second=0)
    for status, cancelled, refunded, count in CANCELLED:
        for _ in range(count):
            t = rng.choice(times) + datetime.timedelta(minutes=rng.randrange(1, 59))
            sec = int((t - t0).total_seconds())
            att_id = ATTENDEE_ID_BASE + sec * ATTENDEE_ID_PER_SECOND + 11
            assert att_id not in used_ids
            used_ids.add(att_id)
            order_id = ORDER_ID_BASE + sec * ORDER_ID_PER_SECOND + 71
            p = gen.person(gen.company())
            a = attendee(att_id, order_id, t, p["first"], p["last"], p["email"])
            a.update(status=status, cancelled=cancelled, refunded=refunded)
            out.append(a)
    return out


def generate():
    rng = random.Random(SEED)
    gen = Generator(SEED + 1)
    orders = build(gen, rng)
    messy(orders, gen, rng)
    assert len(orders) == sum(c for _, c in DAY_COUNTS)
    rng.shuffle(orders)
    times = order_times(rng)
    t0 = times[0].replace(hour=0, minute=0, second=0)

    attendees = []
    used_ids = set()
    for o, t in zip(orders, times):
        sec = int((t - t0).total_seconds())
        order_id = ORDER_ID_BASE + sec * ORDER_ID_PER_SECOND + rng.randrange(ORDER_ID_PER_SECOND)
        att_id = ATTENDEE_ID_BASE + sec * ATTENDEE_ID_PER_SECOND
        for i, r in enumerate(o["rows"]):
            used_ids.add(att_id + i)
            attendees.append(attendee(att_id + i, order_id, t, r["first"], r["last"], r["email"]))
            assert len(attendees[-1]["barcodes"][0]["barcode"]) == 25

    extra = random.Random(EXTRA_SEED)
    attendees += cancelled_attendees(gen, extra, times, used_ids)
    fill_answers(attendees, extra)
    attendees.sort(key=lambda a: int(a["id"]))  # the API lists them by id
    check_shape(attendees)
    for a in attendees:
        del a["_local"]
    return (json.dumps(attendees, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def check_shape(attendees):
    n = len(attendees)
    assert n == 202 + sum(c for *_, c in CANCELLED), n
    assert len({a["id"] for a in attendees}) == n
    assert len({a["barcodes"][0]["barcode"] for a in attendees}) == n
    for a in attendees:
        assert re.search(r"@([a-z0-9-]+\.)?example\.(com|net|org)$", a["profile"]["email"].strip().lower())

    def answered(a, q):
        return any(x["question_id"] == q[0] and "answer" in x for x in a["answers"])
    with_company = sum("company" in a["profile"] for a in attendees)
    assert with_company == n - round(n * NO_ANSWERS_SHARE)
    assert all(answered(a, Q_ROLE) == ("company" in a["profile"]) for a in attendees)
    consents = [a for a in attendees if answered(a, Q_PRIVACY)]
    assert len(consents) >= 10, len(consents)
    assert all(a["_local"] >= CONSENTS_FROM for a in consents)
    assert sum(a["cancelled"] for a in attendees) == sum(c for *_, c in CANCELLED)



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
    """Check-in file (bytes) for the attendee JSON `data` (bytes)."""
    rng = random.Random(CHECKIN_SEED)
    everyone = []
    for a in json.loads(data):
        everyone.append({
            "id": int(a["id"]),
            "order": a["order_id"],
            "created": a["created"],
            "email": a["profile"]["email"].strip().lower(),
            "barcode": a["barcodes"][0]["barcode"],
            "cancelled": a["cancelled"] or a["refunded"]
                         or a["status"] in ("Not Attending", "Deleted"),
        })
    # Attendees with the same email, earliest first: the first one holds it.
    by_email = {}
    for p in sorted(everyone, key=lambda p: (p["created"], p["id"])):
        by_email.setdefault(p["email"], []).append(p)
    people = [p for p in everyone if not p["cancelled"]]  # never checked in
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
    lines = ["barcode,checked_in_at"]
    for t, bc in sorted(checkins):
        lines.append(bc + "," + t.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return ("\n".join(lines) + "\n").encode("utf-8")


def main():
    args = sys.argv[1:]
    if len(args) > 2:
        sys.exit("usage: make_sample.py [ATTENDEES.json [CHECKINS.csv]]")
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
