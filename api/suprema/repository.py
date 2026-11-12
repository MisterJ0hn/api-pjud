import os
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from api.apelaciones.cortes import clave_texto
from api.common.callback import marcar_completo_omitido
from api.db.models.suprema import (
    AgregadoSuprema,
    CausaSuprema,
    DocumentoCausaSuprema,
    DocumentoSuprema,
    LitiganteSuprema,
    MovimientoSuprema,
    TextoSuprema,
    TomoSuprema,
)
from api.db.models.sync_job import SyncJob
from api.errors.exceptions import CampoInvalidoError
from api.suprema.schemas import (
    CausaSupremaDetalle,
    DocColorItem,
    DocumentoItem,
    ExpedienteApelacionesItem,
    ExpedientePrimeraItem,
    IconoItem,
    LiquidanteItem,
    MovimientoAnexoItem,
    MovimientoSupremaItem,
    MovimientosSupremaResponse,
    ObservacionItem,
    TextoRecursoItem,
    TomoItem,
)
from api.suprema.urls import url_publica_documento_suprema

CAMPO_ESTADO_SINCRONIZANDO = "Sincronizando"
CAMPO_ESTADO_COMPLETO = "Completo"
CAMPO_ESTADO_ERROR = "Error"


async def _filas_por_rol(session: AsyncSession, rol: int, anio: int) -> list[CausaSuprema]:
    return list(
        (
            await session.execute(select(CausaSuprema).where(CausaSuprema.rol == rol, CausaSuprema.anio == anio))
        ).scalars()
    )


def _elegir(filas: list[CausaSuprema], caratulado: str | None = None) -> CausaSuprema | None:
    """Con `caratulado`: la fila con ese caratulado (sin acentos/mayusculas/espacios extra).
    Sin `caratulado`: la unica fila que exista; si hay varias es ambiguo ->
    `CampoInvalidoError('caratulado')`."""
    if caratulado and caratulado.strip():
        k = clave_texto(caratulado)
        return next((f for f in filas if clave_texto(f.caratulado) == k), None)
    if len(filas) > 1:
        raise CampoInvalidoError("caratulado")
    return filas[0] if filas else None


async def buscar_causa(session: AsyncSession, rol: int, anio: int, caratulado: str | None = None) -> CausaSuprema | None:
    return _elegir(await _filas_por_rol(session, rol, anio), caratulado)


async def obtener_o_crear_causa(
    session: AsyncSession, rol: int, anio: int, caratulado: str | None = None
) -> CausaSuprema:
    existente = _elegir(await _filas_por_rol(session, rol, anio), caratulado)
    if existente is not None:
        return existente

    causa = CausaSuprema(rol=rol, anio=anio, caratulado=(caratulado or "").strip(), estado_sync="Pendiente")
    session.add(causa)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        return _elegir(await _filas_por_rol(session, rol, anio), caratulado)  # type: ignore[return-value]
    await session.refresh(causa)
    return causa


async def intentar_lock_sincronizacion(session: AsyncSession, causa_id, timeout_minutes: int) -> bool:
    """CAS atomico identico al de las demas competencias."""
    ahora = datetime.now(timezone.utc)
    umbral = ahora - timedelta(minutes=timeout_minutes)
    stmt = (
        update(CausaSuprema)
        .where(
            CausaSuprema.id == causa_id,
            or_(CausaSuprema.estado_sync != CAMPO_ESTADO_SINCRONIZANDO, CausaSuprema.sync_iniciado_en < umbral),
        )
        .values(estado_sync=CAMPO_ESTADO_SINCRONIZANDO, sync_iniciado_en=ahora)
        .returning(CausaSuprema.id)
    )
    fila = (await session.execute(stmt)).first()
    await session.commit()
    return fila is not None


async def encolar_sync_job(
    session: AsyncSession,
    causa_suprema_id,
    *,
    rut_cifrado: str | None = None,
    clave_cifrada: str | None = None,
    metodo_login: int | None = None,
    callback_url: str | None = None,
    omitida: bool = False,
) -> int:
    """Encola el job y devuelve su id. `omitida=True` es la sincronizacion que no hace falta
    (causa al dia): el job nace terminado y solo sirve para entregar el callback."""
    job = SyncJob(
        causa_suprema_id=causa_suprema_id,
        estado="pendiente",
        rut_cifrado=rut_cifrado,
        clave_cifrada=clave_cifrada,
        metodo_login=metodo_login,
        callback_url=callback_url,
    )
    if omitida:
        marcar_completo_omitido(job)
    session.add(job)
    await session.commit()
    job_id = job.id
    await session.execute(text("NOTIFY sync_jobs"))
    await session.commit()
    return job_id


def _url_doc(doc: DocumentoSuprema | None, causa_id) -> str | None:
    if doc is None:
        return None
    _, ext = os.path.splitext(doc.ruta_archivo)
    return url_publica_documento_suprema(causa_id, doc.nombre_archivo, ext or ".pdf")


def _icono(icono: str | None, color: str | None) -> IconoItem | None:
    return IconoItem(icono=icono, color=color) if icono or color else None


async def _docs_de_causa(session: AsyncSession, causa: CausaSuprema) -> dict:
    return {
        d.id: d
        for d in (
            await session.execute(select(DocumentoSuprema).where(DocumentoSuprema.causa_suprema_id == causa.id))
        ).scalars()
    }


async def construir_causa_detalle(session: AsyncSession, causa: CausaSuprema) -> CausaSupremaDetalle:
    docs = await _docs_de_causa(session, causa)
    por_categoria: dict[str, DocumentoSuprema] = {}
    for d in docs.values():
        por_categoria.setdefault(d.categoria, d)

    def doc_color(doc_id, color) -> DocColorItem | None:
        url = _url_doc(docs.get(doc_id), causa.id)
        return DocColorItem(doc=url, color=color) if url else None

    async def listar(modelo):
        return (
            await session.execute(
                select(modelo).where(modelo.causa_suprema_id == causa.id).order_by(modelo.orden)
            )
        ).scalars().all()

    textos = await listar(TextoSuprema)
    tomos = await listar(TomoSuprema)
    documentos = await listar(DocumentoCausaSuprema)

    if causa.estado_sync in (CAMPO_ESTADO_COMPLETO, CAMPO_ESTADO_ERROR):
        estado = causa.estado_sync
    else:
        estado = CAMPO_ESTADO_SINCRONIZANDO

    cert = por_categoria.get("certificado_envio")
    ebook = por_categoria.get("ebook")
    tiene_ap = any((causa.ap_corte, causa.ap_libro, causa.ap_rol_ingreso, causa.ap_recurso))
    tiene_origen = any(
        (causa.origen_rol, causa.origen_caratulado, causa.origen_materia, causa.origen_tribunal, causa.origen_ruc)
    )
    return CausaSupremaDetalle(
        identificador=str(causa.id),
        estado=estado,
        detalle_estado=causa.sync_detalle if estado == CAMPO_ESTADO_SINCRONIZANDO else None,
        ultimo_error=causa.ultimo_error if estado == CAMPO_ESTADO_ERROR else None,
        fecha_ultima_sincronizacion=(
            causa.fecha_ultima_sincronizacion.date().isoformat() if causa.fecha_ultima_sincronizacion else None
        ),
        libro=causa.libro_texto,
        fecha=causa.fecha,
        caratulado=causa.caratulado or None,
        estado_procesal=causa.estado_procesal,
        ubicacion=causa.ubicacion,
        tipo=causa.tipo,
        movimiento_exp=causa.movimiento_exp,
        corte=causa.ap_corte,
        texto_recurso=[
            TextoRecursoItem(
                id=t.target_id,
                doc=doc_color(t.documento_id, t.color),
                fecha=t.fecha,
                referencia=t.referencia,
                reservado=t.reservado,
                doc_principal=_icono(t.doc_principal_icono, t.doc_principal_color),
            )
            for t in textos
        ],
        tomo=[
            TomoItem(
                tomo=t.tomo,
                foja_inicio=t.foja_inicio,
                foja_fin=t.foja_fin,
                principal=_icono(t.principal_icono, t.principal_color),
            )
            for t in tomos
        ],
        documentos=[
            DocumentoItem(
                id=d.target_id,
                doc=doc_color(d.documento_id, d.color),
                doc_fisico=d.doc_fisico,
                tipo_documento=d.tipo_documento,
                cantidad=d.cantidad,
                observacion_documento=d.observacion_documento,
                docto_fisico=d.docto_fisico,
            )
            for d in documentos
        ],
        certificado_envio=doc_color(cert.id, causa.certificado_envio_color) if cert else None,
        ebook=doc_color(ebook.id, causa.ebook_color) if ebook else None,
        expediente_apelaciones=(
            ExpedienteApelacionesItem(
                corte=causa.ap_corte,
                libro=causa.ap_libro,
                rol_ingreso=causa.ap_rol_ingreso,
                recurso=causa.ap_recurso,
                causa_apelaciones_identificador=str(causa.causa_apelaciones_id) if causa.causa_apelaciones_id else None,
            )
            if tiene_ap
            else None
        ),
        expediente_primera=(
            ExpedientePrimeraItem(
                rol_rit=causa.origen_rol,
                ruc=causa.origen_ruc,
                fecha_ingreso=causa.origen_fecha_ingreso,
                caratulado=causa.origen_caratulado,
                materia=causa.origen_materia,
                tribunal=causa.origen_tribunal,
                pais_origen=causa.origen_pais,
                causa_origen_competencia=causa.causa_origen_competencia,
                causa_origen_identificador=str(causa.causa_origen_id) if causa.causa_origen_id else None,
            )
            if tiene_origen
            else None
        ),
    )


def _observacion_item(obs: dict | None) -> ObservacionItem | None:
    if not obs:
        return None

    def valor(*nombres: str) -> str | None:
        objetivo = {clave_texto(n).rstrip(": ") for n in nombres}
        for k, v in obs.items():
            if v and clave_texto(k).rstrip(": ") in objetivo:
                return str(v).strip() or None
        return None

    def entero(*nombres: str) -> int | None:
        m = re.search(r"\d+", valor(*nombres) or "")
        return int(m.group(0)) if m else None

    return ObservacionItem(
        tomo_principal=valor("Tomo Principal"),
        naturaleza_recurso=valor("Naturaleza del Recurso"),
        tramites=entero("Trámites", "Tramites"),
        escritos=entero("Escritos"),
        abogado_suspendido=valor("Abogado Suspendido"),
        tabla=valor("Tabla"),
        numero_oficio=valor("Número de Oficio", "Numero de Oficio"),
        relator=valor("Relator"),
        distribucion_materia=valor(
            "Distribución según Materia", "Distribucion segun Materia", "Distribución Materia",
            "Distribucion Materia", "Distribución de Materia",
        ),
    )


async def construir_movimientos(session: AsyncSession, causa: CausaSuprema) -> MovimientosSupremaResponse:
    docs_por_id = await _docs_de_causa(session, causa)

    def doc_url(documento_id) -> str | None:
        return _url_doc(docs_por_id.get(documento_id), causa.id)

    movs = (
        await session.execute(
            select(MovimientoSuprema)
            .where(MovimientoSuprema.causa_suprema_id == causa.id)
            .options(selectinload(MovimientoSuprema.docs), selectinload(MovimientoSuprema.anexos))
            .order_by(MovimientoSuprema.orden, MovimientoSuprema.id)
        )
    ).scalars().all()
    items = [
        MovimientoSupremaItem(
            folio=m.folio,
            doc=[DocColorItem(doc=doc_url(d.documento_id), color=d.color) for d in m.docs],
            anexo=[
                MovimientoAnexoItem(doc=doc_url(a.documento_id), color=a.color, fecha=a.fecha, referencia=a.referencia)
                for a in m.anexos
            ],
            anio=m.anio,
            fecha_tramite=m.fecha_tramite,
            tramite=m.tramite,
            descripcion_tramite=m.descripcion_tramite,
            correlativo=m.correlativo,
            salas=m.salas,
            estado=m.estado,
        )
        for m in movs
    ]

    litigantes = (
        await session.execute(
            select(LitiganteSuprema).where(LitiganteSuprema.causa_suprema_id == causa.id).order_by(LitiganteSuprema.id)
        )
    ).scalars().all()
    agregados = (
        await session.execute(
            select(AgregadoSuprema).where(AgregadoSuprema.causa_suprema_id == causa.id).order_by(AgregadoSuprema.orden)
        )
    ).scalars().all()

    return MovimientosSupremaResponse(
        movimientos=items,
        liquidantes=[
            LiquidanteItem(sujeto=l.sujeto, rut=l.rut, persona=l.persona, razon_social=l.razon_social)
            for l in litigantes
        ],
        agregados=[a.datos for a in agregados],
        observacion=_observacion_item(causa.observacion),
    )
