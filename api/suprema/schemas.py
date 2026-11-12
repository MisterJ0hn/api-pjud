from pydantic import BaseModel, Field

from api.common.callback import CallbackMixin


class CausaSupremaRequest(BaseModel):
    rol: int
    anio: int
    # Caratulado del recurso, tal como aparece en la columna "Caratulado" de la Consulta
    # Unificada / Mis Causas. Distingue recursos repetidos con el mismo rol/anio: la busqueda
    # en PJUD elige la fila con ese caratulado exacto (sin acentos/mayusculas/espacios extra).
    caratulado: str | None = Field(default=None, max_length=500)


class ConsultarSupremaRequest(CausaSupremaRequest):
    """`rut` opcional, igual que las demas competencias (causas privadas)."""

    rut: str | None = None


class SincronizarSupremaRequest(CallbackMixin, CausaSupremaRequest):
    """PUBLICA (sin credenciales) o PRIVADA con `rut` + `clave` + `metodo_login` (1 = Clave
    Poder Judicial, 2 = Clave Unica)."""

    rut: str | None = None
    clave: str | None = None
    metodo_login: int | None = None


class SincronizarResponse(BaseModel):
    exito: bool = True
    code: int = 200
    # Id de la sincronizacion: es el que llega en el callback_url (si se pidio).
    job_id: str | None = None


class DocColorItem(BaseModel):
    doc: str | None = None
    color: str | None = None


class IconoItem(BaseModel):
    """Icono FontAwesome (`fa fa-check-square-o fa-lg`) y su color (`#2AB343`)."""

    icono: str | None = None
    color: str | None = None


class TextoRecursoItem(BaseModel):
    id: int | None = None
    doc: DocColorItem | None = None
    fecha: str | None = None
    referencia: str | None = None
    reservado: str | None = None
    doc_principal: IconoItem | None = None


class TomoItem(BaseModel):
    tomo: str | None = None
    foja_inicio: str | None = None
    foja_fin: str | None = None
    principal: IconoItem | None = None


class DocumentoItem(BaseModel):
    id: int | None = None
    doc: DocColorItem | None = None
    doc_fisico: str | None = None
    tipo_documento: str | None = None
    cantidad: str | None = None
    observacion_documento: str | None = None
    docto_fisico: str | None = None


class ExpedienteApelacionesItem(BaseModel):
    corte: str | None = None
    libro: str | None = None
    rol_ingreso: str | None = None
    recurso: str | None = None
    # Causa de Apelaciones ya existente en nuestro sistema (None si no se ha sincronizado).
    causa_apelaciones_identificador: str | None = None


class ExpedientePrimeraItem(BaseModel):
    rol_rit: str | None = Field(default=None, serialization_alias="Rol-rit")
    ruc: str | None = None
    fecha_ingreso: str | None = None
    caratulado: str | None = None
    materia: str | None = None
    tribunal: str | None = None
    pais_origen: str | None = None
    # Causa origen ya existente en nuestro sistema (None si no se ha sincronizado).
    causa_origen_competencia: str | None = None
    causa_origen_identificador: str | None = None
    # True si PJUD informa "Expediente reservado" (sin login / sin acceso).
    reservado: bool = False

    model_config = {"populate_by_name": True}


class CausaSupremaDetalle(BaseModel):
    identificador: str
    # "Sincronizando" | "Completo" | "Error".
    estado: str
    detalle_estado: str | None = None
    ultimo_error: str | None = None
    fecha_ultima_sincronizacion: str | None = None
    libro: str | None = None
    fecha: str | None = None
    caratulado: str | None = None
    estado_procesal: str | None = None
    ubicacion: str | None = None
    tipo: str | None = None
    movimiento_exp: str | None = None
    corte: str | None = None
    texto_recurso: list[TextoRecursoItem] = Field(default_factory=list)
    tomo: list[TomoItem] = Field(default_factory=list)
    documentos: list[DocumentoItem] = Field(default_factory=list)
    certificado_envio: DocColorItem | None = None
    ebook: DocColorItem | None = None
    expediente_apelaciones: ExpedienteApelacionesItem | None = None
    expediente_primera: ExpedientePrimeraItem | None = None


class ConsultarSupremaResponse(BaseModel):
    exito: bool = True
    code: int = 200
    causa: CausaSupremaDetalle


class MovimientosRequest(BaseModel):
    identificador: str
    rut: str | None = None


class MovimientoAnexoItem(BaseModel):
    doc: str | None = None
    color: str | None = None
    fecha: str | None = None
    referencia: str | None = None


class MovimientoSupremaItem(BaseModel):
    folio: int | None = None
    doc: list[DocColorItem] = Field(default_factory=list)
    anexo: list[MovimientoAnexoItem] = Field(default_factory=list)
    anio: int | None = None
    fecha_tramite: str | None = None
    tramite: str | None = None
    descripcion_tramite: str | None = None
    correlativo: str | None = None
    salas: str | None = None
    estado: str | None = None


class LiquidanteItem(BaseModel):
    sujeto: str | None = None
    rut: str | None = None
    persona: str | None = None
    razon_social: str | None = None


class ObservacionItem(BaseModel):
    tomo_principal: str | None = None
    naturaleza_recurso: str | None = None
    tramites: int | None = None
    escritos: int | None = None
    abogado_suspendido: str | None = None
    tabla: str | None = None
    numero_oficio: str | None = None
    relator: str | None = None
    distribucion_materia: str | None = None


class MovimientosSupremaResponse(BaseModel):
    exito: bool = True
    code: int = 200
    movimientos: list[MovimientoSupremaItem] = Field(default_factory=list)
    liquidantes: list[LiquidanteItem] = Field(default_factory=list)
    # Sin ejemplos con datos: filas crudas {columna: texto}.
    agregados: list[dict] = Field(default_factory=list)
    observacion: ObservacionItem | None = None
