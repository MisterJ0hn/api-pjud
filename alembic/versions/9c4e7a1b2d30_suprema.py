"""competencia corte suprema: tablas propias + sync_job.causa_suprema_id

Revision ID: 9c4e7a1b2d30
Revises: 124a24bcda89
Create Date: 2026-11-05 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "9c4e7a1b2d30"
down_revision: Union[str, None] = "124a24bcda89"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CK_UNA_CAUSA_ANTES = (
    "(CASE WHEN causa_id IS NOT NULL THEN 1 ELSE 0 END) "
    "+ (CASE WHEN causa_familia_id IS NOT NULL THEN 1 ELSE 0 END) "
    "+ (CASE WHEN causa_laboral_id IS NOT NULL THEN 1 ELSE 0 END) "
    "+ (CASE WHEN causa_cobranza_id IS NOT NULL THEN 1 ELSE 0 END) "
    "+ (CASE WHEN causa_penal_id IS NOT NULL THEN 1 ELSE 0 END) "
    "+ (CASE WHEN causa_apelaciones_id IS NOT NULL THEN 1 ELSE 0 END) = 1"
)
CK_UNA_CAUSA = CK_UNA_CAUSA_ANTES[: -len(" = 1")] + " + (CASE WHEN causa_suprema_id IS NOT NULL THEN 1 ELSE 0 END) = 1"

FK_CAUSA = "causas_suprema.id"


def _causa_col() -> sa.Column:
    return sa.Column("causa_suprema_id", sa.UUID(), nullable=False)


def _tabla_hija(nombre: str, *cols, uq: str | None = None) -> None:
    """Tabla con FK a la causa (ON DELETE CASCADE) e indice, mas `uq` sobre (causa, orden)."""
    constraints = [
        sa.ForeignKeyConstraint(["causa_suprema_id"], [FK_CAUSA], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    ]
    if uq:
        constraints.append(sa.UniqueConstraint("causa_suprema_id", "orden", name=uq))
    op.create_table(
        nombre, sa.Column("id", sa.Integer(), autoincrement=True, nullable=False), _causa_col(), *cols, *constraints
    )
    op.create_index(op.f(f"ix_{nombre}_causa_suprema_id"), nombre, ["causa_suprema_id"])


def upgrade() -> None:
    op.create_table(
        "causas_suprema",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("rol", sa.Integer(), nullable=False),
        sa.Column("anio", sa.Integer(), nullable=False),
        sa.Column("caratulado", sa.String(length=500), server_default="", nullable=False),
        sa.Column("libro_texto", sa.String(length=120), nullable=True),
        sa.Column("fecha", sa.String(length=20), nullable=True),
        sa.Column("estado_procesal", sa.String(length=200), nullable=True),
        sa.Column("ubicacion", sa.String(length=200), nullable=True),
        sa.Column("tipo", sa.String(length=300), nullable=True),
        sa.Column("movimiento_exp", sa.String(length=300), nullable=True),
        sa.Column("certificado_envio_color", sa.String(length=32), nullable=True),
        sa.Column("ebook_color", sa.String(length=32), nullable=True),
        sa.Column("observacion", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ap_corte", sa.String(length=120), nullable=True),
        sa.Column("ap_libro", sa.String(length=80), nullable=True),
        sa.Column("ap_rol_ingreso", sa.String(length=60), nullable=True),
        sa.Column("ap_recurso", sa.String(length=300), nullable=True),
        sa.Column("causa_apelaciones_id", sa.UUID(), nullable=True),
        sa.Column("origen_rol", sa.String(length=60), nullable=True),
        sa.Column("origen_ruc", sa.String(length=60), nullable=True),
        sa.Column("origen_fecha_ingreso", sa.String(length=20), nullable=True),
        sa.Column("origen_caratulado", sa.String(length=500), nullable=True),
        sa.Column("origen_materia", sa.String(length=300), nullable=True),
        sa.Column("origen_tribunal", sa.String(length=200), nullable=True),
        sa.Column("origen_pais", sa.String(length=100), nullable=True),
        sa.Column("causa_origen_competencia", sa.String(length=20), nullable=True),
        sa.Column("causa_origen_id", sa.UUID(), nullable=True),
        sa.Column("visibilidad", sa.String(length=10), nullable=True),
        sa.Column("estado_sync", sa.String(length=15), nullable=False),
        sa.Column("sync_detalle", sa.String(length=300), nullable=True),
        sa.Column("sync_iniciado_en", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fecha_ultima_sincronizacion", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ultimo_error", sa.String(length=2000), nullable=True),
        sa.Column("creado_en", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "estado_sync IN ('Pendiente', 'Sincronizando', 'Completo', 'Error')",
            name="ck_causas_suprema_estado_sync",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("rol", "anio", "caratulado", name="uq_causas_suprema_clave_natural"),
    )
    op.create_index(op.f("ix_causas_suprema_causa_apelaciones_id"), "causas_suprema", ["causa_apelaciones_id"])
    op.create_index(op.f("ix_causas_suprema_causa_origen_id"), "causas_suprema", ["causa_origen_id"])

    op.create_table(
        "documentos_suprema",
        sa.Column("id", sa.UUID(), nullable=False),
        _causa_col(),
        sa.Column("categoria", sa.String(length=40), nullable=False),
        sa.Column("clave_logica", sa.String(length=160), nullable=False),
        sa.Column("nombre_archivo", sa.String(length=160), nullable=False),
        sa.Column("ruta_archivo", sa.String(length=1000), nullable=False),
        sa.Column("hash_contenido_fila_padre", sa.String(length=64), nullable=True),
        sa.Column("referencia_origen", sa.String(length=300), nullable=True),
        sa.Column("actualizado_en", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["causa_suprema_id"], [FK_CAUSA], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("causa_suprema_id", "clave_logica", name="uq_documentos_suprema_causa_clave"),
    )
    op.create_index(op.f("ix_documentos_suprema_causa_suprema_id"), "documentos_suprema", ["causa_suprema_id"])

    op.create_table(
        "movimientos_suprema",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        _causa_col(),
        sa.Column("folio", sa.Integer(), nullable=False),
        sa.Column("ocurrencia", sa.Integer(), nullable=False),
        sa.Column("orden", sa.Integer(), nullable=False),
        sa.Column("anio", sa.Integer(), nullable=True),
        sa.Column("fecha_tramite", sa.String(length=60), nullable=True),
        sa.Column("tramite", sa.String(length=300), nullable=True),
        sa.Column("descripcion_tramite", sa.String(length=1000), nullable=True),
        sa.Column("correlativo", sa.String(length=60), nullable=True),
        sa.Column("salas", sa.String(length=200), nullable=True),
        sa.Column("estado", sa.String(length=100), nullable=True),
        sa.Column("hash_contenido", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["causa_suprema_id"], [FK_CAUSA], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_movimientos_suprema_causa_suprema_id"), "movimientos_suprema", ["causa_suprema_id"])
    op.create_index(
        "uq_movimientos_suprema_causa_folio",
        "movimientos_suprema",
        ["causa_suprema_id", "folio", "ocurrencia"],
        unique=True,
    )

    for tabla, extra, uq in (
        ("movimientos_suprema_docs", [], "uq_mov_suprema_doc_orden"),
        (
            "movimientos_suprema_anexos",
            [
                sa.Column("fecha", sa.String(length=60), nullable=True),
                sa.Column("referencia", sa.String(length=300), nullable=True),
            ],
            "uq_mov_suprema_anexo_orden",
        ),
    ):
        op.create_table(
            tabla,
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("movimiento_id", sa.Integer(), nullable=False),
            sa.Column("documento_id", sa.UUID(), nullable=True),
            sa.Column("orden", sa.Integer(), nullable=False),
            sa.Column("color", sa.String(length=32), nullable=True),
            *extra,
            sa.ForeignKeyConstraint(["movimiento_id"], ["movimientos_suprema.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["documento_id"], ["documentos_suprema.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("movimiento_id", "orden", name=uq),
        )
        op.create_index(op.f(f"ix_{tabla}_movimiento_id"), tabla, ["movimiento_id"])

    _tabla_hija(
        "litigantes_suprema",
        sa.Column("sujeto", sa.String(length=100), nullable=True),
        sa.Column("rut", sa.String(length=20), nullable=True),
        sa.Column("persona", sa.String(length=10), nullable=True),
        sa.Column("razon_social", sa.String(length=500), nullable=True),
    )
    _tabla_hija(
        "textos_suprema",
        sa.Column("orden", sa.Integer(), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=True),
        sa.Column("documento_id", sa.UUID(), nullable=True),
        sa.Column("color", sa.String(length=32), nullable=True),
        sa.Column("fecha", sa.String(length=60), nullable=True),
        sa.Column("referencia", sa.String(length=300), nullable=True),
        sa.Column("reservado", sa.String(length=10), nullable=True),
        sa.Column("doc_principal_icono", sa.String(length=40), nullable=True),
        sa.Column("doc_principal_color", sa.String(length=32), nullable=True),
        sa.Column("contenido_hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["documento_id"], ["documentos_suprema.id"]),
        uq="uq_textos_suprema_orden",
    )
    _tabla_hija(
        "tomos_suprema",
        sa.Column("orden", sa.Integer(), nullable=False),
        sa.Column("tomo", sa.String(length=20), nullable=True),
        sa.Column("foja_inicio", sa.String(length=20), nullable=True),
        sa.Column("foja_fin", sa.String(length=20), nullable=True),
        sa.Column("principal_icono", sa.String(length=40), nullable=True),
        sa.Column("principal_color", sa.String(length=32), nullable=True),
        uq="uq_tomos_suprema_orden",
    )
    _tabla_hija(
        "documentos_causa_suprema",
        sa.Column("orden", sa.Integer(), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=True),
        sa.Column("documento_id", sa.UUID(), nullable=True),
        sa.Column("color", sa.String(length=32), nullable=True),
        sa.Column("doc_fisico", sa.String(length=100), nullable=True),
        sa.Column("tipo_documento", sa.String(length=300), nullable=True),
        sa.Column("cantidad", sa.String(length=20), nullable=True),
        sa.Column("observacion_documento", sa.String(length=1000), nullable=True),
        sa.Column("docto_fisico", sa.String(length=100), nullable=True),
        sa.Column("contenido_hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["documento_id"], ["documentos_suprema.id"]),
        uq="uq_documentos_causa_suprema_orden",
    )
    _tabla_hija(
        "agregados_suprema",
        sa.Column("orden", sa.Integer(), nullable=False),
        sa.Column("datos", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        uq="uq_agregados_suprema_orden",
    )

    op.create_table(
        "usuario_suprema_permitido",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("causa_id", sa.UUID(), nullable=False),
        sa.Column("rut", sa.String(length=12), nullable=False),
        sa.Column("creado_en", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["causa_id"], [FK_CAUSA], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("causa_id", "rut", name="uq_usuario_suprema_permitido"),
    )
    op.create_index("ix_usuario_suprema_permitido_causa_id", "usuario_suprema_permitido", ["causa_id"])

    # sync_job: una columna mas en el XOR de causas.
    op.add_column("sync_job", sa.Column("causa_suprema_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_sync_job_causa_suprema_id", "sync_job", "causas_suprema", ["causa_suprema_id"], ["id"],
        ondelete="CASCADE",
    )
    op.create_index(op.f("ix_sync_job_causa_suprema_id"), "sync_job", ["causa_suprema_id"])
    op.drop_constraint("ck_sync_job_una_causa", "sync_job", type_="check")
    op.create_check_constraint("ck_sync_job_una_causa", "sync_job", CK_UNA_CAUSA)


def downgrade() -> None:
    op.execute("DELETE FROM sync_job WHERE causa_suprema_id IS NOT NULL")
    op.drop_constraint("ck_sync_job_una_causa", "sync_job", type_="check")
    op.create_check_constraint("ck_sync_job_una_causa", "sync_job", CK_UNA_CAUSA_ANTES)
    op.drop_index(op.f("ix_sync_job_causa_suprema_id"), table_name="sync_job")
    op.drop_constraint("fk_sync_job_causa_suprema_id", "sync_job", type_="foreignkey")
    op.drop_column("sync_job", "causa_suprema_id")

    op.drop_table("usuario_suprema_permitido")
    op.drop_table("agregados_suprema")
    op.drop_table("documentos_causa_suprema")
    op.drop_table("tomos_suprema")
    op.drop_table("textos_suprema")
    op.drop_table("litigantes_suprema")
    op.drop_table("movimientos_suprema_anexos")
    op.drop_table("movimientos_suprema_docs")
    op.drop_table("movimientos_suprema")
    op.drop_table("documentos_suprema")
    op.drop_table("causas_suprema")
