"""Plausibilitätsprüfung für E-Mail-Adressen, an die die Instanz später schreibt.

Anlass: Die Nachfrage-Mail nach einer Demo ging an Adressen, die Besucher beim
Start eingetippt hatten — mit Tippfehlern in der Domain (`gmial.com`), an
Platzhalter (`test@test.de`) oder an Domains ohne Mailserver. Die Syntax
stimmte, `EmailStr` ließ sie durch, und Tage später lag ein Bounce im
Absenderpostfach. Der Besucher erfuhr nie, dass er sich vertippt hatte.

Geprüft wird, was sich ohne Kontakt zum Mailserver des Empfängers sicher sagen
lässt:

1. **Platzhalter** — reservierte Domains (RFC 2606/6761) und die üblichen
   Beispieldomains. Daran geht nie eine Mail.
2. **Wegwerfadressen** — kein Bounce, aber auch niemand, der die Nachfrage
   liest. Eine kleine Liste der bekannten Dienste, keine Vollständigkeit.
3. **Tippfehler** bei großen Anbietern — `gmial.com` → `gmail.com`. Das ist
   eine *Vermutung*: Auch `gmc.de` könnte echt sein. Deshalb kann der Besucher
   den Vorschlag ausschlagen (`bestaetigt`), und dann zählt nur noch Punkt 4.
4. **Mailserver** — die Domain braucht einen MX-Eintrag oder, ohne MX, eine
   A/AAAA-Adresse (RFC 5321, 5.1). Ein Null-MX (RFC 7505) heißt ausdrücklich
   „hier wird keine Mail angenommen".

Was **nicht** geprüft wird: ob das Postfach existiert. Das ginge nur über
`RCPT TO` am fremden Mailserver; die Antwort lügt oft (Catch-all,
Greylisting), und wer das massenhaft tut, landet auf Sperrlisten.

DNS-Störungen (Zeitüberschreitung, SERVFAIL) gelten als *unbekannt* und
lassen die Adresse durch: Ein hängender Resolver darf niemandem die Demo
verweigern. Abgelehnt wird nur auf eine eindeutige Antwort (NXDOMAIN, keine
Einträge, Null-MX).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import dns.asyncresolver
import dns.exception
import dns.resolver
from fastapi import HTTPException

from app.config import settings

logger = logging.getLogger(__name__)

# Frist je DNS-Abfrage — der Demo-Start wartet darauf.
DNS_FRIST_S = 3.0

# Reservierte TLDs (RFC 2606, 6761) und lokale Namen.
_RESERVIERTE_TLDS = {"test", "example", "invalid", "localhost", "local", "lan", "internal", "home"}

# Domains, die es gibt oder geben könnte, an denen aber niemand Post liest.
PLATZHALTER = {
    "example.com", "example.org", "example.net", "example.de",
    "beispiel.de", "beispiel.com", "muster.de", "mustermann.de", "musterfirma.de",
    "test.de", "test.com", "test.org", "test.net", "testmail.de",
    "domain.de", "domain.com", "foo.com", "foo.de", "bar.com", "bar.de",
    "asdf.de", "asdf.com", "irgendwas.de",
}

# Lokalteile, an die zwar zugestellt wird, die aber niemand liest.
_NIEMAND_LIEST = {"noreply", "no-reply", "donotreply", "do-not-reply", "nobody"}

WEGWERF = {
    "mailinator.com", "guerrillamail.com", "guerrillamail.de", "sharklasers.com",
    "10minutemail.com", "10minutemail.de", "temp-mail.org", "tempmail.com",
    "tempmail.de", "yopmail.com", "yopmail.fr", "trashmail.com", "trashmail.de",
    "trashmail.net", "wegwerfmail.de", "wegwerfmail.net", "wegwerfemail.de",
    "einrot.com", "spambog.com", "spambog.de", "maildrop.cc", "getnada.com",
    "dispostable.com", "throwawaymail.com", "mohmal.com", "emailondeck.com",
    "fakeinbox.com", "mytemp.email", "mailnesia.com", "spoofmail.de",
    "discard.email", "byom.de", "muell.email", "temp-mail.io",
}

# Große Anbieter, gegen die auf Tippfehler geprüft wird. Nur diese: Je länger
# die Liste, desto eher trifft der Abstand eine echte Firmendomain.
BEKANNT = (
    "gmail.com", "googlemail.com", "gmx.de", "gmx.net", "gmx.at", "gmx.ch",
    "gmx.com", "web.de", "t-online.de", "outlook.com", "outlook.de",
    "hotmail.com", "hotmail.de", "live.com", "live.de", "msn.com",
    "yahoo.com", "yahoo.de", "icloud.com", "me.com", "mac.com",
    "freenet.de", "posteo.de", "mailbox.org", "aol.com", "aol.de",
    "arcor.de", "online.de", "vodafone.de", "proton.me", "protonmail.com",
    "mail.de", "email.de", "kabelmail.de", "ewe.net", "bluewin.ch", "gmx.li",
)

# Häufige Fehler, die über den Abstand nicht (eindeutig) zu finden sind.
_BEKANNTE_FEHLER = {
    "gmail.de": "gmail.com",
    "googlemail.de": "googlemail.com",
    "gmail.con": "gmail.com",
    "gmail.co": "gmail.com",
    "gmai.com": "gmail.com",
    "gmail.cm": "gmail.com",
    "gmx.dee": "gmx.de",
    "gmx.d": "gmx.de",
    "web.d": "web.de",
    "webde.de": "web.de",
    "tonline.de": "t-online.de",
    "t-online.com": "t-online.de",
    "t-onlin.de": "t-online.de",
    "hotmail.con": "hotmail.com",
    "outlook.con": "outlook.com",
}


@dataclass(frozen=True)
class Befund:
    """Ergebnis der Prüfung. `ok` False heißt: so nicht annehmen."""

    ok: bool
    # Maschinenlesbar: platzhalter, wegwerf, niemand_liest, tippfehler, kein_mailserver
    grund: str | None = None
    # Text für den Besucher.
    meldung: str | None = None
    # Vollständige Adresse mit korrigierter Domain (nur bei tippfehler).
    vorschlag: str | None = None


OK = Befund(ok=True)


def _abstand(a: str, b: str) -> int:
    """Damerau-Levenshtein (Vertauschung benachbarter Zeichen zählt einfach)."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    d = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        d[i][0] = i
    for j in range(lb + 1):
        d[0][j] = j
    for i in range(1, la + 1):
        for j in range(1, lb + 1):
            kosten = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + kosten)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[la][lb]


def tippfehler_vorschlag(domain: str) -> str | None:
    """Die vermutlich gemeinte Domain eines großen Anbieters, sonst None."""
    domain = domain.lower()
    if domain in BEKANNT:
        return None
    if domain in _BEKANNTE_FEHLER:
        return _BEKANNTE_FEHLER[domain]
    name = domain.rsplit(".", 1)[0]
    # Genau ein Zeichen daneben, und zwar im Namen: Unterscheidet sich nur die
    # Endung, ist es oft ein echter Ableger (gmx.fr, yahoo.fr) — und eine
    # erfundene Endung (gmx.dr) fängt ohnehin die Mailserver-Prüfung.
    treffer = [
        b for b in BEKANNT
        if _abstand(domain, b) == 1 and b.rsplit(".", 1)[0] != name
    ]
    # Nur eindeutig — liegt ein Fehler zwischen zwei Anbietern, wird nicht geraten.
    return treffer[0] if len(treffer) == 1 else None


def statisch_pruefen(adresse: str, *, bestaetigt: bool = False) -> Befund:
    """Alles, was ohne Netz geht. `bestaetigt` übergeht nur den Tippfehler."""
    lokal, _, domain = adresse.strip().lower().rpartition("@")
    if not lokal or not domain:
        return Befund(False, "platzhalter", "Das ist keine vollständige E-Mail-Adresse.")

    tld = domain.rsplit(".", 1)[-1]
    if "." not in domain or tld in _RESERVIERTE_TLDS or domain in PLATZHALTER:
        return Befund(
            False, "platzhalter",
            f"„{domain}“ ist eine Beispieldomain — dort kommt keine Mail an.",
        )
    if domain in WEGWERF or any(domain.endswith("." + w) for w in WEGWERF):
        return Befund(
            False, "wegwerf",
            f"„{domain}“ ist ein Wegwerf-Postfach — die Adresse ist bald nicht mehr erreichbar.",
        )
    if lokal in _NIEMAND_LIEST:
        return Befund(
            False, "niemand_liest",
            f"An „{lokal}@…“ liest niemand mit.",
        )
    if not bestaetigt:
        vorschlag = tippfehler_vorschlag(domain)
        if vorschlag:
            korrigiert = f"{lokal}@{vorschlag}"
            return Befund(
                False, "tippfehler",
                f"Meintest du {korrigiert}?",
                vorschlag=korrigiert,
            )
    return OK


async def _hat_eintraege(resolver: dns.asyncresolver.Resolver, name: str, typ: str) -> bool | None:
    """True/False bei eindeutiger Antwort, None bei Störung."""
    try:
        antwort = await resolver.resolve(name, typ)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return False
    except (dns.exception.Timeout, dns.resolver.NoNameservers, dns.resolver.LifetimeTimeout):
        return None
    except dns.exception.DNSException as exc:
        logger.info("DNS-Abfrage %s %s gestört: %s", typ, name, exc)
        return None
    return bool(antwort)


async def domain_nimmt_mail_an(domain: str) -> bool | None:
    """Ob an diese Domain zugestellt werden kann.

    True: MX vorhanden (oder ohne MX eine Adresse). False: eindeutig nicht.
    None: DNS gestört — der Aufrufer behandelt das als „nicht entscheidbar".
    """
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = DNS_FRIST_S
    try:
        antwort = await resolver.resolve(domain, "MX")
    except dns.resolver.NXDOMAIN:
        return False
    except dns.resolver.NoAnswer:
        antwort = None
    except dns.exception.DNSException as exc:
        logger.info("MX-Abfrage für %s gestört: %s", domain, exc)
        return None
    if antwort is not None:
        # Null-MX (RFC 7505): ein einziger Eintrag mit Ziel „.“ — hier wird
        # ausdrücklich keine Mail angenommen.
        ziele = [str(r.exchange).rstrip(".") for r in antwort]
        return ziele != [""]
    # Kein MX: RFC 5321 fällt auf die Adresse der Domain zurück.
    a = await _hat_eintraege(resolver, domain, "A")
    if a:
        return True
    aaaa = await _hat_eintraege(resolver, domain, "AAAA")
    if aaaa:
        return True
    if a is None or aaaa is None:
        return None
    return False


def _kein_mailserver(domain: str) -> Befund:
    return Befund(
        False, "kein_mailserver",
        f"Für „{domain}“ gibt es keinen Mailserver — vermutlich ein Tippfehler in der Adresse.",
    )


async def pruefen(adresse: str, *, bestaetigt: bool = False) -> Befund:
    """Vollständige Prüfung. Abschaltbar über `EMAIL_PLAUSIBILITY_CHECK`."""
    if not settings.email_plausibility_check:
        return OK
    befund = statisch_pruefen(adresse, bestaetigt=bestaetigt)
    if not befund.ok:
        return befund
    domain = adresse.strip().lower().rpartition("@")[2]
    if await domain_nimmt_mail_an(domain) is False:
        return _kein_mailserver(domain)
    return OK


def als_detail(befund: Befund) -> dict:
    """Körper der 422 für eine abgewiesene Adresse — derselbe an jeder Stelle.

    `reason: "email"` sagt dem Formular, dass es korrigierbar ist (dort
    bleiben, Hinweis am Feld); `vorschlag` gibt es nur beim Tippfehler, und
    nur dann hilft ein erneuter Aufruf mit `email_bestaetigt`.
    """
    return {
        "message": befund.meldung,
        "reason": "email",
        "grund": befund.grund,
        "vorschlag": befund.vorschlag,
    }


async def pruefen_oder_abweisen(adresse: str, *, bestaetigt: bool = False) -> None:
    """Für Stellen, die ein Konto anlegen: 422 mit `als_detail`, sonst nichts.

    Angelegt wird ein Konto, damit an diese Adresse Zugangsdaten und Hinweise
    gehen — eine Adresse, an die nichts ankommt, legt ein Konto an, das
    niemand je erreicht, und jede Mail daran kommt als Bounce zurück.
    """
    befund = await pruefen(adresse, bestaetigt=bestaetigt)
    if not befund.ok:
        raise HTTPException(status_code=422, detail=als_detail(befund))


async def zustellbar(adresse: str) -> Befund:
    """Vor dem Versand an eine schon gespeicherte Adresse.

    Ohne Tippfehler-Vermutung — die hat der Besucher beim Start gesehen oder
    nicht; hier zählt nur, was sicher nicht ankommt.
    """
    return await pruefen(adresse, bestaetigt=True)
