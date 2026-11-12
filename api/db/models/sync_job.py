import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, SmallInteger, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from api.db.base import Base

ESTADOS_JOB = ("pendiente", "en_progreso", "completo", "error")
ESTADOS_CALLBACK = ("pendiente", "entregado", "fallido")


class SyncJob(Base):
    """Cola de trabajos de sincronizacion, respaldada en Postgres. Reemplaza a un broker
    externo (Celery/Redis): solo puede haber una sesion de Playwright activa a la vez, asi
    que no hay paralelismo real que ganar con un broker distribuido."""

    __tablename__ = "sync_job"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Un job apunta a UNA causa: `causa_id` (civil), `causa_familia_id` (familia),
    # `causa_laboral_id` (laboral) o `causa_cobranza_id` (cobranza), nunca mas de una ni
    # ninguna (ver CheckConstraint). El worker despacha por cual venga.
    causa_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("causas.id", ondelete="CASCADE"), nullable=True, index=True
    )
    causa_familia_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("causas_familia.id", ondelete="CASCADE"), nullable=True, index=True
    )
    causa_laboral_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("causas_laboral.id", ondelete="CASCADE"), nullable=True, index=True
    )
    causa_cobranza_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("causas_cobranza.id", ondelete="CASCADE"), nullable=True, index=True
    )
    causa_penal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("causas_penal.id", ondelete="CASCADE"), nullable=True, index=True
    )
    causa_apelaciones_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("causas_apelaciones.id", ondelete="CASCADE"), nullable=True, index=True
    )
    causa_suprema_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("causas_suprema.id", ondelete="CASCADE"), nullable=True, index=True
    )
    estado: Mapped[str] = mapped_column(String(15), nullable=False, default="pendiente")
    intentos: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_mensaje: Mapped[str | None] = mapped_column(String(2000), nullable=True)

    # Credenciales de PJUD para causas privadas, cifradas con Fernet (ver api/civil/cripto.py).
    # Solo presentes mientras el job esta pendiente/en_progreso: el worker las borra al
    # llegar a un estado terminal. metodo_login: 1 = Clave Poder Judicial, 2 = Clave Unica.
    rut_cifrado: Mapped[str | None] = mapped_column(String(500), nullable=True)
    clave_cifrada: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    metodo_login: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)

    # Callback opcional del cliente: al llegar el job a un estado terminal el worker le hace
    # POST (ver worker/callback.py). `callback_estado`: NULL = sin callback; "pendiente" =
    # falta entregar (o reintentar); "entregado" / "fallido" = terminal. Se conserva en la fila
    # (no en memoria) para retomar los reintentos si el worker se reinicia.
    callback_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    callback_estado: Mapped[str | None] = mapped_column(String(15), nullable=True)
    callback_intentos: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default="0")
    callback_proximo_intento: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    callback_mensaje_error: Mapped[str | None] = mapped_column(String(2000), nullable=True)

    encolado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    iniciado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finalizado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(f"estado IN {ESTADOS_JOB}", name="ck_sync_job_estado"),
        CheckConstraint(
            f"callback_estado IS NULL OR callback_estado IN {ESTADOS_CALLBACK}", name="ck_sync_job_callback_estado"
        ),
        CheckConstraint(
            "(CASE WHEN causa_id IS NOT NULL THEN 1 ELSE 0 END) "
            "+ (CASE WHEN causa_familia_id IS NOT NULL THEN 1 ELSE 0 END) "
            "+ (CASE WHEN causa_laboral_id IS NOT NULL THEN 1 ELSE 0 END) "
            "+ (CASE WHEN causa_cobranza_id IS NOT NULL THEN 1 ELSE 0 END) "
            "+ (CASE WHEN causa_penal_id IS NOT NULL THEN 1 ELSE 0 END) "
            "+ (CASE WHEN causa_apelaciones_id IS NOT NULL THEN 1 ELSE 0 END) "
            "+ (CASE WHEN causa_suprema_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
            name="ck_sync_job_una_causa",
        ),
    )
