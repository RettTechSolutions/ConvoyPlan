# OneDrive als Ziel der Kopie außer Haus: Entra-App des Herstellers

Das Portal meldet OneDrive per Gerätecode an (Device Code Flow, `backend/app/services/onedrive.py`).
Dafür braucht es **eine** öffentliche Client-App in Microsoft Entra, die der Hersteller registriert
und deren Client-ID im Code steht. **Solange `ONEDRIVE_CLIENT_ID` leer ist, gibt es keine OneDrive-Kachel**:
`onedrive_verfuegbar` ist false, die Endpunkte `…/offsite/onedrive/*` antworten 404. Der Weg über
`scripts/offsite-einrichten.sh --art rclone` (eigene App, auf dem Server) bleibt davon unberührt.
Zugangsdaten und Token gehen nie in dieses Repo; die Client-ID ist öffentlich und kein Geheimnis.

**Ohne diese App geht OneDrive trotzdem**, auch im Portal: Der Eintrag „Microsoft OneDrive / SharePoint
(Token)“ (`onedrive_token` in `backend/app/services/offsite_register.py`, Art `rclone_typ`) nimmt die Ausgabe
von `rclone authorize "onedrive"`, die der Betreiber auf einem Rechner mit Browser erzeugt — mit der
gemeinsamen App von rclone, ohne Entra-Mandanten beim Hersteller oder Kunden. Laufwerks-ID und -typ fragt das
Backend mit dem Token bei Graph ab (`onedrive.laufwerk`). Die App hier macht nur den bequemeren Gerätecode-Weg
(„Microsoft OneDrive (Anmeldung)“) möglich. Anleitung: Wiki, „Kopie außer Haus“, „Cloud-Laufwerke per
`rclone authorize`“.

## Registrieren

1. Entra Admin Center → *App-Registrierungen* → *Neue Registrierung*.
2. Unterstützte Kontotypen: **Konten in einem beliebigen Organisationsverzeichnis und persönliche
   Microsoft-Konten** (Multitenant + persönliche Konten). Keine Umleitungs-URI.
3. *Authentifizierung* → *Erweiterte Einstellungen* → **Öffentliche Clientflows zulassen** („Allow
   public client flows“) auf **Ja**. Kein Clientgeheimnis anlegen — die App ist öffentlich.
4. *API-Berechtigungen* → Microsoft Graph, **delegiert**: `Files.ReadWrite.All` und `offline_access`
   (ohne `offline_access` gibt es kein Refresh-Token, und das Ziel verfiele nach einer Stunde).
   Keine Administratorzustimmung im eigenen Mandanten nötig; Organisationen, die Benutzern die
   Zustimmung verbieten, müssen sie selbst erteilen — das Portal sagt das (`zustimmung`).
5. Die **Anwendungs-ID (Client-ID)** in `ONEDRIVE_CLIENT_ID` in `backend/app/services/onedrive.py`
   eintragen (die Konstante, nie eine Umgebungsvariable — wie die Wurzeln der Lizenzkette) und mit einem
   Release ausliefern. Erlaubt sind Buchstaben, Ziffern und `-`, höchstens 64 Zeichen. Sie ist kein Geheimnis.
6. **Publisher-Verifizierung (empfohlen):** Die App im Partner Center dem verifizierten Herausgeber zuordnen
   (*Branding und Eigenschaften* → *Herausgeber verifizieren*). Ohne sie können Firmen-Tenants die Zustimmung
   verbieten oder an einen Administrator verweisen (`AADSTS65001`); das Portal zeigt dann den Hinweis „Ihr
   Microsoft-Konto oder Ihre Organisation lässt die App nicht zu“. Mit ihr bleibt es für Benutzer-Zustimmung
   offen, wo der Mandant verifizierte Apps zulässt.

## Prüfen

Gegen echtes Microsoft nur im Betrieb, nicht in der CI (`backend/tests/test_offsite_onedrive.py` stellt
Microsoft nach): in Admin → System → Sicherung → Kopie außer Haus → Ziel hinzufügen → OneDrive den Code
eingeben, mit einem privaten und einem Firmenkonto anmelden, ein Ziel anlegen und nach der Wartezeit eine
Sicherung hochladen.

Wer die App löscht oder die Flows abschaltet, legt jedes im Portal eingerichtete OneDrive-Ziel still:
rclone erneuert das Token mit derselben Client-ID.
