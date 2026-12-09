"""Pfadregel der Sicherungsverzeichnisse: Python und ``_sich_pfad_pruefen`` im Updater gleich."""
import pathlib
import subprocess

import pytest

from app.services import sicherung_pfad

SKRIPT = pathlib.Path(__file__).resolve().parents[2] / "docker" / "updater" / "sicherung.sh"
PI = "/opt/convoyplan"

GUELTIG = ["/srv/sich", "/etc2/x", f"{PI}/backups", f"{PI}/backups/alt", "/var/lib/dockerx/v",
           "/var/lib/x", "/opt2", "/srv/a@b+c-d_e.f"]
UNGUELTIG = ["", "/", "relativ", "/srv/../etc", "/srv/./x", "/srv//x", "/srv/x/", "/srv/..", "/srv/.",
             "/etc", "/etc/x", "/usr/local/b", "/var/lib/docker", "/var/lib/docker/v", "/proc/1",
             "/run/x", "/boot/x", "/sys/x", "/dev/x", "/bin/x", "/sbin/x", "/lib/x",
             PI, f"{PI}/daten", f"{PI}/backups2", f"{PI}/scripts/x", "/opt", "/srv/a b",
             "/srv/$x", "/srv/a;b", "/srv/ä", "/srv/x\n", "/srv/a'b"]


@pytest.mark.parametrize("pfad", GUELTIG)
def test_gueltig(pfad):
    assert sicherung_pfad.pruefen(pfad, PI) is None


@pytest.mark.parametrize("pfad", UNGUELTIG)
def test_ungueltig(pfad):
    assert sicherung_pfad.pruefen(pfad, PI)


def test_ohne_installation_gelten_die_uebrigen_regeln():
    assert sicherung_pfad.pruefen("/srv/b", None) is None
    assert sicherung_pfad.pruefen("/srv/b", "") is None
    assert sicherung_pfad.pruefen("/etc/b", None)


def _shell(pfad: str, inst: str) -> bool:
    r = subprocess.run(
        ["bash", "-c", 'log() { :; }; export SICHERUNG_STATUS_DIR=/tmp; source "$1"; '
                       '_sich_pfad_pruefen "$2" "$3" >/dev/null', "x", str(SKRIPT), pfad, inst],
        capture_output=True, text=True)
    return r.returncode == 0


@pytest.mark.parametrize("pfad,inst", [(p, PI) for p in GUELTIG + UNGUELTIG] + [
    ("/srv/b", ""), ("/etc/b", ""), ("/opt", PI), ("/opt2", PI)])
def test_shell_und_python_gleich(pfad, inst):
    assert _shell(pfad, inst) == (sicherung_pfad.pruefen(pfad, inst or None) is None)
