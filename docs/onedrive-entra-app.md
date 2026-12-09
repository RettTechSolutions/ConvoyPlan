# OneDrive als Ziel der Kopie außer Haus: Entra-App des Herstellers

Das Portal meldet OneDrive per Gerätecode an (Device Code Flow, `backend/app/services/onedrive.py`).
Dafür braucht es **eine** öffentliche Client-App in Microsoft Entra, die der Hersteller registriert
und deren Client-ID im Code steht. Ohne Client-ID bietet keine Instanz OneDrive an
(`onedrive_verfuegbar` false, Endpunkte 404); `scripts/offsite-einrichten.sh` bleibt der Weg mit
eigener App.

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
   eintragen und ausliefern. Sie ist kein Geheimnis.

Wer die App löscht oder die Flows abschaltet, legt jedes im Portal eingerichtete OneDrive-Ziel still:
rclone erneuert das Token mit derselben Client-ID.
