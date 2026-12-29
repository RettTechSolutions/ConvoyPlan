"""Öffentliche Aktionsseite und Positionsverlauf.

Eine Aktionsseite zeigt ausgewählte Konvois einer Organisation öffentlich —
verzögert, vergröbert und ohne Einsatzdetails. Ausgeliefert wird sie nicht
von hier, sondern von einer eigenen Anwendung (Convoyplan-EventTracker), die
``GET /api/public/aktion/{slug}`` mit dem Abruf-Token abholt. Was diese
Antwort enthalten darf, steht in ``services/aktionsseite.py``.
"""
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class PublicTracker(Base):
    __tablename__ = "public_trackers"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    slug: Mapped[str] = mapped_column(String(32), unique=True)
    title: Mapped[str] = mapped_column(String(120))
    subtitle: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Freitext der Organisation („12 Lkw, rund 6 000 Päckchen") — nicht
    # berechnet, damit niemand aus der Seite die Ladung ableitet.
    facts: Mapped[str | None] = mapped_column(Text, nullable=True)
    theme: Mapped[str] = mapped_column(String(20), default="neutral")
    delay_minutes: Mapped[int] = mapped_column(Integer)
    # Zielort als Punkt zeigen (vergröbert) — sonst nur der Text.
    show_destination: Mapped[bool] = mapped_column(Boolean, default=False)
    # Den Punkt genau statt vergröbert — nur einen eigens gesetzten, nie das Ziel
    # aus der Planung (``aktionsseite.ziel_genau``).
    destination_exact: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    # Absender auf der Karte des Bots („von Jonas“). Aus: Name wird nicht gespeichert.
    show_sender: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # Wartende Fotos aus Foto-Link und WhatsApp der Presse privat in Telegram
    # zeigen. Aus, bis jemand es will: Die Bilder gehen dann ungeprüft zu Telegram.
    presse_karten_privat: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    # Seit wann; nur Beiträge ab dann bekommen eine Karte. Wer vorher hochgeladen
    # hat, hat den Hinweis auf Telegram nie gesehen.
    presse_karten_seit: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Zusatz der Organisation zur Begrüßung neuer Mitglieder und zur
    # angehefteten Anleitung in den Telegram-Gruppen („Treffpunkt 6 Uhr am
    # Bauhof“). Angehängt, nie statt des festen Textes: Der sagt, dass Fotos
    # öffentlich werden können, und das darf niemand wegkonfigurieren.
    welcome_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Danach gibt es die Seite nicht mehr, und es wird nicht mehr aufgezeichnet.
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # SHA-256 des Abruf-Tokens. Das Token selbst sieht man nur beim Anlegen
    # und beim Erneuern; es ist zufällig und lang genug, dass ein schneller
    # Hash reicht (anders als ein Passwort).
    fetch_token_hash: Mapped[str] = mapped_column(String(64))
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Bilanz nach der Rückkehr (services/aktionsseite_bilanz.py): Dank, eigene
    # Zahlen und Tage. Freigegeben ist sie, sobald ``bilanz_freigegeben_at`` steht.
    bilanz: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    bilanz_freigegeben_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    bilanz_von_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    convoys: Mapped[list["PublicTrackerConvoy"]] = relationship(
        back_populates="tracker",
        cascade="all, delete-orphan",
        order_by="PublicTrackerConvoy.position",
    )


class PublicTrackerConvoy(Base):
    __tablename__ = "public_tracker_convoys"

    tracker_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("public_trackers.id", ondelete="CASCADE"), primary_key=True
    )
    convoy_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("convoys.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    # Öffentlicher Name. Intern heißt so etwas „KV 3 / Los B", draußen
    # „Konvoi Bosnien" — der Konvoiname geht nie hinaus.
    display_name: Mapped[str] = mapped_column(String(100))
    destination_label: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Eigener Zielpunkt. Ohne ihn gilt das Ziel aus der Planung, sonst der letzte
    # Wegpunkt — beides ist manchmal nur die Fähre oder die Grenze (Migration 0069).
    destination_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    destination_lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    color: Mapped[str | None] = mapped_column(String(9), nullable=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    # Freigegebene Fassung der Bilanz: {km, fahrzeuge, laender, trail}. Eine Kopie,
    # weil die Retention den Verlauf dahinter löscht.
    bilanz: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)

    tracker: Mapped[PublicTracker] = relationship(back_populates="convoys")


class VehiclePositionTrail(Base):
    """Verlauf der Positionen, ausgedünnt — nur für Konvois an einer aktiven
    Aktionsseite. Geschrieben ausschließlich von ``positionsverlauf.aufzeichnen``."""

    __tablename__ = "vehicle_position_trail"

    convoy_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("convoys.id", ondelete="CASCADE"), primary_key=True
    )
    vehicle_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True
    )
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)


# ── Beiträge: Fotos aus Telegram ───────────────────────────────────────────
#
# Plan: docs/superpowers/plans/2026-10-13-fotos-auf-der-aktionsseite.md, § 7.
# Wo ein Beitrag liegt und ob er hinausgeht, entscheidet
# ``services/aktionsseite.py`` (``beitrag_position``, ``beitrag_sichtbar``);
# hier steht nur, was gespeichert wird.

BEITRAG_STATUS = ("wartet", "freigegeben", "abgelehnt", "zurueckgezogen")
BEITRAG_TEXT_MAX = 500
BILDER_JE_BEITRAG = 10
# Link-Beiträge (§ 11): nur diese Dienste, Regeln in ``services/aktionsseite_link.py``.
LINK_DIENSTE = ("instagram", "youtube", "facebook", "tiktok")
LINK_MAX = 300
# Woher der Zeitpunkt eines Foto-Link-Beitrags stammt, nach dem er an die Strecke
# gelegt wird: GPS des Bildes, Aufnahmezeit oder — wenn beides nichts taugt —
# der Eingang (den soll die Presse prüfen). ``hand``: Der Fahrer hat Ort oder
# Uhrzeit, die den Platz bestimmt hat, selbst gesetzt. ``presse``: nachträglich
# auf der Karte verschoben, in jedem Kanal (``aktionsseite_korrektur``).
ORT_QUELLEN = ("gps", "aufnahme", "eingang", "hand", "presse")


class PublicTrackerTelegram(Base):
    """Der Telegram-Bot einer Organisation — einer für alle ihre Seiten."""

    __tablename__ = "public_tracker_telegram"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    # Verschlüsselt über ``services/crypto.py``; angezeigt wird er nie wieder.
    bot_token_enc: Mapped[str] = mapped_column(Text)
    bot_username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Letzte verarbeitete ``update_id`` + 1 — Telegram liefert sonst alles
    # noch einmal.
    update_offset: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[str] = mapped_column(String(20), default="ungeprueft")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublicTrackerChat(Base):
    """Eine Telegram-Gruppe oder ein Thema darin, gebunden an genau einen
    Konvoi einer Aktionsseite. ``thread_id`` leer heißt: die ganze Gruppe."""

    __tablename__ = "public_tracker_chats"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tracker_id", "convoy_id"],
            ["public_tracker_convoys.tracker_id", "public_tracker_convoys.convoy_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("tracker_id", "convoy_id", name="uq_public_tracker_chats_konvoi"),
        # Ein Chat (oder ein Thema) gehört genau einem Konvoi. Zwei Indizes, weil
        # NULL in einem UNIQUE nicht gleich NULL ist.
        Index(
            "uq_public_tracker_chats_gruppe", "chat_id", unique=True,
            postgresql_where=text("thread_id IS NULL"),
        ),
        Index(
            "uq_public_tracker_chats_thema", "chat_id", "thread_id", unique=True,
            postgresql_where=text("thread_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tracker_id: Mapped[uuid.UUID] = mapped_column()
    convoy_id: Mapped[uuid.UUID] = mapped_column()
    chat_id: Mapped[int] = mapped_column(BigInteger)
    thread_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Nur intern, für die Zeile im Org-Admin.
    chat_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Die letzte Ansage des Bots in der Gruppe (Seite zu, Tagesgrenze) — damit
    # sie einmal kommt und nicht auf jedes Foto eines Albums.
    ansage_grund: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ansage_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Wann der Bot zuletzt die Zeile „WhatsApp-Beiträge warten“ in die Gruppe
    # gesetzt hat — eigener Zeitpunkt, ``ansage_*`` bleibt für Telegram.
    wa_hinweis_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Die Anleitung des Bots in der Gruppe (Antwort auf /verbinden, meist
    # angeheftet) und der SHA-256 des Textes, den sie gerade zeigt. Weicht der
    # vom Text ab, den sie jetzt hätte (Zusatz, Titel, Verzögerung geändert),
    # bearbeitet der Bot sie im nächsten Durchgang (``anleitungen_nachziehen``).
    anleitung_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    anleitung_stand: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublicTrackerWhatsApp(Base):
    """Die WhatsApp-Business-Nummer einer Organisation — eine für alle ihre Seiten.

    Token und App-Secret verschlüsselt über ``services/crypto.py``; das
    Verify-Token nur als SHA-256. ``webhook_schluessel`` steht in der Adresse
    des Webhooks und ordnet eine Anfrage der Organisation zu."""

    __tablename__ = "public_tracker_whatsapp"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    phone_number_id: Mapped[str] = mapped_column(String(32), unique=True)
    webhook_schluessel: Mapped[str] = mapped_column(String(43), unique=True)
    waba_id: Mapped[str] = mapped_column(String(32))
    token_enc: Mapped[str] = mapped_column(Text)
    app_secret_enc: Mapped[str] = mapped_column(Text)
    verify_token_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="ungeprueft")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublicTrackerWaAbsender(Base):
    """Ein Fahrer, der per WhatsApp an genau einen Konvoi schreibt. Die Nummer
    steht nie im Klartext: ``wa_hash`` (HMAC) zum Wiederfinden, ``wa_enc``
    (verschlüsselt) zum Antworten. Fällt der Konvoi aus der Seite, fällt die
    Verbindung mit; die Beiträge bleiben (``sender_wa_id`` wird leer)."""

    __tablename__ = "public_tracker_wa_absender"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tracker_id", "convoy_id"],
            ["public_tracker_convoys.tracker_id", "public_tracker_convoys.convoy_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("organization_id", "wa_hash", name="uq_public_tracker_wa_absender_nummer"),
        Index("ix_public_tracker_wa_absender_konvoi", "tracker_id", "convoy_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    tracker_id: Mapped[uuid.UUID] = mapped_column()
    convoy_id: Mapped[uuid.UUID] = mapped_column()
    wa_hash: Mapped[str] = mapped_column(String(64))
    wa_enc: Mapped[str] = mapped_column(Text)
    profil_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Für das 24-Stunden-Fenster, in dem WhatsApp freie Antworten erlaubt.
    letzte_nachricht_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    ansage_grund: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ansage_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublicTrackerWaEingang(Base):
    """Eine angenommene Webhook-Nachricht, die noch verarbeitet wird. Lebt
    Sekunden bis Minuten; ``wamid`` als Schlüssel fängt doppelte Zustellung ab."""

    __tablename__ = "public_tracker_wa_eingang"
    __table_args__ = (
        Index("ix_public_tracker_wa_eingang_org_zeit", "organization_id", "created_at"),
    )

    wamid: Mapped[str] = mapped_column(String(128), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE")
    )
    nutzlast: Mapped[dict] = mapped_column(JSONB)
    versuche: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublicTrackerPresse(Base):
    """Wer in Telegram freigeben darf — je Aktionsseite, an der Telegram-ID.

    Die ID kommt bei Long Polling von Telegram selbst und lässt sich nicht
    fälschen; der Anzeigename schon, er dient nur der Anzeige."""

    __tablename__ = "public_tracker_presse"

    tracker_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("public_trackers.id", ondelete="CASCADE"), primary_key=True
    )
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    display_name: Mapped[str] = mapped_column(String(255))
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Seit wann der Bot diese Person privat anschreiben darf; NULL = gar nicht
    # (nie gestartet oder blockiert).
    privat_seit: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    karten_aus: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    karte_laut_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Bis dahin schickt und bearbeitet der Bot hier nichts: gedrosselt oder ohne
    # Antwort. ``karten_fehler`` zählt Störungen in Folge, die Pause wächst mit.
    karten_faellig_ab: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    karten_fehler: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class PublicTrackerPresseKarte(Base):
    """Eine private Freigabekarte im Chat einer Presseperson — je Beitrag eine.

    ``stand`` ist der SHA-256 dessen, was die Karte gerade zeigt; der Abgleich
    der Bot-Schleife bearbeitet sie, wenn er abweicht. Seite und Beitrag sind
    ``SET NULL``: Auch dann muss der Bot das Bild noch aus dem Chat nehmen."""

    __tablename__ = "public_tracker_presse_karten"
    __table_args__ = (
        UniqueConstraint(
            "post_id", "telegram_user_id", name="uq_public_tracker_presse_karten_person"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    tracker_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("public_trackers.id", ondelete="SET NULL"), nullable=True
    )
    post_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("public_tracker_posts.id", ondelete="SET NULL"), nullable=True
    )
    telegram_user_id: Mapped[int] = mapped_column(BigInteger)
    # 0: Telegram hat die Karte abgelehnt. Die Zeile verhindert, dass derselbe
    # Beitrag es in jedem Durchgang wieder versucht.
    message_id: Mapped[int] = mapped_column(BigInteger)
    # Welches Bild die Nachricht gerade trägt: ``offen``, ``verdeckt`` oder
    # ``neutral`` (herausgenommen). NULL: eine Textnachricht, ohne Bild gesendet.
    bild: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # Die übrigen Nachrichten eines gezeigten Albums oder Videos.
    weitere_ids: Mapped[list[int]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    stand: Mapped[str] = mapped_column(String(64))
    # ``updated_at`` des Beitrags, aus dem ``stand`` stammt. Entschiedene
    # Beiträge schaut der Abgleich nur an, wenn es davon abweicht.
    beitrag_stand: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Solange steht auf der Karte eine Rückfrage statt ihres Inhalts; ``stand``
    # bleibt der des Inhalts.
    rueckfrage_bis: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Dann noch einmal ansehen, auch wenn der Beitrag sich nicht geändert hat.
    faellig_ab: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Wie oft ein Bild nicht aus dem Chat zu bekommen war.
    versuche: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublicTrackerPresseLink(Base):
    """Freigabe-Link für die Presse, ohne Konto — je Aktionsseite, befristet.

    Das Token steht nur als SHA-256 hier, wie das Abruf-Token. ``emails`` sind
    Adressen, an die der Link verschickt wurde (höchstens fünf); ``hinweis_at``
    merkt sich, wann zuletzt auf offene Beiträge hingewiesen wurde."""

    __tablename__ = "public_tracker_presse_links"
    __table_args__ = (
        CheckConstraint("cardinality(emails) <= 5", name="ck_public_tracker_presse_links_emails"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tracker_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("public_trackers.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    emails: Mapped[list[str]] = mapped_column(
        ARRAY(String(254)), default=list, server_default=text("'{}'")
    )
    hinweis_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublicTrackerCode(Base):
    """Einmalcode zum Verbinden einer Gruppe, Presse-Code zum Eintragen.

    Nur als SHA-256, wie das Abruf-Token. ``verbinden`` nennt den Konvoi,
    ``whatsapp`` nennen den Konvoi, ``presse`` nicht."""

    __tablename__ = "public_tracker_codes"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tracker_id", "convoy_id"],
            ["public_tracker_convoys.tracker_id", "public_tracker_convoys.convoy_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "art IN ('verbinden', 'presse', 'whatsapp')", name="ck_public_tracker_codes_art"
        ),
        CheckConstraint(
            "(art IN ('verbinden', 'whatsapp')) = (convoy_id IS NOT NULL)",
            name="ck_public_tracker_codes_konvoi",
        ),
    )

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    tracker_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("public_trackers.id", ondelete="CASCADE"), index=True
    )
    convoy_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    art: Mapped[str] = mapped_column(String(10))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublicTrackerFotoLink(Base):
    """Upload-Link für Fahrer, je Konvoi einer Seite und befristet. Fotos aus dem
    Browser, ohne Konto und ohne Messenger.

    Das Token steht nur als SHA-256 hier, wie beim Presse-Link."""

    __tablename__ = "public_tracker_foto_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tracker_id", "convoy_id"],
            ["public_tracker_convoys.tracker_id", "public_tracker_convoys.convoy_id"],
            ondelete="CASCADE",
        ),
        Index("ix_public_tracker_foto_links_konvoi", "tracker_id", "convoy_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tracker_id: Mapped[uuid.UUID] = mapped_column()
    convoy_id: Mapped[uuid.UUID] = mapped_column()
    name: Mapped[str] = mapped_column(String(80))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublicTrackerFotoGeraet(Base):
    """Ein Browser, der über einen Foto-Link hochlädt. Daran hängen Freigabe und
    Sperre; die Kennung selbst steht nur als Hash hier."""

    __tablename__ = "public_tracker_foto_geraete"
    __table_args__ = (
        UniqueConstraint("link_id", "kennung_hash", name="uq_public_tracker_foto_geraete_kennung"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    link_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("public_tracker_foto_links.id", ondelete="CASCADE")
    )
    kennung_hash: Mapped[str] = mapped_column(String(64))
    # Leer heißt „neu“: Für neue Geräte gelten engere Grenzen für wartende Beiträge.
    freigegeben_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gesperrt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublicTrackerPost(Base):
    """Ein Beitrag: eine Nachricht mit Foto oder ein Album, samt Text.

    ``text_raw`` ist die Bildunterschrift aus Telegram und geht nie hinaus;
    hinaus geht ``text_public``, den die Presse freigegeben hat. Absender und
    Prüfer sind intern — für die Karte in der Gruppe und das Audit-Log."""

    __tablename__ = "public_tracker_posts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tracker_id", "convoy_id"],
            ["public_tracker_convoys.tracker_id", "public_tracker_convoys.convoy_id"],
            ondelete="CASCADE",
        ),
        # Fällt der andere Konvoi von der Seite, steht der Beitrag wieder beim eigenen.
        ForeignKeyConstraint(
            ["tracker_id", "gezeigt_bei"],
            ["public_tracker_convoys.tracker_id", "public_tracker_convoys.convoy_id"],
            ondelete="SET NULL (gezeigt_bei)", name="fk_public_tracker_posts_gezeigt_bei",
        ),
        CheckConstraint(
            "status IN ('wartet', 'freigegeben', 'abgelehnt', 'zurueckgezogen')",
            name="ck_public_tracker_posts_status",
        ),
        CheckConstraint(
            f"char_length(text_public) <= {BEITRAG_TEXT_MAX}",
            name="ck_public_tracker_posts_text",
        ),
        CheckConstraint(
            "(link_url IS NULL) = (link_dienst IS NULL) AND "
            f"char_length(link_url) <= {LINK_MAX} AND "
            "link_dienst IN (" + ", ".join(f"'{d}'" for d in LINK_DIENSTE) + ")",
            name="ck_public_tracker_posts_link",
        ),
        CheckConstraint(
            "quelle IN ('telegram', 'whatsapp', 'foto_link')",
            name="ck_public_tracker_posts_quelle",
        ),
        CheckConstraint(
            "ort_quelle IN (" + ", ".join(f"'{o}'" for o in ORT_QUELLEN) + ")",
            name="ck_public_tracker_posts_ort_quelle",
        ),
        # Geht die Antwort verloren, sendet der Browser dieselbe ``upload_id``
        # noch einmal — das darf nur einen Beitrag ergeben.
        Index(
            "uq_public_tracker_posts_upload", "foto_link_id", "upload_id", unique=True,
            postgresql_where=text("upload_id IS NOT NULL"),
        ),
        # Je Upload gezählt (wartende Beiträge je Gerät und Link), und zwar unter
        # der Sperre des Konvois; auch das SET NULL beim Aufräumen sucht danach.
        Index(
            "ix_public_tracker_posts_foto_geraet", "foto_geraet_id",
            postgresql_where=text("foto_geraet_id IS NOT NULL"),
        ),
        Index(
            "ix_public_tracker_posts_foto_link", "foto_link_id",
            postgresql_where=text("foto_link_id IS NOT NULL"),
        ),
        Index("ix_public_tracker_posts_konvoi_zeit", "tracker_id", "convoy_id", "taken_at"),
        # Telegram liefert eine Nachricht unter Umständen zweimal; ein Album
        # kommt als mehrere Updates. Beides darf nur einen Beitrag ergeben.
        Index(
            "uq_public_tracker_posts_nachricht", "chat_id", "message_id", unique=True,
            postgresql_where=text("chat_id IS NOT NULL"),
        ),
        Index(
            "uq_public_tracker_posts_album", "chat_id", "media_group_id", unique=True,
            postgresql_where=text("media_group_id IS NOT NULL"),
        ),
        # WhatsApp liefert ebenfalls mehrfach zu; ``wamid`` ist je Nachricht eindeutig.
        Index(
            "uq_public_tracker_posts_wamid", "wa_message_id", unique=True,
            postgresql_where=text("wa_message_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Zufällig, geht hinaus — die Datenbank-Kennung nicht.
    public_id: Mapped[str] = mapped_column(String(32), unique=True)
    tracker_id: Mapped[uuid.UUID] = mapped_column()
    convoy_id: Mapped[uuid.UUID] = mapped_column()
    quelle: Mapped[str] = mapped_column(String(20), default="telegram")
    # Beim Hochladen stand der Hinweis auf Telegram nicht da: nie eine private Karte.
    # Vorgabe ja: Ein älteres Backend kennt weder Spalte noch Hinweis.
    ohne_telegram: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    media_group_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    wa_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Der Absender in WhatsApp; verschwindet er (Konvoi raus, Verbindung beendet),
    # bleibt der Beitrag ohne ihn.
    sender_wa_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("public_tracker_wa_absender.id", ondelete="SET NULL"), nullable=True
    )
    # Foto-Link: Link und Gerät dürfen verschwinden, der Beitrag bleibt.
    foto_link_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("public_tracker_foto_links.id", ondelete="SET NULL"), nullable=True
    )
    foto_geraet_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("public_tracker_foto_geraete.id", ondelete="SET NULL"), nullable=True
    )
    upload_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    ort_quelle: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # Die Presse hat ihn auf den Weg eines anderen Konvois der Seite gelegt.
    # ``convoy_id`` bleibt der Zugang, über den er kam.
    gezeigt_bei: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    # Die von der Presse gewählte Stelle ``{lat, lon, bei}``; ``bei`` ist das
    # ``gezeigt_bei`` von damals. Lesen nur über ``aktionsseite.gewaehlter_ort``.
    ort_position: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # Die eine Nachricht des Bots je Beitrag, die er bei jedem Wechsel bearbeitet.
    card_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Telegram und WhatsApp: ``message.date`` — nicht EXIF, das stellt jedes
    # Handy anders und lässt sich frei setzen. Bei ``foto_link`` stammt der Wert
    # dagegen aus Angaben des Telefons (GPS, Aufnahmezeit). Deshalb schützt dort
    # erst ``created_at`` vor zu frühem Erscheinen (``aktionsseite._beitraege``):
    # Der Eingang muss Serverzeit bleiben, nie etwas vom Client.
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Späterer Termin der Presse (``/ab``); nie früher als die Regeln.
    not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="wartet")
    text_raw: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_public: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Link-Beitrag statt Fotos (§ 11): bereinigte Adresse eines bekannten
    # Dienstes. Steht fest, sobald der Beitrag angelegt ist — eine Bearbeitung
    # in Telegram ändert nur den Text.
    link_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    link_dienst: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Hat die Presse den Text geändert, ersetzt eine Bearbeitung in Telegram
    # ihn nicht mehr — nach der Freigabe ohnehin nie.
    text_edited_by_presse: Mapped[bool] = mapped_column(Boolean, default=False)
    sender_telegram_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sender_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reviewed_by_telegram_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Freigabe über einen Presse-Link (ohne Konto): genau eines der drei
    # ``reviewed_by_*`` ist gesetzt. Der Link kann gelöscht werden, der Beitrag bleibt.
    reviewed_by_presse_link_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("public_tracker_presse_links.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    public_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Für die Bilanz ausgewählt: überlebt die Retention, solange er freigegeben ist.
    # Der Ort steht daneben, weil er sich ohne Verlauf nicht mehr bestimmen lässt.
    in_bilanz: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    bilanz_position: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # Die Karte in der Gruppe ist nicht auf dem Stand (Telegram hat mit 429
    # gedrosselt): ab dann neu senden oder bearbeiten. In der Datenbank, damit
    # ein Neustart die Warteschlange nicht verliert.
    karte_faellig_ab: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    photos: Mapped[list["PublicTrackerPhoto"]] = relationship(
        back_populates="post",
        cascade="all, delete-orphan",
        order_by="PublicTrackerPhoto.position",
    )
    # Video-Beitrag: das Video selbst; sein Standbild ist das einzige Foto.
    video: Mapped["PublicTrackerVideo | None"] = relationship(
        back_populates="post", cascade="all, delete-orphan", uselist=False,
    )
    # Mitgeladen, weil Freigabe-Listen je Beitrag zeigen, ob das Gerät neu ist.
    foto_geraet: Mapped["PublicTrackerFotoGeraet | None"] = relationship(lazy="selectin")


class PublicTrackerPhoto(Base):
    """Ein Bild eines Beitrags. Die Bytes liegen in ``public_tracker_photo_data``,
    damit eine Liste von Beiträgen nie Bilder lädt."""

    __tablename__ = "public_tracker_photos"
    __table_args__ = (
        UniqueConstraint("post_id", "position", name="uq_public_tracker_photos_platz"),
        CheckConstraint(
            f"position >= 0 AND position < {BILDER_JE_BEITRAG}",
            name="ck_public_tracker_photos_platz",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    post_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("public_tracker_posts.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)
    public_id: Mapped[str] = mapped_column(String(32), unique=True)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)

    post: Mapped[PublicTrackerPost] = relationship(back_populates="photos")


class PublicTrackerPhotoData(Base):
    """Die Bytes eines Bildes, neu kodiert und ohne Metadaten
    (``services/aktionsseite_bild.py``). In der Datenbank statt im
    Dateisystem: Sie liegen damit im vorhandenen Backup."""

    __tablename__ = "public_tracker_photo_data"

    photo_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("public_tracker_photos.id", ondelete="CASCADE"), primary_key=True
    )
    gross: Mapped[bytes] = mapped_column(LargeBinary)
    klein: Mapped[bytes] = mapped_column(LargeBinary)


class PublicTrackerVideo(Base):
    """Ein Video eines Beitrags, neu kodiert im Medien-Container
    (``services/aktionsseite_video.py``). Die Datei liegt unter
    ``/uploads/aktionsseite/videos/<public_id>.mp4`` — mit dem Upload-Volume im
    Backup, aber nicht in der Datenbank: bis 24 Megabyte je Video gehören nicht in
    jede Sicherung der Tabellen. Fällt die Zeile (Retention, Konvoi aus der
    Seite, Seite gelöscht), räumt ``aufraeumen`` die Datei weg.

    Das Standbild ist das einzige ``PublicTrackerPhoto`` des Beitrags."""

    __tablename__ = "public_tracker_videos"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    post_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("public_tracker_posts.id", ondelete="CASCADE"), unique=True
    )
    public_id: Mapped[str] = mapped_column(String(32), unique=True)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    seconds: Mapped[float] = mapped_column(Float)
    # Ton geht mit hinaus; abgespielt wird stumm, bis jemand ihn einschaltet.
    sound: Mapped[bool] = mapped_column(Boolean)
    bytes: Mapped[int] = mapped_column(Integer)

    post: Mapped[PublicTrackerPost] = relationship(back_populates="video")
