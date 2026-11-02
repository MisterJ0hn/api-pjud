"""caratulado en causas_apelaciones (distingue recursos con el mismo corte/libro/rol/anio)

Revision ID: 124a24bcda89
Revises: 27b7d693ffed
Create Date: 2026-11-02 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "124a24bcda89"
down_revision: Union[str, None] = "27b7d693ffed"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "causas_apelaciones",
        sa.Column("caratulado", sa.String(length=500), server_default="", nullable=False),
    )
    op.drop_constraint("uq_causas_apelaciones_clave_natural", "causas_apelaciones", type_="unique")
    op.create_unique_constraint(
        "uq_causas_apelaciones_clave_natural",
        "causas_apelaciones",
        ["corte", "libro", "rol", "anio", "caratulado"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_causas_apelaciones_clave_natural", "causas_apelaciones", type_="unique")
    op.create_unique_constraint(
        "uq_causas_apelaciones_clave_natural", "causas_apelaciones", ["corte", "libro", "rol", "anio"]
    )
    op.drop_column("causas_apelaciones", "caratulado")
