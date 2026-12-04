"""Lizenz v3 aus dem Lizenzserver: die Kette hält, und v1/v2 bleiben, wie sie sind.

Die Zusagen:

- Eine v3-Lizenz gilt nur, wenn ihr Unterschlüssel von einer eingebauten Wurzel
  zertifiziert ist, für den Zweck ``lizenz``, heute, und nicht gesperrt.
- Ohne eingebaute Wurzeln (vor Phase 0) gilt keine v3-Lizenz.
- Gebunden wird an ``instance_id`` **und** den Instanzschlüssel.
- Alte Schlüssel (v1/v2) gehen den alten Weg.

Echte Ed25519-Signaturen, keine Attrappe der Bibliothek.
"""
from datetime import date, timedelta

import pytest

from app.services import license as lic
from app.services import lizenz_kette
from tests.lizenzserver_attrappe import Kette, kanonisch, lizenz_payload


@pytest.fixture
def kette(monkeypatch) -> Kette:
    k = Kette()
    monkeypatch.setattr(lizenz_kette, "WURZELN", k.wurzeln)
    return k


def test_gueltige_lizenz(kette):
    info = lic.validate_license(kette.lizenz(lizenz_payload(module=["tracker"])))
    assert info.valid, info.error
    assert info.version == 3
    assert info.customer == "Feuerwehr Musterstadt"
    assert info.kunde == "K-0042"
    assert info.module == ["tracker"]
    assert info.max_orgs == 1
    assert info.contract == "wartung_basis"
    assert info.aussteller == "lizenz-2027"


def test_ohne_eingebaute_wurzeln_gilt_keine(kette, monkeypatch):
    schluessel = kette.lizenz(lizenz_payload())
    monkeypatch.setattr(lizenz_kette, "WURZELN", {})
    info = lic.validate_license(schluessel)
    assert not info.valid
    assert "Wurzel" in info.error


def test_fremde_wurzel(kette):
    fremd = Kette()
    info = lic.validate_license(fremd.lizenz(lizenz_payload()))
    assert not info.valid


def test_unterschluessel_ohne_zweck_lizenz(kette):
    kette.zertifikat("antwort-2027", ["antwort"])
    info = lic.validate_license(kette.lizenz(lizenz_payload(), kid="antwort-2027"))
    assert not info.valid
    assert "lizenz" in info.error


def test_unterschluessel_abgelaufen(kette):
    heute = date.today()
    kette.zertifikat("lizenz-2025", ["lizenz"], ab=heute - timedelta(days=400), bis=heute - timedelta(days=1))
    assert not lic.validate_license(kette.lizenz(lizenz_payload(), kid="lizenz-2025")).valid


def test_gesperrter_aussteller(kette):
    schluessel = kette.lizenz(lizenz_payload())
    assert lic.validate_license(schluessel).valid
    info = lic.validate_license(schluessel, gesperrt={"lizenz-2027"})
    assert not info.valid
    assert "gesperrt" in info.error


def test_manipulierter_payload(kette):
    schluessel = kette.lizenz(lizenz_payload(max_orgs=1))
    praefix, payload, sig, zert = schluessel.split(".")
    from tests.lizenzserver_attrappe import b64

    anders = b64(kanonisch({"v": 3, **lizenz_payload(max_orgs=0)}))
    assert not lic.validate_license(f"{praefix}.{anders}.{sig}.{zert}").valid


def test_zertifikat_von_fremder_wurzel_signiert(kette):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    kette.zertifikat("lizenz-2027", ["lizenz"], wurzel=Ed25519PrivateKey.generate())
    assert not lic.validate_license(kette.lizenz(lizenz_payload())).valid


def test_abgelaufene_lizenz(kette):
    gestern = (date.today() - timedelta(days=1)).isoformat()
    info = lic.validate_license(kette.lizenz(lizenz_payload(expires=gestern)))
    assert not info.valid
    assert "expired" in info.error


def test_bindung_an_instanz(kette):
    schluessel = kette.lizenz(lizenz_payload(instance_id="iid-1", instance_pub="pub-1"))
    assert lic.validate_license(schluessel, "iid-1", "pub-1").valid
    assert not lic.validate_license(schluessel, "iid-2", "pub-1").valid
    # Ein Dump bringt die instance_id mit, den Schlüssel nicht.
    assert not lic.validate_license(schluessel, "iid-1", "pub-2").valid


def test_sperrliste_der_lizenz_wird_mitgeliefert(kette):
    info = lic.validate_license(kette.lizenz(lizenz_payload(gesperrte_aussteller=["lizenz-2025"])))
    assert info.valid
    assert info.gesperrte_aussteller == ["lizenz-2025"]


def test_unlesbares(kette):
    for text in ("CPL3.", "CPL3.a.b", "CPL3.a.b.c.d", "CPL3.!!.??.##"):
        assert not lic.validate_license(text).valid


def test_altschluessel_gehen_den_alten_weg(kette):
    # Ein v1/v2-Schlüssel hat zwei Teile und kein Präfix; die Kette fasst ihn nicht an.
    info = lic.validate_license("abc.def")
    assert not info.valid
    assert "signature" in info.error or "validation" in info.error


def test_lizenz_sha256():
    assert lizenz_kette.lizenz_sha256("  abc \n") == lizenz_kette.lizenz_sha256("abc")
    assert len(lizenz_kette.lizenz_sha256("abc")) == 64


def test_eingebaute_wurzeln():
    """Die Werte des Herstellers, nicht leer und nicht vertauscht: Wer sie ändert,
    macht jede ausgestellte Lizenz v3 ungültig."""
    assert lizenz_kette.WURZELN == {
        "A": "QyHEZFxdgB2HyfUyEOqqVC-0RzGEL9HWB5x-k_1HrjI",
        "B": "GWfXo9b0MnNh9RrHagOfbCLeJhjajg2e6wX9uwQ1aRQ",
    }
    assert set(lizenz_kette.wurzeln()) == {"A", "B"}
