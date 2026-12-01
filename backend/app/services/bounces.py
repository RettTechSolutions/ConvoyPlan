"""Bounce-Auswertung: Rückläufer im Absenderpostfach lesen, Adressen sperren.

Anlass: Im Absenderpostfach lagen regelmäßig „Undelivered Mail Returned to
Sender". Die Plausibilitätsprüfung (`email_plausibel.py`) fängt kaputte
Domains ab, aber nicht ein falsches Postfach bei einem echten Anbieter
(`max.musterman@gmail.com`). Das erfährt man nur vom Mailserver des Empfängers,
und der antwortet mit einem Rückläufer an den Absender. Diesen liest die
Instanz hier per IMAP und sperrt die Adresse (`EmailSperre`), damit nicht jede
weitere Mail denselben Rückläufer erzeugt.

Vier Regeln:

1. **Nur lesen.** Das Absenderpostfach ist oft das Postfach eines Menschen.
   Geöffnet wird mit `EXAMINE` (schreibgeschützt), abgerufen mit `BODY.PEEK` —
   nichts wird als gelesen markiert, verschoben oder gelöscht. Wie weit gelesen
   wurde, merkt sich die Instanz über UIDVALIDITY und die letzte UID.
2. **Nur Rückläufer nach RFC 3464** (`multipart/report; report-type=
   delivery-status`), und darin nur `Action: failed` mit Status 5.x.x.
   „Delayed Mail" und 4.x.x sind vorübergehend; ein volles Postfach heute
   ist morgen vielleicht leer.
3. **Nur zu Mails von ConvoyPlan.** Jede Mail trägt `X-ConvoyPlan-Ref`, ein
   HMAC über die Empfängeradresse (`referenz`). Ein Rückläufer zählt nur, wenn
   der mitgeschickte Originalkopf diese Kopfzeile trägt und sie zur
   zurückgewiesenen Adresse passt. Sonst sperrte ein Rückläufer zu einer Mail,
   die ein Mensch aus demselben Postfach geschrieben hat, eine Adresse in
   ConvoyPlan — und ein gefälschter Rückläufer jede beliebige.
4. **Fehler sind kein Ausfall.** Ein nicht erreichbarer IMAP-Server wird
   vermerkt (`imap.letzter_fehler`, im Admin-Portal sichtbar) und beim
   nächsten Durchgang erneut versucht; der Versand selbst hängt nicht daran.
"""

from __future__ import annotations

import asyncio
import email
import email.utils
import hashlib
import hmac
import imaplib
import logging
import re
import ssl
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email import policy
from email.message import Message

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.email_sperre import EmailSperre
from app.models.settings import SystemSetting
from app.services.crypto import decrypt_secret, encrypt_secret

logger = logging.getLogger(__name__)

KOPFZEILE = "X-ConvoyPlan-Ref"

# Beim ersten Durchgang (oder nach geänderter UIDVALIDITY) so weit zurück.
ERSTER_BLICK_TAGE = 30
# Höchstens so viele Rückläufer je Durchgang vollständig abrufen; der Rest
# folgt im nächsten. Ein Postfach mit tausend alten Rückläufern soll den
# Retention-Lauf nicht minutenlang aufhalten.
MAX_JE_DURCHGANG = 200
# Kopfzeilen werden in Blöcken dieser Größe vorgeprüft.
BLOCK = 100
FRIST_S = 30

IMAP_SCHLUESSEL = (
    "imap.host", "imap.port", "imap.username", "imap.password",
    "imap.use_tls", "imap.folder",
)
STAND_SCHLUESSEL = (
    "imap.uidvalidity", "imap.last_uid", "imap.letzter_lauf",
    "imap.letzter_fehler", "imap.letzte_sperren",
)


# ── Kopfzeile an ausgehenden Mails ───────────────────────────────────────────

def referenz(adresse: str) -> str:
    """HMAC über die Empfängeradresse — der Nachweis, dass die Mail von hier kam.

    Kein Zufallswert: Dann müsste jede verschickte Mail gespeichert werden, um
    den Rückläufer zuzuordnen. Kein Klartext: Ein gefälschter Rückläufer soll
    keine Adresse sperren können, zu der nie eine Mail ging.
    """
    nachricht = f"bounce:{adresse.strip().lower()}".encode()
    return hmac.new(settings.jwt_secret.encode(), nachricht, hashlib.sha256).hexdigest()[:32]


# ── Rückläufer auswerten (ohne Netz) ─────────────────────────────────────────

@dataclass(frozen=True)
class Ruecklaeufer:
    email: str
    status: str
    diagnose: str | None


def _adresse(feld: str | None) -> str | None:
    """`rfc822; Max@Example.de` → `max@example.de`."""
    if not feld:
        return None
    wert = str(feld).split(";", 1)[-1].strip().strip("<>").strip().lower()
    return wert if "@" in wert else None


def _originalkopf(teil: Message) -> Message | None:
    typ = teil.get_content_type()
    if typ == "text/rfc822-headers":
        try:
            text = teil.get_content()
        except (LookupError, KeyError):
            text = teil.get_payload(decode=True).decode("utf-8", "replace")
        return email.message_from_string(text, policy=policy.default)
    if typ == "message/rfc822":
        innen = teil.get_payload()
        if isinstance(innen, list) and innen:
            return innen[0]
        if isinstance(innen, Message):
            return innen
    return None


def _bericht(roh: bytes) -> tuple[Message, list[Message], Message | None] | None:
    """Zerlegt einen Bericht nach RFC 3464 — `None`, wenn die Mail keiner ist."""
    try:
        nachricht = email.message_from_bytes(roh, policy=policy.default)
    except Exception:  # noqa: BLE001 — eine kaputte Mail hält den Durchgang nicht auf
        return None
    if nachricht.get_content_type() != "multipart/report":
        return None
    if (nachricht.get_param("report-type") or "").lower() != "delivery-status":
        return None

    bloecke: list[Message] = []
    kopf: Message | None = None
    for teil in nachricht.iter_parts():
        typ = teil.get_content_type()
        if typ == "message/delivery-status":
            inhalt = teil.get_payload()
            if isinstance(inhalt, list):
                bloecke = inhalt
        elif kopf is None:
            kopf = _originalkopf(teil)
    return nachricht, bloecke, kopf


def _endgueltige(bloecke: list[Message]):
    """Je endgültig gescheitertem Empfänger: (Adressen, Status, Diagnose)."""
    # Der erste Block gilt der Nachricht, die übrigen je einem Empfänger.
    for block in bloecke[1:] if len(bloecke) > 1 else bloecke:
        aktion = str(block.get("Action", "")).strip().lower()
        status = str(block.get("Status", "")).strip().split(" ", 1)[0]
        if aktion != "failed" or not status.startswith("5."):
            continue
        kandidaten = [
            a for a in (_adresse(block.get("Final-Recipient")), _adresse(block.get("Original-Recipient")))
            if a
        ]
        diagnose = block.get("Diagnostic-Code")
        diagnose = str(diagnose).split(";", 1)[-1].strip()[:500] if diagnose else None
        yield kandidaten, status[:16], diagnose


def auswerten(roh: bytes) -> list[Ruecklaeufer]:
    """Endgültige Rückläufer aus einer Mail — leer, wenn sie keiner ist."""
    bericht = _bericht(roh)
    if bericht is None:
        return []
    _, bloecke, kopf = bericht

    # Ohne mitgeschickten Originalkopf lässt sich nicht belegen, dass die Mail
    # von ConvoyPlan kam — dann lieber nichts sperren.
    if kopf is None:
        return []
    refs = {str(r).strip() for r in kopf.get_all(KOPFZEILE, [])}
    if not refs:
        return []

    funde: list[Ruecklaeufer] = []
    for kandidaten, status, diagnose in _endgueltige(bloecke):
        for kandidat in kandidaten:
            if referenz(kandidat) in refs:
                funde.append(Ruecklaeufer(kandidat, status, diagnose))
                break
    return funde


# ── Altbestand: Rückläufer zu Mails von vor der Kopfzeile ────────────────────
#
# `X-ConvoyPlan-Ref` gibt es erst seit #790. Die Rückläufer davor liegen im
# Postfach und belegen nichts — Regel 3 verwirft sie zu Recht. Einmal von Hand
# angestoßen (Admin-Portal, mit Vorschau) dürfen sie trotzdem sperren, unter
# drei Ersatzbedingungen statt der Kopfzeile:
#
# - Der Originalkopf ist mitgeschickt und trägt **keine** Kopfzeile. Trägt er
#   eine, gilt die gewöhnliche Regel; eine unpassende sperrt auch hier nicht.
# - Er kam vom eingestellten Absender (`smtp.from_email`, sonst der
#   SMTP-Benutzer).
# - Die zurückgewiesene Adresse kennt ConvoyPlan (Konto oder Demo-Anfrage,
#   `bekannte_adressen`). Ein gefälschter Rückläufer sperrt so höchstens eine
#   Adresse, an die ConvoyPlan ohnehin schreibt — nie eine beliebige.
#
# Der Stand des stündlichen Abrufs bleibt dabei unberührt.

ALTBESTAND_TAGE = 365
MAX_ALTBESTAND = 500


@dataclass(frozen=True)
class Altfund:
    email: str
    status: str
    diagnose: str | None
    datum: datetime | None


def _absenderadresse(feld) -> str | None:
    if not feld:
        return None
    _, adresse = email.utils.parseaddr(str(feld))
    adresse = adresse.strip().lower()
    return adresse or None


def auswerten_altbestand(roh: bytes, absender: str) -> list[Altfund]:
    """Endgültige Rückläufer ohne Kopfzeile zu Mails dieses Absenders.

    Ob die Adresse bekannt ist, prüft der Aufrufer (`altbestand`) — hier ohne
    Datenbank.
    """
    bericht = _bericht(roh)
    if bericht is None:
        return []
    nachricht, bloecke, kopf = bericht
    if kopf is None or kopf.get_all(KOPFZEILE):
        return []
    if not absender or _absenderadresse(kopf.get("From")) != absender.strip().lower():
        return []

    datum = None
    try:
        datum = email.utils.parsedate_to_datetime(str(nachricht.get("Date", "")))
    except (TypeError, ValueError, IndexError):
        datum = None
    if datum is not None and datum.tzinfo is None:
        datum = datum.replace(tzinfo=timezone.utc)

    # Im Originalkopf steht der Empfänger; nur der zählt, nicht eine Adresse,
    # die der Bericht sich ausdenkt.
    empfaenger = {
        a.strip().lower() for _, a in email.utils.getaddresses(
            [str(v) for v in (kopf.get_all("To", []) + kopf.get_all("Cc", []))]
        ) if a
    }
    funde: list[Altfund] = []
    for kandidaten, status, diagnose in _endgueltige(bloecke):
        for kandidat in kandidaten:
            if kandidat in empfaenger:
                funde.append(Altfund(kandidat, status, diagnose, datum))
                break
    return funde


# ── Einstellungen und Stand ──────────────────────────────────────────────────

async def _lesen(db: AsyncSession, schluessel: tuple[str, ...]) -> dict[str, str]:
    result = await db.execute(select(SystemSetting).where(SystemSetting.key.in_(schluessel)))
    return {r.key: r.value for r in result.scalars().all()}


async def _schreiben(db: AsyncSession, werte: dict[str, str]) -> None:
    vorhanden = {
        r.key: r for r in (
            await db.execute(select(SystemSetting).where(SystemSetting.key.in_(list(werte))))
        ).scalars().all()
    }
    for key, value in werte.items():
        if key in vorhanden:
            vorhanden[key].value = value
        else:
            db.add(SystemSetting(key=key, value=value))


@dataclass
class Zugang:
    host: str
    port: int
    username: str
    password: str
    use_tls: str
    folder: str


async def zugang(db: AsyncSession) -> Zugang | None:
    """Der IMAP-Zugang, `None` ohne Host.

    Benutzer und Passwort fallen auf die des SMTP-Zugangs zurück — meist ist es
    dasselbe Postfach, und die Rückläufer gehen an den Absender.
    """
    cfg = await _lesen(db, IMAP_SCHLUESSEL + ("smtp.username", "smtp.password"))
    host = cfg.get("imap.host", "").strip()
    if not host:
        return None
    passwort = ""
    if cfg.get("imap.password"):
        try:
            passwort = decrypt_secret(cfg["imap.password"])
        except Exception:  # noqa: BLE001 — anderer Schlüssel, kaputter Wert
            logger.warning("IMAP-Passwort nicht lesbar — bitte neu eingeben.")
    use_tls = cfg.get("imap.use_tls", "ssl").strip().lower() or "ssl"
    return Zugang(
        host=host,
        port=int(cfg.get("imap.port") or (993 if use_tls == "ssl" else 143)),
        username=cfg.get("imap.username", "").strip() or cfg.get("smtp.username", "").strip(),
        password=passwort or cfg.get("smtp.password", ""),
        use_tls=use_tls,
        folder=cfg.get("imap.folder", "").strip() or "INBOX",
    )


async def einstellungen_speichern(db: AsyncSession, werte: dict[str, str], passwort: str | None) -> None:
    """Speichert den Zugang; `passwort=None` oder leer lässt das bisherige stehen.

    Das Passwort liegt verschlüsselt (`services/crypto.py`), wie MFA-Geheimnisse.
    Ändern sich Host, Benutzer oder Ordner, fängt der Stand von vorn an — eine
    UID gilt nur in ihrem Postfach.
    """
    alt = await _lesen(db, IMAP_SCHLUESSEL)
    neu = dict(werte)
    if passwort:
        neu["imap.password"] = encrypt_secret(passwort)
    if any(alt.get(k, "") != neu.get(k, "") for k in ("imap.host", "imap.username", "imap.folder")):
        neu["imap.uidvalidity"] = ""
        neu["imap.last_uid"] = ""
    await _schreiben(db, neu)
    await db.commit()


async def stand(db: AsyncSession) -> dict[str, str]:
    return await _lesen(db, STAND_SCHLUESSEL)


# ── Abrufen (synchron, im Thread) ────────────────────────────────────────────

@dataclass
class Abruf:
    uidvalidity: str
    letzte_uid: int
    mails: list[bytes] = field(default_factory=list)


_UID = re.compile(rb"UID (\d+)")


def _verbinden(z: Zugang) -> imaplib.IMAP4:
    kontext = ssl.create_default_context()
    if z.use_tls == "ssl":
        return imaplib.IMAP4_SSL(z.host, z.port, ssl_context=kontext, timeout=FRIST_S)
    verbindung = imaplib.IMAP4(z.host, z.port, timeout=FRIST_S)
    if z.use_tls == "starttls":
        verbindung.starttls(ssl_context=kontext)
    return verbindung


def _pruefen(antwort: tuple[str, list]) -> list:
    typ, daten = antwort
    if typ != "OK":
        raise imaplib.IMAP4.error(f"IMAP antwortet {typ}: {daten!r}"[:200])
    return daten


def _berichte_finden(verbindung: imaplib.IMAP4, uids: list[int]) -> list[int]:
    """Die UIDs, deren Content-Type `multipart/report` ist — nur der Kopf, mit PEEK."""
    kandidaten: list[int] = []
    for i in range(0, len(uids), BLOCK):
        menge = ",".join(str(u) for u in uids[i:i + BLOCK])
        antwort = _pruefen(verbindung.uid(
            "FETCH", menge, "(UID BODY.PEEK[HEADER.FIELDS (CONTENT-TYPE)])"
        ))
        for eintrag in antwort:
            if not isinstance(eintrag, tuple):
                continue
            treffer = _UID.search(eintrag[0])
            if treffer and b"multipart/report" in eintrag[1].lower():
                kandidaten.append(int(treffer.group(1)))
    return sorted(kandidaten)


def _voll_holen(verbindung: imaplib.IMAP4, uids: list[int]) -> list[bytes]:
    mails: list[bytes] = []
    for uid in uids:
        antwort = _pruefen(verbindung.uid("FETCH", str(uid), "(BODY.PEEK[])"))
        for eintrag in antwort:
            if isinstance(eintrag, tuple):
                mails.append(eintrag[1])
                break
    return mails


def abholen(z: Zugang, uidvalidity: str, letzte_uid: int) -> Abruf:
    """Neue Rückläufer-Kandidaten seit `letzte_uid`, schreibgeschützt."""
    verbindung = _verbinden(z)
    try:
        _pruefen(verbindung.login(z.username, z.password))
        _pruefen(verbindung.select(f'"{z.folder}"', readonly=True))
        _, werte = verbindung.response("UIDVALIDITY")
        uv = (werte[0] or b"").decode() if werte and werte[0] else ""

        if uv and uv == uidvalidity and letzte_uid > 0:
            daten = _pruefen(verbindung.uid("SEARCH", None, f"UID {letzte_uid + 1}:*"))
        else:
            seit = (datetime.now(timezone.utc) - timedelta(days=ERSTER_BLICK_TAGE)).strftime("%d-%b-%Y")
            daten = _pruefen(verbindung.uid("SEARCH", None, f"SINCE {seit}"))
            letzte_uid = 0
        # `n:*` liefert auch dann die letzte Mail, wenn es keine neuere gibt.
        uids = sorted(int(u) for u in (daten[0] or b"").split() if int(u) > letzte_uid)
        if not uids:
            return Abruf(uv, letzte_uid)

        kandidaten = _berichte_finden(verbindung, uids)

        # Nur bis zur letzten vollständig behandelten UID weiterrücken: was über
        # die Obergrenze hinaus liegt, kommt im nächsten Durchgang.
        if len(kandidaten) > MAX_JE_DURCHGANG:
            kandidaten = kandidaten[:MAX_JE_DURCHGANG]
            bis = kandidaten[-1]
        else:
            bis = uids[-1]

        mails = _voll_holen(verbindung, kandidaten)
        return Abruf(uv, bis, mails)
    finally:
        try:
            verbindung.logout()
        except Exception:  # noqa: BLE001
            pass


def abholen_altbestand(z: Zugang, tage: int = ALTBESTAND_TAGE) -> list[bytes]:
    """Alle Berichte der letzten `tage`, schreibgeschützt, ohne Stand.

    Die jüngsten zuerst, gedeckelt durch `MAX_ALTBESTAND`.
    """
    verbindung = _verbinden(z)
    try:
        _pruefen(verbindung.login(z.username, z.password))
        _pruefen(verbindung.select(f'"{z.folder}"', readonly=True))
        seit = (datetime.now(timezone.utc) - timedelta(days=tage)).strftime("%d-%b-%Y")
        daten = _pruefen(verbindung.uid("SEARCH", None, f"SINCE {seit}"))
        uids = sorted(int(u) for u in (daten[0] or b"").split())
        kandidaten = _berichte_finden(verbindung, uids)[-MAX_ALTBESTAND:]
        return _voll_holen(verbindung, kandidaten)
    finally:
        try:
            verbindung.logout()
        except Exception:  # noqa: BLE001
            pass


def verbindung_testen(z: Zugang) -> None:
    """Anmelden und den Ordner öffnen — wirft mit Begründung, wenn es nicht geht."""
    verbindung = _verbinden(z)
    try:
        _pruefen(verbindung.login(z.username, z.password))
        _pruefen(verbindung.select(f'"{z.folder}"', readonly=True))
    finally:
        try:
            verbindung.logout()
        except Exception:  # noqa: BLE001
            pass


def fehlertext(exc: BaseException) -> str:
    """Kurz und ohne Zugangsdaten — landet im Admin-Portal."""
    if isinstance(exc, ssl.SSLError):
        return "TLS-Fehler beim Verbinden mit dem IMAP-Server"
    if isinstance(exc, (TimeoutError, OSError)) and not isinstance(exc, imaplib.IMAP4.error):
        return f"IMAP-Server nicht erreichbar ({type(exc).__name__})"
    text = str(exc).replace("\r", " ").replace("\n", " ")
    return f"IMAP: {text}"[:200]


# ── Sperrliste ───────────────────────────────────────────────────────────────

async def ist_gesperrt(db: AsyncSession, adresse: str) -> EmailSperre | None:
    result = await db.execute(
        select(EmailSperre).where(EmailSperre.email == adresse.strip().lower())
    )
    return result.scalar_one_or_none()


async def sperren(db: AsyncSession, fund: Ruecklaeufer) -> None:
    jetzt = datetime.now(timezone.utc)
    zeile = await ist_gesperrt(db, fund.email)
    if zeile is None:
        db.add(EmailSperre(
            email=fund.email, status=fund.status, diagnose=fund.diagnose,
            erstmals_at=jetzt, zuletzt_at=jetzt, anzahl=1,
        ))
        await db.flush()
        return
    zeile.status = fund.status
    zeile.diagnose = fund.diagnose
    zeile.zuletzt_at = jetzt
    zeile.anzahl = (zeile.anzahl or 0) + 1


async def alte_sperren_loeschen(db: AsyncSession, max_age_days: int) -> int:
    grenze = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    result = await db.execute(delete(EmailSperre).where(EmailSperre.zuletzt_at < grenze))
    return result.rowcount or 0


# ── Ein Durchgang ────────────────────────────────────────────────────────────

async def durchgang(db: AsyncSession, *, holen=abholen) -> dict:
    """Postfach lesen, Rückläufer sperren, Stand merken. Committet selbst.

    Gibt `{"konfiguriert": bool, "gesperrt": int, "fehler": str | None}` zurück.
    """
    z = await zugang(db)
    if z is None:
        return {"konfiguriert": False, "gesperrt": 0, "fehler": None}

    bisher = await stand(db)
    try:
        letzte = int(bisher.get("imap.last_uid") or 0)
    except ValueError:
        letzte = 0
    jetzt = datetime.now(timezone.utc).isoformat()

    try:
        abruf = await asyncio.to_thread(holen, z, bisher.get("imap.uidvalidity", ""), letzte)
    except Exception as exc:  # noqa: BLE001 — vermerken, nächster Durchgang versucht es erneut
        text = fehlertext(exc)
        logger.warning("Bounce-Auswertung: %s", text)
        await _schreiben(db, {"imap.letzter_lauf": jetzt, "imap.letzter_fehler": text})
        await db.commit()
        return {"konfiguriert": True, "gesperrt": 0, "fehler": text}

    gesperrt = 0
    for roh in abruf.mails:
        for fund in auswerten(roh):
            await sperren(db, fund)
            gesperrt += 1
            logger.info("Adresse %s nach Rückläufer gesperrt (%s)", fund.email, fund.status)

    await _schreiben(db, {
        "imap.uidvalidity": abruf.uidvalidity,
        "imap.last_uid": str(abruf.letzte_uid),
        "imap.letzter_lauf": jetzt,
        "imap.letzter_fehler": "",
        "imap.letzte_sperren": str(gesperrt),
    })
    await db.commit()
    return {"konfiguriert": True, "gesperrt": gesperrt, "fehler": None}


# ── Altbestand: Vorschau und Sperren ─────────────────────────────────────────

class AltbestandFehler(Exception):
    """Nicht eingerichtet (400) oder nicht erreichbar (502) — der Text geht ins Portal."""

    def __init__(self, text: str, status_code: int = 400):
        super().__init__(text)
        self.status_code = status_code


@dataclass
class AltbestandEintrag:
    email: str
    status: str
    diagnose: str | None
    zuletzt: datetime | None
    anzahl: int
    bekannt_als: list[str]
    schon_gesperrt: bool


async def absender(db: AsyncSession) -> str:
    cfg = await _lesen(db, ("smtp.from_email", "smtp.username"))
    return (cfg.get("smtp.from_email", "").strip() or cfg.get("smtp.username", "").strip()).lower()


async def bekannte_adressen(db: AsyncSession, adressen: set[str]) -> dict[str, list[str]]:
    """Welche der Adressen ConvoyPlan kennt, und woher: `konto`, `demo`."""
    from app.models.demo_lead import DemoLead
    from app.models.user import User

    if not adressen:
        return {}
    bekannt: dict[str, list[str]] = {}
    for modell, art in ((User, "konto"), (DemoLead, "demo")):
        result = await db.execute(
            select(func.lower(modell.email)).where(func.lower(modell.email).in_(adressen)).distinct()
        )
        for (adresse,) in result.all():
            bekannt.setdefault(adresse, []).append(art)
    return bekannt


async def altbestand(db: AsyncSession, *, holen=None) -> list[AltbestandEintrag]:
    """Rückläufer ohne Kopfzeile zu bekannten Adressen — nur lesen, nichts sperren."""
    z = await zugang(db)
    if z is None:
        raise AltbestandFehler("Kein IMAP-Host konfiguriert")
    von = await absender(db)
    if not von:
        raise AltbestandFehler("Kein Absender in den SMTP-Einstellungen")
    try:
        mails = await asyncio.to_thread(holen or abholen_altbestand, z)
    except Exception as exc:
        raise AltbestandFehler(fehlertext(exc), 502) from exc

    je_adresse: dict[str, list[Altfund]] = {}
    for roh in mails:
        for fund in auswerten_altbestand(roh, von):
            je_adresse.setdefault(fund.email, []).append(fund)

    bekannt = await bekannte_adressen(db, set(je_adresse))
    gesperrt = set()
    if bekannt:
        result = await db.execute(select(EmailSperre.email).where(EmailSperre.email.in_(list(bekannt))))
        gesperrt = {e for (e,) in result.all()}

    eintraege: list[AltbestandEintrag] = []
    for adresse, funde in je_adresse.items():
        if adresse not in bekannt:
            continue
        mit_datum = [f for f in funde if f.datum is not None]
        letzter = max(mit_datum, key=lambda f: f.datum) if mit_datum else funde[-1]
        eintraege.append(AltbestandEintrag(
            email=adresse, status=letzter.status, diagnose=letzter.diagnose,
            zuletzt=letzter.datum, anzahl=len(funde), bekannt_als=bekannt[adresse],
            schon_gesperrt=adresse in gesperrt,
        ))
    eintraege.sort(key=lambda e: e.zuletzt or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return eintraege


async def altbestand_sperren(
    db: AsyncSession, auswahl: set[str], *, holen=None,
) -> list[str]:
    """Sperrt aus der Auswahl, was eine erneute Prüfung bestätigt. Committet selbst.

    Die Auswahl allein sperrt nichts: Das Postfach wird noch einmal gelesen, und
    nur was dort als Altbestand gilt, wird gesperrt — das Portal schickt
    Adressen, der Server entscheidet.
    """
    auswahl = {a.strip().lower() for a in auswahl}
    neu: list[str] = []
    for eintrag in await altbestand(db, holen=holen):
        if eintrag.email not in auswahl or eintrag.schon_gesperrt:
            continue
        await sperren(db, Ruecklaeufer(eintrag.email, eintrag.status, eintrag.diagnose))
        neu.append(eintrag.email)
    await db.commit()
    return neu
