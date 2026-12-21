#!/usr/bin/env bash
# Prueft, was scripts/backup.sh neben der Sicherung fuer das Portal hinterlaesst:
# Sperre (.lock, Exit 75), Laufmarke (.laeuft), letzter-lauf.json, sicherungen.json
# und status.json je Ordner — ohne Docker, mit einer Attrappe im PATH.
#
# Fall 1  Erfolg: alle vier Dateien, ergebnis ok, .laeuft weg, Ordner vollstaendig.
# Fall 2  docker exec (pg_dump) scheitert: ergebnis fehler, meldung, .laeuft weg,
#         Ordner nicht vollstaendig.
# Fall 3  Sperre gehalten: Exit 75, keine neue Sicherung, Status unberuehrt.
# Fall 4  Meldung mit Anfuehrungszeichen und Backslash ergibt gueltiges JSON.
# Fall 5  Ohne flock (Rueckfall auf mkdir-Sperre): Erfolg und Exit 75.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
BACKUP="$(cd "$HERE/.." && pwd)/backup.sh"
FAILED=0

check() {
    if [ "$2" = "$3" ]; then
        echo "ok   — $1"
    else
        echo "FAIL — $1"
        echo "       erwartet: $(printf '%q' "$3")"
        echo "       bekam:    $(printf '%q' "$2")"
        FAILED=1
    fi
}
ja() { if "$@"; then echo ja; else echo nein; fi; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# Installationsverzeichnis wie auf dem Host: scripts/backup.sh + docker-compose.yml
INST="$TMP/inst"
mkdir -p "$INST/scripts"
cp "$BACKUP" "$INST/scripts/backup.sh"
echo "services: {}" > "$INST/docker-compose.yml"

# docker-Attrappe: pg_dump liefert SQL oder scheitert (FAKE_DUMP_FEHLER),
# printenv APP_VERSION liefert die Version, Volumes gibt es keine.
BIN="$TMP/bin"
mkdir -p "$BIN"
cat > "$BIN/docker" <<'ATTRAPPE'
#!/usr/bin/env bash
case "$1" in
    exec)
        case " $* " in
            *" pg_dump "*)
                if [ -n "${FAKE_DUMP_FEHLER:-}" ]; then
                    printf '%s\n' "$FAKE_DUMP_FEHLER" >&2
                    exit 1
                fi
                echo "-- PostgreSQL database dump"
                exit 0 ;;
            *" printenv APP_VERSION "*) echo "2026.12.7"; exit 0 ;;
        esac
        exit 1 ;;
    volume) exit 1 ;;
    run) exit 0 ;;
esac
exit 0
ATTRAPPE
chmod +x "$BIN/docker"

lauf() {   # lauf <BACKUP_DIR> [env…] — gibt den Exit-Code aus
    local dir="$1"; shift
    env PATH="$BIN:$PATH" BACKUP_DIR="$dir" BACKUP_RETENTION_DAYS=30 "$@" \
        bash "$INST/scripts/backup.sh" >"$TMP/out.log" 2>&1
    echo $?
}
json_gueltig() { python3 -m json.tool "$1" >/dev/null 2>&1; }
feld() {   # feld <datei> <python-Ausdruck über d> [argv…]
    python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print($2)" "$1" "${@:3}" 2>/dev/null
}
rechte() { stat -c %a "$1" 2>/dev/null; }

# ── Fall 1: Erfolg ──────────────────────────────────────────────────────────
B="$TMP/b1"
check "Fall 1: Exit 0" "$(lauf "$B" BACKUP_AUSLOESER=portal)" 0
for f in .lock letzter-lauf.json sicherungen.json; do
    check "Fall 1: $f vorhanden" "$(ja test -f "$B/$f")" ja
    check "Fall 1: $f Rechte 644" "$(rechte "$B/$f")" 644
done
check "Fall 1: .laeuft entfernt" "$(ja test -e "$B/.laeuft")" nein
check "Fall 1: letzter-lauf.json gueltig" "$(ja json_gueltig "$B/letzter-lauf.json")" ja
check "Fall 1: ergebnis ok" "$(feld "$B/letzter-lauf.json" 'd["ergebnis"]')" ok
check "Fall 1: ausloeser portal" "$(feld "$B/letzter-lauf.json" 'd["ausloeser"]')" portal
ORDNER="$(cd "$B" && ls -d 20* | head -n1)"
check "Fall 1: genau ein Ordner" "$(cd "$B" && ls -d 20* | wc -l | tr -d ' ')" 1
check "Fall 1: ordner im letzten Lauf" "$(feld "$B/letzter-lauf.json" 'd["ordner"]')" "$ORDNER"
check "Fall 1: beginn/ende ISO" \
    "$(feld "$B/letzter-lauf.json" 'all(__import__("re").fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", d[k]) for k in ("beginn","ende"))')" True
check "Fall 1: status.json im Ordner" "$(ja test -f "$B/$ORDNER/status.json")" ja
check "Fall 1: status.json gueltig" "$(ja json_gueltig "$B/$ORDNER/status.json")" ja
check "Fall 1: status.json version" "$(feld "$B/$ORDNER/status.json" 'd["version"]')" 2026.12.7
check "Fall 1: status.json groesse > 0" "$(feld "$B/$ORDNER/status.json" 'd["groesse_bytes"] > 0')" True
check "Fall 1: status.json nicht in SHA256SUMS" "$(ja grep -q status.json "$B/$ORDNER/SHA256SUMS")" nein
check "Fall 1: SHA256SUMS stimmt" "$(cd "$B/$ORDNER" && ja sha256sum -c --quiet SHA256SUMS)" ja
check "Fall 1: sicherungen.json gueltig" "$(ja json_gueltig "$B/sicherungen.json")" ja
check "Fall 1: ziel" "$(feld "$B/sicherungen.json" 'd["ziel"]')" "$B"
check "Fall 1: aufbewahrung_tage" "$(feld "$B/sicherungen.json" 'd["aufbewahrung_tage"]')" 30
check "Fall 1: Eintrag vollstaendig" "$(feld "$B/sicherungen.json" 'd["sicherungen"][0]["vollstaendig"]')" True
check "Fall 1: Eintrag ordner" "$(feld "$B/sicherungen.json" 'd["sicherungen"][0]["ordner"]')" "$ORDNER"
check "Fall 1: Pruefsummen frisch geschrieben" "$(feld "$B/sicherungen.json" 'd["sicherungen"][0]["pruefsummen_ok"]')" True

sleep 1   # Ordnernamen haben Sekunden
# Ältere Ordner: einer ohne status.json, einer mit status.json ohne Zeiten — beide
# sortiert nach ihrer Änderungszeit (vor 20 bzw. 25 Tagen, innerhalb der Aufbewahrung).
mkdir -p "$B/20200101-000000" "$B/20190101-000000"
touch -d "@$(( $(date +%s) - 20 * 86400 ))" "$B/20200101-000000"
echo '{}' > "$B/20190101-000000/status.json"
touch -d "@$(( $(date +%s) - 25 * 86400 ))" "$B/20190101-000000"
# Zeitzonen-Falle: Host (Europe/Berlin) sicherte 03:00 MEZ = 02:00Z, der Updater
# (UTC) 03:30 MEZ = 02:30Z. Nach Namen stünde der ältere vorn.
# Der Tag liegt relativ zu heute (vor 10 Tagen), zwischen den Ordnern oben und
# dem neuen Lauf: Ein festes Datum kippte die Reihenfolge, sobald „vor 20 Tagen“
# dahinter liegt — so geschehen am 2026-12-21.
TAG="$(date -u -d "@$(( $(date +%s) - 10 * 86400 ))" +%Y%m%d)"
TAG_ISO="${TAG:0:4}-${TAG:4:2}-${TAG:6:2}"
mkdir -p "$B/$TAG-030000" "$B/$TAG-023000"
echo "{\"beginn\": \"${TAG_ISO}T02:00:00Z\", \"ende\": \"${TAG_ISO}T02:05:00Z\", \"groesse_bytes\": 1, \"version\": \"x\"}" \
    > "$B/$TAG-030000/status.json"
echo "{\"beginn\": \"${TAG_ISO}T02:30:00Z\", \"ende\": \"${TAG_ISO}T02:31:00Z\", \"groesse_bytes\": 1, \"version\": \"x\"}" \
    > "$B/$TAG-023000/status.json"
check "Fall 1b: zweiter Lauf Exit 0" "$(lauf "$B")" 0
check "Fall 1b: ausloeser Standard timer" "$(feld "$B/letzter-lauf.json" 'd["ausloeser"]')" timer
NEU="$(feld "$B/letzter-lauf.json" 'd["ordner"]')"
check "Fall 1b: neueste zuerst nach beginn, nicht nach Name" \
    "$(feld "$B/sicherungen.json" '" ".join(s["ordner"] for s in d["sicherungen"])')" \
    "$NEU $ORDNER $TAG-023000 $TAG-030000 20200101-000000 20190101-000000"
check "Fall 1b: beginn je Eintrag" \
    "$(feld "$B/sicherungen.json" '[s["beginn"] for s in d["sicherungen"] if s["ordner"]=="'"$TAG"'-030000"][0]')" \
    "${TAG_ISO}T02:00:00Z"
check "Fall 1b: ende je Eintrag" \
    "$(feld "$B/sicherungen.json" '[s["ende"] for s in d["sicherungen"] if s["ordner"]=="'"$TAG"'-023000"][0]')" \
    "${TAG_ISO}T02:31:00Z"
check "Fall 1b: beginn des neuen Laufs = letzter-lauf" \
    "$(feld "$B/sicherungen.json" 'd["sicherungen"][0]["beginn"]')" "$(feld "$B/letzter-lauf.json" 'd["beginn"]')"
check "Fall 1b: ohne status.json beginn/ende null" \
    "$(feld "$B/sicherungen.json" '[(s["beginn"], s["ende"]) for s in d["sicherungen"] if s["ordner"]=="20200101-000000"][0]')" \
    "(None, None)"
check "Fall 1b: alter Ordner unvollstaendig" \
    "$(feld "$B/sicherungen.json" '[s["vollstaendig"] for s in d["sicherungen"] if s["ordner"]=="20200101-000000"][0]')" False
check "Fall 1b: alter Ordner ohne Pruefung" \
    "$(feld "$B/sicherungen.json" '[s["pruefsummen_ok"] for s in d["sicherungen"] if s["ordner"]=="'"$TAG"'-030000"][0]')" None

# ── Fall 2: pg_dump scheitert ───────────────────────────────────────────────
B="$TMP/b2"
check "Fall 2: Exit ungleich 0" "$(lauf "$B" FAKE_DUMP_FEHLER='pg_dump: error: connection failed')" 1
check "Fall 2: letzter-lauf.json gueltig" "$(ja json_gueltig "$B/letzter-lauf.json")" ja
check "Fall 2: ergebnis fehler" "$(feld "$B/letzter-lauf.json" 'd["ergebnis"]')" fehler
check "Fall 2: meldung nennt den Schritt" \
    "$(feld "$B/letzter-lauf.json" '"Datenbank-Dump fehlgeschlagen" in d["meldung"]')" True
check "Fall 2: meldung nennt den Fehler" \
    "$(feld "$B/letzter-lauf.json" '"connection failed" in d["meldung"]')" True
check "Fall 2: .laeuft entfernt" "$(ja test -e "$B/.laeuft")" nein
check "Fall 2: sicherungen.json gueltig" "$(ja json_gueltig "$B/sicherungen.json")" ja
check "Fall 2: Ordner nicht vollstaendig" "$(feld "$B/sicherungen.json" 'd["sicherungen"][0]["vollstaendig"]')" False
check "Fall 2: keine Pruefsummen-Aussage" "$(feld "$B/sicherungen.json" 'd["sicherungen"][0]["pruefsummen_ok"]')" None

# ── Fall 3: Sperre gehalten ─────────────────────────────────────────────────
B="$TMP/b3"
mkdir -p "$B"
echo '{"beginn": "laufend"}' > "$B/.laeuft"
echo '{"ergebnis": "vorher"}' > "$B/letzter-lauf.json"
RC="$(env PATH="$BIN:$PATH" BACKUP_DIR="$B" flock "$B/.lock" \
    bash "$INST/scripts/backup.sh" >"$TMP/out.log" 2>&1; echo $?)"
check "Fall 3: Exit 75" "$RC" 75
check "Fall 3: Meldung laeuft bereits" "$(ja grep -q 'läuft bereits' "$TMP/out.log")" ja
check "Fall 3: keine neue Sicherung" "$(cd "$B" && ls -d 20* 2>/dev/null | wc -l | tr -d ' ')" 0
check "Fall 3: letzter-lauf.json unveraendert" "$(cat "$B/letzter-lauf.json")" '{"ergebnis": "vorher"}'
check "Fall 3: .laeuft des laufenden bleibt" "$(cat "$B/.laeuft")" '{"beginn": "laufend"}'

# ── Fall 4: Anführungszeichen, Backslash, Tab in der Meldung ────────────────
B="$TMP/b4"
FEHLER=$'pg_dump: error: database "convoy\\plan"\tfehlt'
lauf "$B" FAKE_DUMP_FEHLER="$FEHLER" BACKUP_AUSLOESER='por"tal' >/dev/null
check "Fall 4: letzter-lauf.json gueltig" "$(ja json_gueltig "$B/letzter-lauf.json")" ja
check "Fall 4: meldung unverfaelscht" \
    "$(feld "$B/letzter-lauf.json" 'd["meldung"].endswith(sys.argv[2])' "$FEHLER")" True
check "Fall 4: ausloeser unverfaelscht" "$(feld "$B/letzter-lauf.json" 'd["ausloeser"]')" 'por"tal'
check "Fall 4: .laeuft entfernt" "$(ja test -e "$B/.laeuft")" nein

# ── Fall 5: ohne flock (mkdir-Sperre) ───────────────────────────────────────
OHNE="$TMP/ohne-flock"
mkdir -p "$OHNE"
for t in bash env date mkdir chmod gzip sha256sum find du cut cat rm sed tail head \
         mv cp dirname basename stat wc tr ls sort mktemp sleep kill; do
    # Aus den Systemverzeichnissen, nicht aus dem PATH: dort koennen Wrapper liegen.
    for d in /usr/local/bin /usr/bin /bin; do
        if [ -x "$d/$t" ]; then ln -sf "$d/$t" "$OHNE/$t"; break; fi
    done
done
B="$TMP/b5"
RC="$(env PATH="$BIN:$OHNE" BACKUP_DIR="$B" bash "$INST/scripts/backup.sh" >"$TMP/out.log" 2>&1; echo $?)"
check "Fall 5: ohne flock Exit 0" "$RC" 0
check "Fall 5: ergebnis ok" "$(feld "$B/letzter-lauf.json" 'd["ergebnis"]')" ok
check "Fall 5: Sperrverzeichnis aufgeraeumt" "$(ja test -e "$B/.lock.d")" nein
mkdir -p "$B/.lock.d"; echo $$ > "$B/.lock.d/pid"      # lebender Halter
RC="$(env PATH="$BIN:$OHNE" BACKUP_DIR="$B" bash "$INST/scripts/backup.sh" >"$TMP/out.log" 2>&1; echo $?)"
check "Fall 5: Sperre gehalten Exit 75" "$RC" 75
check "Fall 5: Sperre des Halters bleibt" "$(ja test -d "$B/.lock.d")" ja
echo 999999 > "$B/.lock.d/pid"                          # toter Halter
RC="$(env PATH="$BIN:$OHNE" BACKUP_DIR="$B" bash "$INST/scripts/backup.sh" >"$TMP/out.log" 2>&1; echo $?)"
check "Fall 5: verwaiste Sperre uebernommen" "$RC" 0

# ── Fall 6: Aufbewahrung — Umgebung, sonst .env, sonst 30 ──────────────────
# Ein Lauf aus dem Portal (Updater) kennt die Umgebung der systemd-Unit nicht;
# der Installer schreibt BACKUP_RETENTION_DAYS deshalb auch in die .env.
ohne_ret() { env -u BACKUP_RETENTION_DAYS PATH="$BIN:$PATH" BACKUP_DIR="$1" "${@:2}" \
    bash "$INST/scripts/backup.sh" >"$TMP/out.log" 2>&1; echo $?; }
printf 'COMPOSE_PROJECT_NAME=convoyplan\nBACKUP_RETENTION_DAYS=14\n' > "$INST/.env"
B="$TMP/b6"
check "Fall 6: Exit 0" "$(ohne_ret "$B")" 0
check "Fall 6: Aufbewahrung aus der .env" "$(feld "$B/sicherungen.json" 'd["aufbewahrung_tage"]')" 14
check "Fall 6: Umgebung vor .env" "$(ohne_ret "$B" BACKUP_RETENTION_DAYS=7; feld "$B/sicherungen.json" 'd["aufbewahrung_tage"]')" "0
7"
rm -f "$INST/.env"
check "Fall 6: ohne beides 30" "$(ohne_ret "$B"; feld "$B/sicherungen.json" 'd["aufbewahrung_tage"]')" "0
30"

# ── Fall 7: Kopie außer Haus nach der Sicherung ─────────────────────────────
# offsite.sh laeuft erst, wenn der Status endgueltig ist: .laeuft weg, Sperre
# frei, letzter-lauf.json ok. Ein Fehler dort aendert den Backup-Exit nicht.
attrappe_offsite() {   # attrappe_offsite <exitcode>
    cat > "$INST/scripts/offsite.sh" <<ATTRAPPE
#!/usr/bin/env bash
{
  echo "aufgerufen=ja"
  echo "ausloeser=\${OFFSITE_AUSLOESER:-}"
  echo "backup_dir=\${BACKUP_DIR:-}"
  if [ -e "\$BACKUP_DIR/.laeuft" ]; then echo "laeuft=ja"; else echo "laeuft=nein"; fi
  if [ -d "\$BACKUP_DIR/.lock.d" ]; then echo "sperre=belegt"
  elif ! command -v flock >/dev/null 2>&1; then echo "sperre=frei"
  elif ( exec 8>>"\$BACKUP_DIR/.lock"; flock -n 8 ) 2>/dev/null; then echo "sperre=frei"
  else echo "sperre=belegt"; fi
  python3 -c "import json,sys; print('ergebnis=' + json.load(open(sys.argv[1]))['ergebnis'])" "\$BACKUP_DIR/letzter-lauf.json"
} > "$TMP/offsite.proto"
echo "offsite-ausgabe"
exit $1
ATTRAPPE
    chmod +x "$INST/scripts/offsite.sh"
    rm -f "$TMP/offsite.proto"
}
B="$TMP/b7"
attrappe_offsite 0
check "Fall 7: Exit 0" "$(lauf "$B" BACKUP_AUSLOESER=portal)" 0
proto() { grep "^$1=" "$TMP/offsite.proto" 2>/dev/null | cut -d= -f2-; }
check "Fall 7: offsite.sh aufgerufen" "$(proto aufgerufen)" ja
check "Fall 7: Ausloeser durchgereicht" "$(proto ausloeser)" portal
check "Fall 7: BACKUP_DIR durchgereicht" "$(proto backup_dir)" "$B"
check "Fall 7: .laeuft schon weg" "$(proto laeuft)" nein
check "Fall 7: Sperre schon frei" "$(proto sperre)" frei
check "Fall 7: letzter-lauf.json schon ok" "$(proto ergebnis)" ok
check "Fall 7: Ausgabe im Protokoll" "$(grep -c offsite-ausgabe "$TMP/out.log")" 1

# Fall 7b: ohne flock (mkdir-Sperre) ist das Sperrverzeichnis vorher weg
B="$TMP/b7b"
attrappe_offsite 0
SCHLANK="$TMP/bin-ohne-flock"; mkdir -p "$SCHLANK"
for t in bash env python3 cat chmod mv rm mkdir date du cut tail sort find gzip sed tr grep sha256sum mktemp dirname basename head stat kill printf; do
    p="/usr/bin/$t"
    [ -x "$p" ] || p="/bin/$t"
    [ -x "$p" ] || { echo "FAIL — Werkzeug fehlt fuer Fall 7b: $t"; FAILED=1; continue; }
    ln -sf "$p" "$SCHLANK/$t"
done
ln -sf "$BIN/docker" "$SCHLANK/docker"
check "Fall 7b: Exit 0 ohne flock" \
    "$(env PATH="$SCHLANK" BACKUP_DIR="$B" BACKUP_RETENTION_DAYS=30 "$SCHLANK/bash" "$INST/scripts/backup.sh" >"$TMP/out.log" 2>&1; echo $?)" 0
check "Fall 7b: offsite.sh aufgerufen" "$(proto aufgerufen)" ja
check "Fall 7b: Sperrverzeichnis schon weg" "$(proto sperre)" frei

# Fall 8: offsite.sh scheitert — Backup bleibt ok
B="$TMP/b8"
attrappe_offsite 1
check "Fall 8: Backup-Exit bleibt 0" "$(lauf "$B")" 0
check "Fall 8: offsite.sh lief" "$(proto aufgerufen)" ja
check "Fall 8: letzter-lauf.json ok" "$(feld "$B/letzter-lauf.json" 'd["ergebnis"]')" ok
attrappe_offsite 75
attrappe_offsite 1
sed -i 's|^echo "offsite-ausgabe"|echo "offsite-stderr-marke" >\&2|' "$INST/scripts/offsite.sh"
check "Fall 8: Backup-Exit 0 mit stderr der Attrappe" "$(lauf "$TMP/b8c")" 0
check "Fall 8: stderr von offsite.sh im Protokoll" "$(grep -c offsite-stderr-marke "$TMP/out.log")" 1
check "Fall 8: Exit-Meldung im Protokoll" "$(grep -c 'Kopie außer Haus endete mit Exit 1' "$TMP/out.log")" 1
attrappe_offsite 75
check "Fall 8: auch Exit 75 von offsite.sh aendert nichts" "$(lauf "$TMP/b8b")" 0

# Fall 9: Backup scheitert — kein Aufruf
B="$TMP/b9"
attrappe_offsite 0
check "Fall 9: Exit 1 bei Dump-Fehler" "$(lauf "$B" FAKE_DUMP_FEHLER=kaputt)" 1
check "Fall 9: offsite.sh nicht aufgerufen" "$(proto aufgerufen)" ""
# ... und bei gehaltener Sperre (Exit 75) ebenfalls nicht
B="$TMP/b9b"; mkdir -p "$B"
attrappe_offsite 0
( exec 9>>"$B/.lock"; flock -n 9; lauf "$B" >/dev/null; sleep 0 ) 
check "Fall 9: bei gehaltener Sperre nicht aufgerufen" "$(proto aufgerufen)" ""

# Fall 10: offsite.sh fehlt oder ist nicht ausfuehrbar — kein Fehler
B="$TMP/b10"
rm -f "$INST/scripts/offsite.sh"
check "Fall 10: ohne offsite.sh Exit 0" "$(lauf "$B")" 0
attrappe_offsite 0; chmod -x "$INST/scripts/offsite.sh"
check "Fall 10: nicht ausfuehrbar: Exit 0" "$(lauf "$TMP/b10b")" 0
check "Fall 10: nicht ausfuehrbar: nicht aufgerufen" "$(proto aufgerufen)" ""
rm -f "$INST/scripts/offsite.sh"

# ── Fall 11: Zeitplan beim Updater, Timer nur als Rueckfall ─────────────────
# BACKUP_ZEITPLAN=updater (Umgebung oder .env): der systemd-Timer sichert nur,
# wenn in den letzten 26 h keine fertige Sicherung entstand; Ziel und
# Aufbewahrung kommen aus der .env.
rein() {   # rein <env…> — Lauf ohne die Variablen der Unit; gibt den Exit-Code aus
    env -u BACKUP_DIR -u BACKUP_RETENTION_DAYS -u BACKUP_AUSLOESER -u BACKUP_ZEITPLAN \
        PATH="$BIN:$PATH" "$@" bash "$INST/scripts/backup.sh" >"$TMP/out.log" 2>&1
    echo $?
}
ordner_zahl() { (cd "$1" 2>/dev/null && ls -d 20* 2>/dev/null | wc -l | tr -d ' '); }
vor_stunden() { date -u -d "@$(( $(date +%s) - $1 * 3600 ))" +%Y-%m-%dT%H:%M:%SZ; }
fertige_sicherung() {   # fertige_sicherung <dir> <stunden-her>
    mkdir -p "$1/20261209-031500"
    printf '{"beginn": "%s", "ende": "%s", "groesse_bytes": 1, "version": "x"}\n' \
        "$(vor_stunden "$2")" "$(vor_stunden "$2")" > "$1/20261209-031500/status.json"
    echo '{"ergebnis": "ok", "ausloeser": "zeitplan"}' > "$1/letzter-lauf.json"
}

Z="$TMP/z1"
printf 'BACKUP_ZEITPLAN=updater\nSICHERUNG_ZIEL=%s\n' "$Z" > "$INST/.env"
fertige_sicherung "$Z" 1
attrappe_offsite 0
SUMME="$(sha256sum "$Z/letzter-lauf.json")"
check "Fall 11a: Timer bei frischer Sicherung Exit 0" "$(rein BACKUP_AUSLOESER=timer)" 0
check "Fall 11a: Hinweis im Protokoll" "$(grep -c 'Zeitplan beim Updater: frische Sicherung vorhanden — nichts zu tun' "$TMP/out.log")" 1
check "Fall 11a: letzter-lauf.json unveraendert" "$(sha256sum "$Z/letzter-lauf.json")" "$SUMME"
check "Fall 11a: kein neuer Ordner" "$(ordner_zahl "$Z")" 1
check "Fall 11a: ohne Sperre und Status" "$(ja test -e "$Z/.lock")" nein
check "Fall 11a: offsite.sh nicht aufgerufen" "$(proto aufgerufen)" ""

Z="$TMP/z2"
fertige_sicherung "$Z" 27
printf 'BACKUP_ZEITPLAN=updater\nSICHERUNG_ZIEL=%s\n' "$Z" > "$INST/.env"
check "Fall 11b: Timer ohne frische Sicherung Exit 0" "$(rein BACKUP_AUSLOESER=timer)" 0
check "Fall 11b: neuer Ordner" "$(ordner_zahl "$Z")" 2
check "Fall 11b: ausloeser timer" "$(feld "$Z/letzter-lauf.json" 'd["ausloeser"]')" timer

Z="$TMP/z3"
fertige_sicherung "$Z" 1
printf 'BACKUP_ZEITPLAN=updater\nSICHERUNG_ZIEL=%s\n' "$Z" > "$INST/.env"
check "Fall 11c: ohne Ausloeser Exit 0" "$(rein)" 0
check "Fall 11c: sichert trotz frischer" "$(ordner_zahl "$Z")" 2
check "Fall 11c: ausloeser timer" "$(feld "$Z/letzter-lauf.json" 'd["ausloeser"]')" timer

# Ohne BACKUP_ZEITPLAN ueberspringt auch der Timer nie (alter Zustand)
Z="$TMP/z3b"
fertige_sicherung "$Z" 1
rm -f "$INST/.env"
check "Fall 11c2: Timer ohne Zeitplan Exit 0" "$(rein BACKUP_DIR="$Z" BACKUP_AUSLOESER=timer)" 0
check "Fall 11c2: sichert" "$(ordner_zahl "$Z")" 2

# Nie zwei Verzeichnisse: die Unit gibt das alte Ziel vor, die .env das neue
ALT="$TMP/z4alt"; NEU="$TMP/z4neu"; mkdir -p "$ALT"
printf 'BACKUP_ZEITPLAN=updater\nSICHERUNG_ZIEL=%s\n' "$NEU" > "$INST/.env"
check "Fall 11d: Exit 0" "$(rein BACKUP_DIR="$ALT")" 0
check "Fall 11d: Ordner im neuen Ziel" "$(ordner_zahl "$NEU")" 1
check "Fall 11d: altes Ziel leer" "$(ls -A "$ALT" | wc -l | tr -d ' ')" 0

# Laeufe aus dem Updater behalten ihr BACKUP_DIR
M="$TMP/z5m"
check "Fall 11e: portal Exit 0" "$(rein BACKUP_DIR="$M" BACKUP_AUSLOESER=portal)" 0
check "Fall 11e: Ordner im Mount" "$(ordner_zahl "$M")" 1
check "Fall 11e: Ziel der .env unberuehrt" "$(ordner_zahl "$NEU")" 1
M2="$TMP/z5n"
check "Fall 11e: zeitplan Exit 0" "$(rein BACKUP_DIR="$M2" BACKUP_AUSLOESER=zeitplan)" 0
check "Fall 11e: zeitplan sichert im Mount" "$(ordner_zahl "$M2")" 1

# Aufbewahrung: bei updater gewinnt die .env, sonst die Umgebung
Z="$TMP/z6"; mkdir -p "$Z/20200101-000000"
touch -d "@$(( $(date +%s) - 20 * 86400 ))" "$Z/20200101-000000"
printf 'BACKUP_ZEITPLAN=updater\nSICHERUNG_ZIEL=%s\nBACKUP_RETENTION_DAYS=60\n' "$Z" > "$INST/.env"
check "Fall 11f: Exit 0" "$(rein BACKUP_RETENTION_DAYS=14)" 0
check "Fall 11f: .env gewinnt: Ordner bleibt" "$(ja test -d "$Z/20200101-000000")" ja
check "Fall 11f: aufbewahrung_tage 60" "$(feld "$Z/sicherungen.json" 'd["aufbewahrung_tage"]')" 60
Z="$TMP/z6b"; mkdir -p "$Z/20200101-000000"
touch -d "@$(( $(date +%s) - 20 * 86400 ))" "$Z/20200101-000000"
printf 'BACKUP_RETENTION_DAYS=60\n' > "$INST/.env"
check "Fall 11f: Gegenprobe Exit 0" "$(rein BACKUP_DIR="$Z" BACKUP_RETENTION_DAYS=14)" 0
check "Fall 11f: Gegenprobe Umgebung gewinnt: Ordner weg" "$(ja test -d "$Z/20200101-000000")" nein
check "Fall 11f: Gegenprobe 14" "$(feld "$Z/sicherungen.json" 'd["aufbewahrung_tage"]')" 14

# Ungueltiges SICHERUNG_ZIEL wird ignoriert
Z="$TMP/z7"
printf 'BACKUP_ZEITPLAN=updater\nSICHERUNG_ZIEL=relativ/x\n' > "$INST/.env"
check "Fall 11g: Exit 0" "$(rein BACKUP_DIR="$Z")" 0
check "Fall 11g: Ordner in der Umgebung" "$(ordner_zahl "$Z")" 1
rm -f "$INST/.env" "$INST/scripts/offsite.sh"

if [ "$FAILED" -ne 0 ]; then
    echo "test_backup_status: FEHLGESCHLAGEN"
    exit 1
fi
echo "test_backup_status: alles ok"
