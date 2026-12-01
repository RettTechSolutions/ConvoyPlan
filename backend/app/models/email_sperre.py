"""Adressen, an die nichts mehr geschickt wird — gesperrt nach einem Rückläufer.

Eine Zeile je Adresse. Entsteht, wenn die Bounce-Auswertung
(`services/bounces.py`) im Absenderpostfach einen endgültigen Rückläufer
(RFC 3464, `Action: failed`, Status 5.x.x) zu einer Mail von ConvoyPlan findet.
`_send_html_email` fragt vor jedem Versand hier nach; jeder weitere Versuch an
diese Adresse wäre nur ein weiterer Rückläufer.

Aufbewahrung: `RETENTION_EMAIL_SPERREN_DAYS` (Standard 365) nach dem letzten
Rückläufer, danach räumt der Retention-Job die Zeile ab. Ein Superadmin kann
eine Adresse jederzeit entsperren (Postfach wieder eingerichtet, Tippfehler im
Konto korrigiert).
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class EmailSperre(Base):
    __tablename__ = "email_sperren"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Normalisiert (getrimmt, klein) — wie überall, wo Adressen verglichen werden.
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    # Erweiterter Statuscode aus dem Rückläufer, z. B. „5.1.1" (Postfach unbekannt).
    status: Mapped[str] = mapped_column(String(16))
    # Begründung des empfangenden Servers (Diagnostic-Code), gekürzt.
    diagnose: Mapped[str | None] = mapped_column(String(500), nullable=True)
    erstmals_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    zuletzt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    anzahl: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
