"""Modelos de la competencia Corte Suprema (recursos). Tablas propias (`*_suprema`). Ver
"solicitud Corte Suprema.md".

Una causa de Suprema es un RECURSO (apelacion de proteccion/amparo, queja, casacion, ...) que
llega a la Corte Suprema desde una Corte de Apelaciones, la cual a su vez conoce una causa de
primera instancia. La Consulta Unificada solo busca por Rol + Ano (el Rol no trae libro: el
libro, p. ej. "Criminal / 23414 - 2026", viene en el detalle), asi que la clave natural es
(rol, anio, caratulado); `caratulado` es "" si el cliente no lo informo.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.db.base import Base

ESTADOS_SYNC = ("Pendiente", "Sincronizando", "Completo", "Error")


class CausaSuprema(Base):
    __tablename__ = "causas_suprema"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    rol: Mapped[int] = mapped_column(Integer, nullable=False)
    anio: Mapped[int] = mapped_column(Integer, nullable=False)
    caratulado: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")

    # Cabecera pestana "Corte Suprema".
    libro_texto: Mapped[str | None] = mapped_column(String(120), nullable=True)  # "Criminal / 23414 - 2026"
    fecha: Mapped[str | None] = mapped_column(String(20), nullable=True)
    estado_procesal: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ubicacion: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tipo: Mapped[str | None] = mapped_column(String(300), nullable=True)  # "(Crimen) Apelación Amparo"
    movimiento_exp: Mapped[str | None] = mapped_column(String(300), nullable=True)
    certificado_envio_color: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ebook_color: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Pestana "Observacion": {"Tomo Principal": ..., "Naturaleza del Recurso": ..., ...} crudo.
    observacion = mapped_column(JSONB, nullable=True)

    # Pestana "Expediente Corte Apelaciones" (recurso de origen en la Corte de Apelaciones).
    ap_corte: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ap_libro: Mapped[str | None] = mapped_column(String(80), nullable=True)
    ap_rol_ingreso: Mapped[str | None] = mapped_column(String(60), nullable=True)  # "362 - 2024"
    ap_recurso: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Relacion con la causa de Apelaciones YA existente en nuestro sistema (best effort).
    causa_apelaciones_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)

    # Pestana "Expediente Primera Instancia" (sin login: "Expediente reservado").
    origen_rol: Mapped[str | None] = mapped_column(String(60), nullable=True)  # "C - 711 - 2026"
    origen_ruc: Mapped[str | None] = mapped_column(String(60), nullable=True)
    origen_fecha_ingreso: Mapped[str | None] = mapped_column(String(20), nullable=True)
    origen_caratulado: Mapped[str | None] = mapped_column(String(500), nullable=True)
    origen_materia: Mapped[str | None] = mapped_column(String(300), nullable=True)
    origen_tribunal: Mapped[str | None] = mapped_column(String(200), nullable=True)
    origen_pais: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Relacion con la causa origen YA existente en nuestro sistema (best effort, sin FK
    # porque puede ser de cualquier competencia).
    causa_origen_competencia: Mapped[str | None] = mapped_column(String(20), nullable=True)
    causa_origen_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)

    visibilidad: Mapped[str | None] = mapped_column(String(10), nullable=True)
    estado_sync: Mapped[str] = mapped_column(String(15), nullable=False, default="Pendiente")
    sync_detalle: Mapped[str | None] = mapped_column(String(300), nullable=True)
    sync_iniciado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fecha_ultima_sincronizacion: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ultimo_error: Mapped[str | None] = mapped_column(String(2000), nullable=True)

    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("rol", "anio", "caratulado", name="uq_causas_suprema_clave_natural"),
        CheckConstraint(f"estado_sync IN {ESTADOS_SYNC}", name="ck_causas_suprema_estado_sync"),
    )

    @property
    def rit(self) -> str:
        """Etiqueta para logs (el worker la usa igual que `rol_formateado` en civil)."""
        return f"Suprema {self.rol}-{self.anio}"


def _causa_fk():
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("causas_suprema.id", ondelete="CASCADE"), nullable=False, index=True
    )


class DocumentoSuprema(Base):
    """Registro idempotente de un archivo descargado de una causa de Suprema."""

    __tablename__ = "documentos_suprema"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    causa_suprema_id: Mapped[uuid.UUID] = _causa_fk()
    categoria: Mapped[str] = mapped_column(String(40), nullable=False)
    clave_logica: Mapped[str] = mapped_column(String(160), nullable=False)
    nombre_archivo: Mapped[str] = mapped_column(String(160), nullable=False)
    ruta_archivo: Mapped[str] = mapped_column(String(1000), nullable=False)
    hash_contenido_fila_padre: Mapped[str | None] = mapped_column(String(64), nullable=True)
    referencia_origen: Mapped[str | None] = mapped_column(String(300), nullable=True)

    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (UniqueConstraint("causa_suprema_id", "clave_logica", name="uq_documentos_suprema_causa_clave"),)


class MovimientoSuprema(Base):
    """Pestana "Movimientos". Folio unico por causa (no hay cuadernos); `ocurrencia`
    desambigua folios repetidos."""

    __tablename__ = "movimientos_suprema"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    causa_suprema_id: Mapped[uuid.UUID] = _causa_fk()
    folio: Mapped[int] = mapped_column(Integer, nullable=False)
    ocurrencia: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    orden: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    anio: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fecha_tramite: Mapped[str | None] = mapped_column(String(60), nullable=True)
    tramite: Mapped[str | None] = mapped_column(String(300), nullable=True)
    descripcion_tramite: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    correlativo: Mapped[str | None] = mapped_column(String(60), nullable=True)
    salas: Mapped[str | None] = mapped_column(String(200), nullable=True)
    estado: Mapped[str | None] = mapped_column(String(100), nullable=True)
    hash_contenido: Mapped[str] = mapped_column(String(64), nullable=False)

    docs: Mapped[list["MovimientoSupremaDoc"]] = relationship(
        back_populates="movimiento", cascade="all, delete-orphan", order_by="MovimientoSupremaDoc.orden"
    )
    anexos: Mapped[list["MovimientoSupremaAnexo"]] = relationship(
        back_populates="movimiento", cascade="all, delete-orphan", order_by="MovimientoSupremaAnexo.orden"
    )

    __table_args__ = (
        Index("uq_movimientos_suprema_causa_folio", "causa_suprema_id", "folio", "ocurrencia", unique=True),
    )


class MovimientoSupremaDoc(Base):
    __tablename__ = "movimientos_suprema_docs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    movimiento_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("movimientos_suprema.id", ondelete="CASCADE"), nullable=False, index=True
    )
    documento_id = mapped_column(UUID(as_uuid=True), ForeignKey("documentos_suprema.id"), nullable=True)
    orden: Mapped[int] = mapped_column(Integer, nullable=False)
    color: Mapped[str | None] = mapped_column(String(32), nullable=True)

    movimiento: Mapped["MovimientoSuprema"] = relationship(back_populates="docs")

    __table_args__ = (UniqueConstraint("movimiento_id", "orden", name="uq_mov_suprema_doc_orden"),)


class MovimientoSupremaAnexo(Base):
    __tablename__ = "movimientos_suprema_anexos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    movimiento_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("movimientos_suprema.id", ondelete="CASCADE"), nullable=False, index=True
    )
    documento_id = mapped_column(UUID(as_uuid=True), ForeignKey("documentos_suprema.id"), nullable=True)
    orden: Mapped[int] = mapped_column(Integer, nullable=False)
    color: Mapped[str | None] = mapped_column(String(32), nullable=True)
    fecha: Mapped[str | None] = mapped_column(String(60), nullable=True)
    referencia: Mapped[str | None] = mapped_column(String(300), nullable=True)

    movimiento: Mapped["MovimientoSuprema"] = relationship(back_populates="anexos")

    __table_args__ = (UniqueConstraint("movimiento_id", "orden", name="uq_mov_suprema_anexo_orden"),)


class LitiganteSuprema(Base):
    """Pestana "Litigantes" (nombre en la API: `liquidantes`, ver Solicitud)."""

    __tablename__ = "litigantes_suprema"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    causa_suprema_id: Mapped[uuid.UUID] = _causa_fk()
    sujeto: Mapped[str | None] = mapped_column(String(100), nullable=True)
    rut: Mapped[str | None] = mapped_column(String(20), nullable=True)
    persona: Mapped[str | None] = mapped_column(String(10), nullable=True)
    razon_social: Mapped[str | None] = mapped_column(String(500), nullable=True)


class TextoSuprema(Base):
    """Popup "Texto Recurso" (`modalTextoSuprema`). `target_id` = atributo `target` del form
    de la fila (id que pide la solicitud)."""

    __tablename__ = "textos_suprema"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    causa_suprema_id: Mapped[uuid.UUID] = _causa_fk()
    orden: Mapped[int] = mapped_column(Integer, nullable=False)
    target_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    documento_id = mapped_column(UUID(as_uuid=True), ForeignKey("documentos_suprema.id"), nullable=True)
    color: Mapped[str | None] = mapped_column(String(32), nullable=True)
    fecha: Mapped[str | None] = mapped_column(String(60), nullable=True)
    referencia: Mapped[str | None] = mapped_column(String(300), nullable=True)
    reservado: Mapped[str | None] = mapped_column(String(10), nullable=True)
    doc_principal_icono: Mapped[str | None] = mapped_column(String(40), nullable=True)
    doc_principal_color: Mapped[str | None] = mapped_column(String(32), nullable=True)
    contenido_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (UniqueConstraint("causa_suprema_id", "orden", name="uq_textos_suprema_orden"),)


class TomoSuprema(Base):
    """Popup "Tomo" (`modalTomoSuprema`)."""

    __tablename__ = "tomos_suprema"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    causa_suprema_id: Mapped[uuid.UUID] = _causa_fk()
    orden: Mapped[int] = mapped_column(Integer, nullable=False)
    tomo: Mapped[str | None] = mapped_column(String(20), nullable=True)
    foja_inicio: Mapped[str | None] = mapped_column(String(20), nullable=True)
    foja_fin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    principal_icono: Mapped[str | None] = mapped_column(String(40), nullable=True)
    principal_color: Mapped[str | None] = mapped_column(String(32), nullable=True)

    __table_args__ = (UniqueConstraint("causa_suprema_id", "orden", name="uq_tomos_suprema_orden"),)


class DocumentoCausaSuprema(Base):
    """Popup "Documentos" (`modalDocumentosSuprema`): documentos del recurso."""

    __tablename__ = "documentos_causa_suprema"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    causa_suprema_id: Mapped[uuid.UUID] = _causa_fk()
    orden: Mapped[int] = mapped_column(Integer, nullable=False)
    target_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    documento_id = mapped_column(UUID(as_uuid=True), ForeignKey("documentos_suprema.id"), nullable=True)
    color: Mapped[str | None] = mapped_column(String(32), nullable=True)
    doc_fisico: Mapped[str | None] = mapped_column(String(100), nullable=True)
    tipo_documento: Mapped[str | None] = mapped_column(String(300), nullable=True)
    cantidad: Mapped[str | None] = mapped_column(String(20), nullable=True)
    observacion_documento: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    docto_fisico: Mapped[str | None] = mapped_column(String(100), nullable=True)
    contenido_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (UniqueConstraint("causa_suprema_id", "orden", name="uq_documentos_causa_suprema_orden"),)


class AgregadoSuprema(Base):
    """Pestana "Agregados" (Doc./Folio/Ano/Rit Causa/Tribunal/Materia/Caratulado): sin ejemplos
    con datos, se guardan crudas como JSON."""

    __tablename__ = "agregados_suprema"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    causa_suprema_id: Mapped[uuid.UUID] = _causa_fk()
    orden: Mapped[int] = mapped_column(Integer, nullable=False)
    datos = mapped_column(JSONB, nullable=False)

    __table_args__ = (UniqueConstraint("causa_suprema_id", "orden", name="uq_agregados_suprema_orden"),)
