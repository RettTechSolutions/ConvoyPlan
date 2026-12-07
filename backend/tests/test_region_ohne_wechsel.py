"""Ohne Regionswechsel gilt die Region, die der Installer gewählt hat.

Gemeldet: Installer mit „Bayern" — GraphHopper baute Bayern, das Admin-Portal,
der Regionsumriss, die Länderliste des Kartengebiets und die Meldung an den
Lizenzserver nannten DACH. Das Backend kannte die Wahl nicht: `.region`
entsteht erst beim ersten Wechsel, und davor galt fest der Compose-Standard.
Jetzt reicht Compose `OSM_DOWNLOAD_URL`/`OSM_FILENAME` auch ans Backend.
"""

from app.api.routes import region
from app.config import settings

BAYERN = "https://download.geofabrik.de/europe/germany/bayern/bayern-latest.osm.pbf"


def test_ohne_region_datei_gilt_die_wahl_des_installers(monkeypatch, tmp_path):
    monkeypatch.setattr(region, "OSM_PATH", str(tmp_path))
    monkeypatch.setattr(settings, "osm_download_url", BAYERN)
    monkeypatch.setattr(settings, "osm_filename", "bayern-latest.osm.pbf")

    aktiv = region._read_active_region()

    assert aktiv["url"] == BAYERN
    assert aktiv["filename"] == "bayern-latest.osm.pbf"
    assert region._active_region_paths() == ["europe/germany/bayern"]


def test_region_datei_geht_vor(monkeypatch, tmp_path):
    berlin = "https://download.geofabrik.de/europe/germany/berlin/berlin-latest.osm.pbf"
    (tmp_path / ".region").write_text(
        f"OSM_DOWNLOAD_URL={berlin}\nOSM_FILENAME=berlin-latest.osm.pbf\nJAVA_OPTS=-Xmx1g\n"
    )
    monkeypatch.setattr(region, "OSM_PATH", str(tmp_path))
    monkeypatch.setattr(settings, "osm_download_url", BAYERN)
    monkeypatch.setattr(settings, "osm_filename", "bayern-latest.osm.pbf")

    assert region._read_active_region()["url"] == berlin


def test_ohne_angabe_bleibt_dach(monkeypatch, tmp_path):
    """Ein Backend ohne die Variablen (alte Compose-Datei) verhält sich wie bisher."""
    monkeypatch.setattr(region, "OSM_PATH", str(tmp_path))
    monkeypatch.setattr(settings, "osm_download_url", "")
    monkeypatch.setattr(settings, "osm_filename", "")

    aktiv = region._read_active_region()

    assert aktiv["url"].endswith("/dach-latest.osm.pbf")
    assert aktiv["filename"] == "dach-latest.osm.pbf"
