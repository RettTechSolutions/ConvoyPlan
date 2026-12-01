"""Anpassungen globaler Leitstellen je Organisation.

Eine Organisation kann eine globale Leitstelle für sich anpassen — eigene
Anrufgruppe, zusätzliche Rufgruppen, anderes Gebiet. Die Anpassung ist eine
org-eigene Zeile mit `basis_id` auf die globale und **verdeckt** sie für diese
Organisation: in der Liste, auf der Karte und beim Kanalwechsel entlang der
Route. Für alle anderen gilt weiter die globale.

Eingereicht wird sie über denselben Weg wie eine neue Leitstelle (`pending`).
Der Unterschied liegt bei der Freigabe: Eine neue wird selbst global, eine
Anpassung wird **in die globale übernommen** und danach gelöscht — die
Organisation sieht dann die geänderte globale, und keine zweite Zeile verdeckt
sie. Abgelehnt bleibt sie, was sie war: die Fassung dieser Organisation.

Hier stehen die Regeln ohne Router: wer was sieht, was sich unterscheidet und
was bei der Übernahme kopiert wird.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import aliased

from app.models.leitstelle import Leitstelle

# Felder, die eine Anpassung ändern kann und die Freigabe übernimmt. Die
# Geometrie gehört dazu, wird aber nicht als Wert verglichen (siehe unterschiede).
INHALT = ("name", "anrufgruppe", "zusatz_kanaele", "district_codes")


def jetzt() -> datetime:
    return datetime.now(timezone.utc)


def geaendert(ls: Leitstelle) -> None:
    """Inhalt der Zeile hat sich geändert — Stand fortschreiben."""
    ls.aktualisiert_at = jetzt()


def sichtbar(org_id: uuid.UUID | None):
    """Was eine Organisation sieht und wofür sie Kanalwechsel bekommt.

    Globale, außer denen, die sie selbst angepasst hat, und alle eigenen.
    Fremde Vorschläge (`pending` mit fremder `org_id`) sieht sie nicht.
    Ohne Organisation (Konvoi ohne Org) nur die globalen.
    """
    if org_id is None:
        return Leitstelle.status == "global"
    eigene = aliased(Leitstelle)
    verdeckt = exists(
        select(eigene.id).where(eigene.basis_id == Leitstelle.id, eigene.org_id == org_id)
    )
    return or_(
        and_(Leitstelle.status == "global", ~verdeckt),
        Leitstelle.org_id == org_id,
    )


def gebiet_entfernen(ls: Leitstelle) -> None:
    """Fläche und Gebietsschlüssel leeren. Die Leitstelle bleibt mit Namen und
    Rufgruppen stehen, taucht aber in keinem Kanalwechsel mehr auf."""
    ls.geometry = None
    ls.district_codes = None
    geaendert(ls)


def kopie(basis: Leitstelle, org_id: uuid.UUID) -> Leitstelle:
    """Neue Anpassung einer globalen Leitstelle, inhaltlich gleich."""
    return Leitstelle(
        name=basis.name,
        anrufgruppe=basis.anrufgruppe,
        zusatz_kanaele=[dict(k) for k in (basis.zusatz_kanaele or [])],
        district_codes=list(basis.district_codes) if basis.district_codes is not None else None,
        geometry=basis.geometry,
        org_id=org_id,
        status="local",
        basis_id=basis.id,
        basis_stand=basis.aktualisiert_at,
        aktualisiert_at=jetzt(),
    )


def basis_veraltet(anpassung: Leitstelle, basis: Leitstelle | None) -> bool:
    """Wurde die globale geändert, seit die Anpassung von ihr abgeleitet ist?"""
    if basis is None or anpassung.basis_stand is None or basis.aktualisiert_at is None:
        return False
    return basis.aktualisiert_at > anpassung.basis_stand


def _kanaele(v) -> list[tuple[str, str]]:
    return [(str(k.get("name", "")), str(k.get("kanal", ""))) for k in (v or [])]


def unterschiede(basis: Leitstelle, vorschlag: Leitstelle, geometrie_gleich: bool) -> list[dict]:
    """Was der Vorschlag an der globalen ändert — für die Prüfung im Adminportal.

    Je Feld `{feld, vorher, nachher}`; Rufgruppen dazu aufgeschlüsselt in
    `hinzu`/`entfernt`, weil eine geänderte Liste sonst nur als „anders" dasteht.
    Die Geometrie vergleicht die Datenbank (`ST_Equals`) und reicht das Ergebnis
    herein; sie steht nur als geändert da, ohne Werte.
    """
    aus: list[dict] = []
    if basis.name != vorschlag.name:
        aus.append({"feld": "name", "vorher": basis.name, "nachher": vorschlag.name})
    if basis.anrufgruppe != vorschlag.anrufgruppe:
        aus.append({"feld": "anrufgruppe", "vorher": basis.anrufgruppe, "nachher": vorschlag.anrufgruppe})
    alt, neu = _kanaele(basis.zusatz_kanaele), _kanaele(vorschlag.zusatz_kanaele)
    if alt != neu:
        aus.append({
            "feld": "zusatz_kanaele",
            "vorher": [{"name": n, "kanal": k} for n, k in alt],
            "nachher": [{"name": n, "kanal": k} for n, k in neu],
            "hinzu": [{"name": n, "kanal": k} for n, k in neu if (n, k) not in alt],
            "entfernt": [{"name": n, "kanal": k} for n, k in alt if (n, k) not in neu],
        })
    alt_g, neu_g = sorted(basis.district_codes or []), sorted(vorschlag.district_codes or [])
    if alt_g != neu_g:
        aus.append({
            "feld": "district_codes",
            "vorher": alt_g,
            "nachher": neu_g,
            "hinzu": [c for c in neu_g if c not in alt_g],
            "entfernt": [c for c in alt_g if c not in neu_g],
        })
    if not geometrie_gleich:
        # Entfernt ist etwas anderes als geändert: ohne Fläche fällt die Leitstelle
        # aus jedem Kanalwechsel — das soll der Superadmin vor der Freigabe lesen.
        entfernt = vorschlag.geometry is None and basis.geometry is not None
        aus.append({"feld": "geometry", "vorher": None, "nachher": "entfernt" if entfernt else None})
    return aus


def uebernehmen(basis: Leitstelle, vorschlag: Leitstelle) -> None:
    """Freigabe eines Änderungsvorschlags: Inhalt in die globale schreiben.

    Status, Herkunft und Kennung der globalen bleiben — sie ist dieselbe
    Leitstelle, nur geändert. Den Vorschlag löscht der Aufrufer danach.
    """
    basis.name = vorschlag.name
    basis.anrufgruppe = vorschlag.anrufgruppe
    basis.zusatz_kanaele = [dict(k) for k in (vorschlag.zusatz_kanaele or [])]
    basis.district_codes = list(vorschlag.district_codes) if vorschlag.district_codes is not None else None
    basis.geometry = vorschlag.geometry
    basis.review_note = None
    geaendert(basis)
