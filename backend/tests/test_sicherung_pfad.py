"""Pfadregel der Sicherungsverzeichnisse: Python, ``_sich_pfad_pruefen`` im Updater und
``_sicherungsziel_grund`` im Installer gleich."""
import pathlib
import subprocess

import pytest

from app.services import sicherung_pfad

WURZEL = pathlib.Path(__file__).resolve().parents[2]
SKRIPT = WURZEL / "docker" / "updater" / "sicherung.sh"
INSTALLER = WURZEL / "scripts" / "install.sh"
PI = "/opt/convoyplan"

GUELTIG = ["/srv/sich", "/etc2/x", f"{PI}/backups", f"{PI}/backups/alt", "/var/lib/dockerx/v",
           "/var/lib/x", "/opt2", "/srv/a@b+c-d_e.f", "/var/backups/convoyplan", "/var/b",
           "/tmpx/a", "/varx", "/lib64x/a"]
UNGUELTIG = ["", "/", "relativ", "/srv/../etc", "/srv/./x", "/srv//x", "/srv/x/", "/srv/..", "/srv/.",
             "/etc", "/etc/x", "/usr/local/b", "/var/lib/docker", "/var/lib/docker/v", "/proc/1",
             "/run/x", "/boot/x", "/sys/x", "/dev/x", "/bin/x", "/sbin/x", "/lib/x",
             "/tmp", "/tmp/sich", "/var/tmp", "/var/tmp/x", "/var/run/x", "/lib64", "/lib64/x", "/var",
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


def _installer(pfad: str, inst: str) -> bool:
    r = subprocess.run(
        ["bash", "-c", 'CONVOYPLAN_INSTALL_LIB=1 source "$1"; _sicherungsziel_grund "$2" "$3" >/dev/null',
         "x", str(INSTALLER), pfad, inst],
        capture_output=True, text=True)
    assert r.returncode in (0, 1), r.stderr
    return r.returncode == 0


@pytest.mark.parametrize("pfad,inst", [(p, PI) for p in GUELTIG + UNGUELTIG] + [
    ("/srv/b", ""), ("/etc/b", ""), ("/opt", PI), ("/opt2", PI)])
def test_installer_und_python_gleich(pfad, inst):
    assert _installer(pfad, inst) == (sicherung_pfad.pruefen(pfad, inst or None) is None)
