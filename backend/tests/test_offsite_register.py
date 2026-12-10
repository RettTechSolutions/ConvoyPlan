"""Register der Ziele der Kopie außer Haus: Tabelle des Backends gegen die Positivliste im
Skript (Block ``RC-REGISTER`` in ``scripts/offsite-einrichten.sh``), Sperrliste, Token-Leser,
Prüfung und Kodierung der Optionen, Angebot fürs Portal und Rechner für die Mail."""
import base64
import json
import pathlib
import re

import pytest

from app.services import offsite_register, offsite_token, offsite_ziele
from app.services.offsite_register import SPERRLISTE, VORLAGEN

WURZEL = pathlib.Path(__file__).resolve().parents[2]
SKRIPT = WURZEL / "scripts" / "offsite-einrichten.sh"
GRUPPEN = {"objekt", "laufwerk", "eigen", "protokoll"}
ALTE_WEGE = {"s3", "webdav", "sftp", "onedrive"}


def _skript_register() -> tuple[dict[str, list[tuple[str, ...]]], dict[str, str]]:
    """Zeilen des Blocks je Typ und die benannten Muster (``_RC_MUSTER``)."""
    text = SKRIPT.read_text(encoding="utf-8")
    anfang = text.index("# RC-REGISTER-ANFANG\n")
    ende = text.index("# RC-REGISTER-ENDE\n")
    zeilen: dict[str, list[tuple[str, ...]]] = {}
    muster: dict[str, str] = {}
    for zeile in text[anfang:ende].splitlines():
        m = re.fullmatch(r"\s*\[(@[a-z_]+)\]='(.*)'", zeile)
        if m:
            muster[m.group(1)] = m.group(2)
            continue
        felder = zeile.split("|")
        if len(felder) == 6 and re.fullmatch(r"[a-z0-9_]{1,32}", felder[0]):
            zeilen.setdefault(felder[0], []).append(tuple(felder))
    return zeilen, muster


def _aufgeloest(muster: str, benannt: dict[str, str]) -> str:
    return benannt[muster] if muster.startswith("@") else muster


def _token_json(**mehr) -> dict:
    return {"access_token": "ya29.a0AfB_x", "token_type": "Bearer", "refresh_token": "1//0g-r_e/f+",
            "expiry": "2026-12-10T12:00:00.123456+01:00", **mehr}


KOMPAKT = json.dumps(_token_json(), separators=(",", ":"))


def test_anzahl_und_schluessel():
    assert len(VORLAGEN) == 29
    for schluessel, v in VORLAGEN.items():
        assert re.fullmatch(r"[a-z0-9_]{1,32}", schluessel)
        assert v.schluessel == schluessel
        assert v.gruppe in GRUPPEN
        assert v.name and v.beschreibung
        if v.weg == "rclone_typ":
            assert v.rc_backend and v.basis is not None
        else:
            assert v.rc_backend is None and v.basis is None
        assert (v.rechner_feld is None) != (v.rechner_fest is None), schluessel
        if v.rechner_feld:
            assert v.rechner_feld in {f.schluessel for f in v.felder}
        for f in (*v.felder, *([v.basis] if v.basis else [])):
            assert re.fullmatch(f.muster, f.beispiel), (schluessel, f.schluessel)
            if f.typ == "auswahl":
                assert f.optionen and all(re.fullmatch(f.muster, o) for o in f.optionen)
            if f.vorgabe:
                assert re.fullmatch(f.muster, f.vorgabe), (schluessel, f.schluessel)
    assert {v.weg for v in VORLAGEN.values()} == ALTE_WEGE | {"rclone_typ"}
    # Jeder Weg hat seine gleichnamige Vorlage (gilt, wenn keine angegeben ist).
    for weg in ALTE_WEGE:
        assert VORLAGEN[weg].weg == weg
    assert offsite_register.vorlage("wasabi") is VORLAGEN["wasabi"]
    assert offsite_register.vorlage("gibtsnicht") is None


def test_positivliste_wie_im_skript():
    zeilen, benannt = _skript_register()
    rc = {k: v for k, v in VORLAGEN.items() if v.weg == "rclone_typ"}
    assert set(rc) == set(zeilen), "Typen im Register und im Skript"
    assert len(rc) == 12
    for typ, v in rc.items():
        z = zeilen[typ]
        assert {r[1] for r in z} == {v.rc_backend}, typ
        einstellbar = {r[2]: r for r in z if r[2] != "@basis" and not r[3].startswith("=")}
        felder = {f.schluessel: f for f in v.felder}
        assert set(felder) == set(einstellbar), typ
        for name, f in felder.items():
            _, _, _, muster, versch, pflicht = einstellbar[name]
            assert f.verschleiern == (versch == "1"), (typ, name)
            assert f.pflicht == (pflicht == "1"), (typ, name)
            assert re.fullmatch(_aufgeloest(muster, benannt), f.beispiel), (typ, name)
        # Feste Optionen setzt nur das Skript.
        fest = {r[2] for r in z if r[3].startswith("=")}
        assert not fest & set(felder), typ
        basis = [r for r in z if r[2] == "@basis"]
        assert len(basis) == 1 and v.basis is not None
        assert re.fullmatch(_aufgeloest(basis[0][3], benannt), v.basis.beispiel), typ


def test_sperrliste():
    assert "ssh" in SPERRLISTE and "service_account_file" in SPERRLISTE and len(SPERRLISTE) == 20
    zeilen, _ = _skript_register()
    im_skript = {r[2] for z in zeilen.values() for r in z}
    assert not im_skript & SPERRLISTE
    im_register = {f.schluessel for v in VORLAGEN.values() for f in v.felder}
    assert not im_register & SPERRLISTE


@pytest.mark.parametrize("text", [
    f"Paste the following into your remote machine --->\n{KOMPAKT}\n<---End paste\n",
    f"Paste the following into your remote machine --->\r\n{KOMPAKT}\r\n<---End paste\r\n",
    f"   \t  {KOMPAKT}   ",
    json.dumps(_token_json(), indent=2).replace("\n", "\r\n"),
])
def test_token_formen_json(text):
    auszug = offsite_token.lesen(text)
    assert auszug.token == KOMPAKT
    assert auszug.extra == {}


def test_token_formen():
    blob = {"token": KOMPAKT, "drive_id": "b!AbC-12_x", "drive_type": "business"}
    roh = json.dumps(blob).encode()
    for kodiert in (base64.b64encode(roh).decode(), base64.urlsafe_b64encode(roh).decode().rstrip("=")):
        text = f"Paste the following into your remote machine --->\r\n{kodiert}\r\n<---End paste"
        auszug = offsite_token.lesen(text)
        assert auszug.token == KOMPAKT
        assert auszug.extra == {"drive_id": "b!AbC-12_x", "drive_type": "business"}
    # Zusätzliche Schlüssel im Token gehen nicht durch.
    auszug = offsite_token.lesen(json.dumps(_token_json(scope="drive", geheim="x")))
    assert auszug.token == KOMPAKT
    for kaputt in ("", "kein token", json.dumps({k: v for k, v in _token_json().items() if k != "access_token"}),
                   json.dumps({k: v for k, v in _token_json().items() if k != "token_type"}),
                   json.dumps(_token_json(access_token="")), "{\"access_token\": ", "eyJ0b2tlbiI6IDF9"):
        with pytest.raises(ValueError) as e:
            offsite_token.lesen(kaputt)
        assert str(e.value) == "token"


def test_token_ohne_refresh_token():
    """pCloud-Token laufen nicht ab: ohne refresh_token, expiry als Nullzeit."""
    pcloud = {"access_token": "abcDEF123", "token_type": "bearer", "expiry": "0001-01-01T00:00:00Z"}
    auszug = offsite_token.lesen("Paste the following --->\r\n" + json.dumps(pcloud) + "\r\n<---End paste")
    assert auszug.token == json.dumps(pcloud, separators=(",", ":"))
    _, benannt = _skript_register()
    assert re.fullmatch(benannt["@token"], auszug.token)
    # Ohne expiry und mit Fremdschlüssel: nur, was da ist; expiry als Zahl fällt weg.
    auszug = offsite_token.lesen(json.dumps({"access_token": "a", "token_type": "Bearer", "expiry": 0, "x": "y"}))
    assert auszug.token == '{"access_token":"a","token_type":"Bearer"}'
    werte = offsite_register.rc_felder_pruefen(VORLAGEN["pcloud"], {"token": json.dumps(pcloud),
                                               "hostname": "eapi.pcloud.com"}, "cp", aendern=False)
    assert json.loads(werte["token"]) == pcloud


def _fehler(v, felder, basis="convoyplan", aendern=False) -> str:
    with pytest.raises(ValueError) as e:
        offsite_register.rc_felder_pruefen(v, felder, basis, aendern=aendern)
    return str(e.value)


def test_rc_felder_pruefen():
    b2 = VORLAGEN["b2"]
    werte = offsite_register.rc_felder_pruefen(b2, {"account": "0012ab", "key": "K001/x+y="}, "bucket/cp",
                                               aendern=False)
    assert werte == {"account": "0012ab", "key": "K001/x+y="}
    geheim = "GEHEIM-wert"
    meldung = _fehler(b2, {"account": geheim + " !", "key": "k"})
    assert "account" in meldung and geheim not in meldung
    meldung = _fehler(b2, {"account": "0012ab"})
    assert "key" in meldung
    meldung = _fehler(b2, {"account": "0012ab", "key": "k", "hard_delete": "true"})
    assert "hard_delete" in meldung
    meldung = _fehler(b2, {"account": "0012ab", "key": "k", "ssh": "id"})
    assert "ssh" in meldung
    meldung = _fehler(VORLAGEN["mega"], {"user": "a@b.de", "pass": geheim + "\nX"})
    assert "pass" in meldung and geheim not in meldung
    assert "basis" in _fehler(b2, {"account": "0012ab", "key": "k"}, basis="bucket/../x")
    assert "basis" in _fehler(b2, {"account": "0012ab", "key": "k"}, basis=None)
    # Ändern: Pflichtfelder und Ordner dürfen fehlen.
    assert offsite_register.rc_felder_pruefen(b2, {"key": "neu"}, None, aendern=True) == {"key": "neu"}
    # Service-Account-JSON mehrzeilig → eine Zeile, \n im Schlüssel bleibt maskiert.
    sa = {"type": "service_account", "project_id": "p-1",
          "private_key": "-----BEGIN PRIVATE KEY-----\nMIIE\n-----END PRIVATE KEY-----\n"}
    werte = offsite_register.rc_felder_pruefen(
        VORLAGEN["gcs"], {"service_account_credentials": json.dumps(sa, indent=2)}, "eimer", aendern=False)
    kompakt = werte["service_account_credentials"]
    assert "\n" not in kompakt and json.loads(kompakt) == sa
    assert "service_account_credentials" in _fehler(VORLAGEN["gcs"], {"service_account_credentials": "[1]"})
    # Token aus der Ausgabe von rclone authorize; Laufwerk aus der neuen Form übernommen.
    blob = base64.b64encode(json.dumps({"token": KOMPAKT, "drive_id": "abc123",
                                        "drive_type": "personal"}).encode()).decode()
    werte = offsite_register.rc_felder_pruefen(VORLAGEN["onedrive_token"], {"token": "--->\n" + blob}, "cp",
                                               aendern=False)
    assert werte == {"token": KOMPAKT, "drive_id": "abc123", "drive_type": "personal"}
    assert _fehler(VORLAGEN["gdrive"], {"token": "Unsinn " + geheim}) == "token"
    # Kein rclone_typ-Eintrag
    with pytest.raises(ValueError):
        offsite_register.rc_felder_pruefen(VORLAGEN["wasabi"], {}, None, aendern=False)


def test_kodieren_rundlauf():
    werte = {"sas_url": "https://k.blob.core.windows.net/c?sv=1&sig=a%2B=b+/c\"",
             "token": KOMPAKT, "pass": "a=b&c\"d +/ e"}
    kodiert = offsite_register.rc_optionen_kodieren(werte)
    assert re.fullmatch(r"[A-Za-z0-9+/]*={0,2}", kodiert)
    zeilen = base64.b64decode(kodiert).decode().split("\n")
    assert [z.split("=", 1)[0] for z in zeilen] == sorted(werte)
    zurueck = {z.split("=", 1)[0]: base64.b64decode(z.split("=", 1)[1]).decode() for z in zeilen}
    assert zurueck == werte
    assert offsite_register.rc_optionen_kodieren({}) == ""


def _nach_schluessel(liste):
    return {e["schluessel"]: e for e in liste}


def test_fuer_api_angeboten():
    alle_typen = [k for k, v in VORLAGEN.items() if v.weg == "rclone_typ"]
    auftraege = ["ziel_anlegen", "ziel_aendern"]
    ohne_typen = _nach_schluessel(offsite_register.fuer_api(None, auftraege, False))
    assert "onedrive" not in ohne_typen and len(ohne_typen) == 28
    for k, e in ohne_typen.items():
        if VORLAGEN[k].weg == "rclone_typ":
            assert e["angeboten"] is False and e["grund"]
        else:
            assert e["angeboten"] is True and e["grund"] is None
    ohne_box = _nach_schluessel(offsite_register.fuer_api(
        [t for t in alle_typen if t != "box"], auftraege, True))
    assert "onedrive" in ohne_box and len(ohne_box) == 29
    assert [k for k, e in ohne_box.items() if not e["angeboten"]] == ["box"]
    alt = offsite_register.fuer_api(alle_typen, ["einbinden"], True)
    assert not any(e["angeboten"] for e in alt) and all(e["grund"] for e in alt)
    text = json.dumps(ohne_box)
    assert '"muster"' not in text and '"beispiel"' not in text
    gdrive = ohne_box["gdrive"]
    assert gdrive["befehl"] == 'rclone authorize "drive"'
    assert [f["schluessel"] for f in gdrive["felder"]] == ["token", "client_id", "client_secret"]
    assert gdrive["basis"]["schluessel"] == "basis"
    # Das Laufwerk ermittelt das Backend aus dem Token; es steht nicht im Formular.
    assert [f["schluessel"] for f in ohne_box["onedrive_token"]["felder"]] == ["token"]
    assert '"automatisch"' not in text


def test_ziel_host_aus_vorlage():
    v = VORLAGEN
    assert offsite_ziele.ziel_host("s3", {"endpoint": "s3.eu-central-1.wasabisys.com"}, v["wasabi"]) \
        == "s3.eu-central-1.wasabisys.com"
    assert offsite_ziele.ziel_host("s3", {"endpoint": None}, v["wasabi"]) == "s3.eu-central-1.wasabisys.com"
    assert offsite_ziele.ziel_host("s3", {"endpoint": None}, v["s3"]) == "s3.amazonaws.com"
    assert offsite_ziele.ziel_host("rclone_typ", {"felder": {"token": KOMPAKT}}, v["gdrive"]) == "Google Drive"
    assert offsite_ziele.ziel_host("rclone_typ", {"felder": {"host": "nas.local", "user": "x"}}, v["smb"]) \
        == "nas.local"
    assert offsite_ziele.ziel_host(
        "rclone_typ", {"felder": {"sas_url": "https://konto.blob.core.windows.net/c?sig=x"}},
        v["azureblob_sas"]) == "konto.blob.core.windows.net"
    assert offsite_ziele.ziel_host("webdav", {"url": "https://cloud.example.org/remote.php/dav"},
                                   v["nextcloud"]) == "cloud.example.org"
    assert offsite_ziele.ziel_host("sftp", {"host": "u1.your-storagebox.de"}, v["hetzner_storagebox"]) \
        == "u1.your-storagebox.de"
    # Ohne Vorlage wie bisher.
    assert offsite_ziele.ziel_host("onedrive", {"paket": "x"}) is None
    # Jede Vorlage ergibt mit ihren Beispielwerten einen Rechner.
    for k, vor in v.items():
        werte = {f.schluessel: f.beispiel for f in vor.felder}
        zugang = {"felder": werte} if vor.weg == "rclone_typ" else werte
        assert offsite_ziele.ziel_host(vor.weg, zugang, vor), k


def test_mail_nennt_vorlage():
    _, text = offsite_ziele.mail_beantragt("Anna", "rclone_typ", "Wolke", "Google Drive",
                                           "2026-12-11T10:00:00Z", vorlage=VORLAGEN["gdrive"])
    assert "Art: Google Drive" in text
    _, text = offsite_ziele.mail_beantragt("Anna", "rclone_typ", "Wolke", None, "2026-12-11T10:00:00Z")
    assert "Art: rclone" in text
