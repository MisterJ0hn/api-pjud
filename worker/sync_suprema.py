"""Sincronizacion incremental de un recurso de la Corte Suprema. Analoga a
`worker/sync_apelaciones.py` (sin cuadernos): el modal trae la cabecera (pestana Corte Suprema),
el Expediente de Corte de Apelaciones, el Expediente de Primera Instancia y las pestanas
Movimientos / Litigantes / Agregados / Observacion (ver el docstring de
`scraper.pjud_client_async._ExtraccionSuprema`, que detalla que esta CONFIRMADO en vivo y que no).

Politica de persistencia:
- Movimientos: clave natural (causa, folio, ocurrencia) + `hash_contenido`; una fila sin cambios
  no se reprocesa (solo se refrescan los colores de los iconos).
- Litigantes / Texto / Tomo / Documentos / Agregados: reemplazo completo por causa.
- Documentos: idempotentes por `clave_logica`; no se re-descargan si el archivo sigue en disco.
"""

import logging
import re

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from api.apelaciones.cortes import clave_texto, resolver_corte
from api.db.models.apelaciones import CausaApelaciones
from api.db.models.causas import Causa
from api.db.models.suprema import (
    AgregadoSuprema,
    CausaSuprema,
    DocumentoCausaSuprema,
    DocumentoSuprema,
    LitiganteSuprema,
    MovimientoSuprema,
    MovimientoSupremaAnexo,
    MovimientoSupremaDoc,
    TextoSuprema,
    TomoSuprema,
)
from scraper.pjud_client_async import CausaNoEncontrada
from worker.idempotencia import color_en, hash_fila
from worker.sync_apelaciones import (
    LibroAmbiguoError,
    _campo,
    _descargar_a_disco,
    _docs_fila,
    _hex,
    _icono_doc_principal,
    _id_target,
    _parsear_folio,
    _primer_enlace,
    _resolver_origen_civil,
    _tabla_submodal,
    _valor,
)
from worker.sync_civil import _archivo_en_disco

logger = logging.getLogger("pjud.worker.sync_suprema")


class CausaAmbiguaError(LibroAmbiguoError):
    """El rol/anio devuelve varias filas en PJUD y la solicitud no trae `caratulado`: error
    terminal, reintentar no cambia nada. Subclase de `LibroAmbiguoError` para que el worker la
    trate igual (error terminal, sin reintento)."""


# --- Descarga de documentos (idempotente por clave_logica) --------------------


async def _obtener_o_descargar_doc(
    session: AsyncSession,
    sesion_pjud,
    causa_id,
    categoria: str,
    clave_logica: str,
    url: str | None = None,
    referencia: str | None = None,
    hash_padre: str | None = None,
    post: dict | None = None,
) -> DocumentoSuprema | None:
    stmt = select(DocumentoSuprema).where(
        DocumentoSuprema.causa_suprema_id == causa_id, DocumentoSuprema.clave_logica == clave_logica
    )
    existente = (await session.execute(stmt)).scalar_one_or_none()
    if existente is not None:
        if _archivo_en_disco(existente.ruta_archivo):
            return existente
        logger.warning("Documento '%s' registrado sin archivo en disco; se re-descarga", clave_logica)
        ruta = await _descargar_a_disco(sesion_pjud, url, causa_id, clave_logica, post)
        if ruta is None:
            return existente
        existente.ruta_archivo = ruta
        await session.flush()
        return existente

    ruta = await _descargar_a_disco(sesion_pjud, url, causa_id, clave_logica, post)
    if ruta is None:
        return None

    documento = DocumentoSuprema(
        causa_suprema_id=causa_id,
        categoria=categoria,
        clave_logica=clave_logica,
        nombre_archivo=clave_logica,
        ruta_archivo=ruta,
        hash_contenido_fila_padre=hash_padre,
        referencia_origen=referencia,
    )
    session.add(documento)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        return (await session.execute(stmt)).scalar_one_or_none()
    return documento


# --- Cabecera: popups Texto Recurso / Tomo / Documentos ------------------------


def _icono_columna(fila: dict, prefijo: str) -> tuple[str | None, str | None]:
    """Clase FontAwesome (`fa-check-square-o`) y color de la columna cuyo encabezado empieza por
    `prefijo` (p. ej. "Principal" del popup Tomo)."""
    clases = fila.get("iconos_cls") or {}
    colores = fila.get("iconos_color") or {}
    for col, cls in clases.items():
        if clave_texto(col).startswith(prefijo):
            m = re.search(r"\bfa-(?!lg\b|fw\b|[2-5]x\b)[\w-]+", cls or "")
            return (m.group(0) if m else None), _hex(colores.get(col))
    return None, None


async def _reemplazar_textos(session: AsyncSession, sesion_pjud, causa: CausaSuprema, cabecera: dict) -> None:
    tabla = _tabla_submodal(cabecera, "texto")
    await session.execute(delete(TextoSuprema).where(TextoSuprema.causa_suprema_id == causa.id))
    for orden, fila in enumerate((tabla or {}).get("filas", []), start=1):
        v = fila.get("valores") or {}
        h = hash_fila(v)
        url, color = _primer_enlace(fila)
        target = _id_target(fila, orden)
        doc = None
        if url:
            doc = await _obtener_o_descargar_doc(
                session, sesion_pjud, causa.id, "texto", f"texto_{target}", url, referencia=_valor(v, "Referencia"),
                hash_padre=h,
            )
        icono, color_icono = _icono_doc_principal(fila)
        session.add(
            TextoSuprema(
                causa_suprema_id=causa.id,
                orden=orden,
                target_id=target,
                documento_id=doc.id if doc else None,
                color=color,
                fecha=_valor(v, "Fecha"),
                referencia=_valor(v, "Referencia"),
                reservado=_valor(v, "Reservado"),
                doc_principal_icono=icono,
                doc_principal_color=color_icono,
                contenido_hash=h,
            )
        )
    await session.commit()


async def _reemplazar_tomos(session: AsyncSession, causa: CausaSuprema, cabecera: dict) -> None:
    tabla = _tabla_submodal(cabecera, "tomo")
    await session.execute(delete(TomoSuprema).where(TomoSuprema.causa_suprema_id == causa.id))
    for orden, fila in enumerate((tabla or {}).get("filas", []), start=1):
        v = fila.get("valores") or {}
        icono, color = _icono_columna(fila, "principal")
        session.add(
            TomoSuprema(
                causa_suprema_id=causa.id,
                orden=orden,
                tomo=_valor(v, "Tomo"),
                foja_inicio=_valor(v, "Foja Inicio"),
                foja_fin=_valor(v, "Foja Fin"),
                principal_icono=icono,
                principal_color=color,
            )
        )
    await session.commit()


async def _reemplazar_documentos_causa(
    session: AsyncSession, sesion_pjud, causa: CausaSuprema, cabecera: dict
) -> None:
    tabla = _tabla_submodal(cabecera, "documento")
    await session.execute(delete(DocumentoCausaSuprema).where(DocumentoCausaSuprema.causa_suprema_id == causa.id))
    for orden, fila in enumerate((tabla or {}).get("filas", []), start=1):
        v = fila.get("valores") or {}
        h = hash_fila(v)
        url, color = _primer_enlace(fila)
        target = _id_target(fila, orden)
        doc = None
        if url:
            doc = await _obtener_o_descargar_doc(
                session, sesion_pjud, causa.id, "documento_causa", f"documento_{target}", url, hash_padre=h
            )
        session.add(
            DocumentoCausaSuprema(
                causa_suprema_id=causa.id,
                orden=orden,
                target_id=target,
                documento_id=doc.id if doc else None,
                color=color,
                doc_fisico=_valor(v, "Doc. Físico", "Doc Fisico"),
                tipo_documento=_valor(v, "Tipo Documento", "Tipo de Documento"),
                cantidad=_valor(v, "Cantidad"),
                observacion_documento=_valor(v, "Observación del Documento", "Observacion del Documento"),
                docto_fisico=_valor(v, "Docto. Físico", "Docto Fisico"),
                contenido_hash=h,
            )
        )
    await session.commit()


# --- Vinculos con causas ya existentes en nuestro sistema ------------------------


def _rol_ingreso(texto: str | None) -> tuple[int, int] | None:
    m = re.match(r"^\s*(\d+)\s*-\s*(\d{4})\s*$", texto or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


async def _vincular_apelaciones(session: AsyncSession, causa: CausaSuprema) -> CausaApelaciones | None:
    """Relaciona el recurso con la causa de Apelaciones si ya existe en nuestro sistema (misma
    corte + rol de ingreso + anio; con varias, se afina por libro y caratulado)."""
    causa.causa_apelaciones_id = None
    rol_anio = _rol_ingreso(causa.ap_rol_ingreso)
    corte = resolver_corte(causa.ap_corte)
    if rol_anio is None or corte is None:
        return None
    candidatas = list(
        (
            await session.execute(
                select(CausaApelaciones).where(
                    CausaApelaciones.corte == corte,
                    CausaApelaciones.rol == rol_anio[0],
                    CausaApelaciones.anio == rol_anio[1],
                )
            )
        ).scalars()
    )
    if causa.ap_libro and len(candidatas) > 1:
        candidatas = [c for c in candidatas if clave_texto(c.libro) == clave_texto(causa.ap_libro)] or candidatas
    if len(candidatas) > 1 and causa.caratulado:
        candidatas = [c for c in candidatas if clave_texto(c.caratulado) == clave_texto(causa.caratulado)] or candidatas
    if len(candidatas) != 1:
        return None
    causa.causa_apelaciones_id = candidatas[0].id
    logger.info("Recurso %s vinculado a la causa de Apelaciones %s", causa.rit, candidatas[0].id)
    return candidatas[0]


async def _vincular_causa_origen(session: AsyncSession, causa: CausaSuprema, apelaciones: CausaApelaciones | None) -> None:
    """Relaciona con la causa de primera instancia. Prefiere la que ya tiene resuelta la causa
    de Apelaciones vinculada; si no, solo Civil (rol formateado + tribunal)."""
    causa.causa_origen_competencia = None
    causa.causa_origen_id = None
    if apelaciones is not None and apelaciones.causa_origen_id is not None:
        causa.causa_origen_competencia = apelaciones.causa_origen_competencia
        causa.causa_origen_id = apelaciones.causa_origen_id
        return
    m = re.match(r"^\s*([A-Za-z])\s*-\s*(\d+)\s*-\s*(\d{4})\s*$", causa.origen_rol or "")
    es_civil = clave_texto(causa.ap_libro).startswith("civil") or clave_texto(causa.tipo).startswith("(civil)")
    if not m or not es_civil:
        return
    rol_fmt = f"{m.group(1).upper()}-{int(m.group(2))}-{m.group(3)}"
    candidatas = list((await session.execute(select(Causa).where(Causa.rol_formateado == rol_fmt))).scalars())
    origen = _resolver_origen_civil(candidatas, causa.origen_tribunal)
    if origen is not None:
        causa.causa_origen_competencia = "civil"
        causa.causa_origen_id = origen.id
        logger.info("Recurso %s vinculado a la causa civil %s (%s)", causa.rit, rol_fmt, origen.id)


# --- Movimientos ---------------------------------------------------------------


async def _persistir_detalle_movimiento(
    session: AsyncSession, sesion_pjud, causa: CausaSuprema, mov: MovimientoSuprema, fila: dict,
    clave_base: str, h: str,
) -> None:
    docs = _docs_fila(fila)
    await session.execute(delete(MovimientoSupremaDoc).where(MovimientoSupremaDoc.movimiento_id == mov.id))
    for i, d in enumerate(docs, start=1):
        clave = clave_base if i == 1 else f"{clave_base}_doc{i}"
        doc = await _obtener_o_descargar_doc(
            session, sesion_pjud, causa.id, "movimiento", clave, d["url"], post=d["post"], hash_padre=h
        )
        session.add(MovimientoSupremaDoc(movimiento_id=mov.id, documento_id=doc.id if doc else None, orden=i, color=d["color"]))

    anexos = fila.get("anexos_popup") or []
    await session.execute(delete(MovimientoSupremaAnexo).where(MovimientoSupremaAnexo.movimiento_id == mov.id))
    for i, a in enumerate(anexos, start=1):
        v = a.get("valores") or {}
        referencia = _valor(v, "Referencia")
        doc = None
        if a.get("doc") or a.get("doc_post"):
            doc = await _obtener_o_descargar_doc(
                session, sesion_pjud, causa.id, "movimiento_anexo", f"{clave_base}_anexo{i}",
                url=a.get("doc"), post=a.get("doc_post"), referencia=referencia, hash_padre=h,
            )
        session.add(
            MovimientoSupremaAnexo(
                movimiento_id=mov.id, documento_id=doc.id if doc else None, orden=i,
                color=_hex(a.get("color")), fecha=_valor(v, "Fecha"), referencia=referencia,
            )
        )


async def _refrescar_colores(session: AsyncSession, mov: MovimientoSuprema, fila: dict) -> None:
    colores = [d["color"] for d in _docs_fila(fila)]
    if colores:
        rows = (
            await session.execute(select(MovimientoSupremaDoc).where(MovimientoSupremaDoc.movimiento_id == mov.id))
        ).scalars().all()
        for r in rows:
            nuevo = color_en(colores, r.orden - 1)
            if r.color != nuevo:
                r.color = nuevo
    anexos = fila.get("anexos_popup") or []
    if anexos:
        rows = (
            await session.execute(select(MovimientoSupremaAnexo).where(MovimientoSupremaAnexo.movimiento_id == mov.id))
        ).scalars().all()
        for r in rows:
            nuevo = _hex(color_en([a.get("color") for a in anexos], r.orden - 1))
            if r.color != nuevo:
                r.color = nuevo


async def _sincronizar_movimientos(session: AsyncSession, sesion_pjud, causa: CausaSuprema, seccion: dict) -> bool:
    hubo_cambios = False
    ocurrencias: dict[int, int] = {}
    vistos: set[tuple[int, int]] = set()

    for idx, fila in enumerate(seccion.get("filas", []), start=1):
        valores = fila.get("valores") or {}
        folio = _parsear_folio(_valor(valores, "Folio"))
        if folio is None:
            logger.warning("Movimiento con folio inesperado %r; se omite", valores.get("Folio"))
            continue
        ocurrencias[folio] = ocurrencias.get(folio, 0) + 1
        ocurrencia = ocurrencias[folio]
        vistos.add((folio, ocurrencia))
        h = hash_fila(valores)
        clave_base = f"mov_f{folio}" + (f"_o{ocurrencia}" if ocurrencia > 1 else "")

        existente = (
            await session.execute(
                select(MovimientoSuprema).where(
                    MovimientoSuprema.causa_suprema_id == causa.id,
                    MovimientoSuprema.folio == folio,
                    MovimientoSuprema.ocurrencia == ocurrencia,
                )
            )
        ).scalar_one_or_none()

        faltan_docs = False
        if existente is not None and _docs_fila(fila):
            faltan_docs = (
                await session.execute(
                    select(MovimientoSupremaDoc.id)
                    .where(
                        MovimientoSupremaDoc.movimiento_id == existente.id,
                        MovimientoSupremaDoc.documento_id.is_not(None),
                    )
                    .limit(1)
                )
            ).first() is None
        if existente is not None and existente.hash_contenido == h and not faltan_docs:
            existente.orden = idx
            await _refrescar_colores(session, existente, fila)
            await session.commit()
            continue

        hubo_cambios = True
        if existente is None:
            existente = MovimientoSuprema(
                causa_suprema_id=causa.id, folio=folio, ocurrencia=ocurrencia, orden=idx, hash_contenido=h
            )
            session.add(existente)
            await session.flush()
        existente.orden = idx
        anio = _valor(valores, "Año", "Ano")
        existente.anio = int(anio) if anio and anio.isdigit() else None
        existente.fecha_tramite = _valor(valores, "Fecha Trámite", "Fecha Tramite")
        existente.tramite = _valor(valores, "Trámite", "Tramite")
        existente.descripcion_tramite = _valor(valores, "Des. Trámite", "Des Tramite", "Descripción Trámite")
        existente.correlativo = _valor(valores, "Correlativo")
        existente.salas = _valor(valores, "Salas", "Sala")
        existente.estado = _valor(valores, "Estado")
        existente.hash_contenido = h
        await session.flush()
        await _persistir_detalle_movimiento(session, sesion_pjud, causa, existente, fila, clave_base, h)
        await session.commit()

    # Movimientos que PJUD ya no muestra.
    guardados = (
        await session.execute(select(MovimientoSuprema).where(MovimientoSuprema.causa_suprema_id == causa.id))
    ).scalars().all()
    for m in guardados:
        if (m.folio, m.ocurrencia) not in vistos:
            await session.delete(m)
            hubo_cambios = True
    await session.commit()
    return hubo_cambios


async def _reemplazar_litigantes(session: AsyncSession, causa: CausaSuprema, seccion: dict) -> None:
    await session.execute(delete(LitiganteSuprema).where(LitiganteSuprema.causa_suprema_id == causa.id))
    vistos: set[str] = set()
    for fila in seccion.get("filas", []):
        v = fila.get("valores") or {}
        h = hash_fila(v)
        if h in vistos or not any(v.values()):
            continue
        vistos.add(h)
        session.add(
            LitiganteSuprema(
                causa_suprema_id=causa.id,
                sujeto=_valor(v, "Sujeto"),
                rut=_valor(v, "Rut"),
                persona=_valor(v, "Persona"),
                razon_social=_valor(v, "Nombre o Razón Social", "Nombre o Razon Social", "Razón Social", "Nombre"),
            )
        )
    await session.commit()


async def _reemplazar_agregados(session: AsyncSession, causa: CausaSuprema, seccion: dict) -> None:
    await session.execute(delete(AgregadoSuprema).where(AgregadoSuprema.causa_suprema_id == causa.id))
    orden = 0
    for fila in seccion.get("filas", []):
        datos = {k: v for k, v in (fila.get("valores") or {}).items() if v}
        if not datos:
            continue
        orden += 1
        session.add(AgregadoSuprema(causa_suprema_id=causa.id, orden=orden, datos=datos))
    await session.commit()


# --- Orquestacion ----------------------------------------------------------------


async def sincronizar_causa_suprema(
    session: AsyncSession,
    sesion_pjud,
    causa: CausaSuprema,
    *,
    privada: bool = False,
    progreso=None,
) -> None:
    async def _rep(texto: str) -> None:
        if progreso is not None:
            await progreso(texto)

    if privada:
        sesion_pjud.caratulado = causa.caratulado or None
        resultado = await sesion_pjud.buscar_y_extraer_privada("", causa.rol, causa.anio, progreso=progreso)
    else:
        resultado = await sesion_pjud.buscar_y_extraer_suprema(
            causa.rol, causa.anio, progreso=progreso, caratulado=causa.caratulado or None
        )

    if resultado.get("ambiguas") or resultado.get("libros"):
        opciones = resultado.get("ambiguas") or resultado.get("libros")
        raise CausaAmbiguaError(
            f"El recurso {causa.rol}-{causa.anio} tiene varias causas en la Corte Suprema "
            f"({'; '.join(opciones)}); indique `caratulado` en la solicitud."
        )
    if not resultado.get("encontrada"):
        raise CausaNoEncontrada(
            f"Recurso Suprema {causa.rol}-{causa.anio}"
            + (f" con caratulado '{causa.caratulado}'" if causa.caratulado else "")
            + " no encontrado en PJUD"
        )
    if resultado.get("error"):
        raise RuntimeError(resultado["error"])

    await _rep("Guardando cabecera")
    cabecera = resultado["cabecera"]
    sup = (cabecera.get("suprema") or {}).get("campos", {})
    ap = (cabecera.get("apelaciones") or {}).get("campos", {})
    primera = cabecera.get("primera") or {}
    pri = primera.get("campos", {})
    logger.info("Cabecera Suprema (campos crudos): %r | apelaciones: %r | primera: %r", sup, ap, pri)

    causa.libro_texto = _campo(sup, "Libro") or causa.libro_texto
    causa.fecha = _campo(sup, "Fecha") or causa.fecha
    causa.estado_procesal = _campo(sup, "Estado Procesal") or causa.estado_procesal
    causa.ubicacion = _campo(sup, "Ubicación", "Ubicacion") or causa.ubicacion
    causa.tipo = _campo(sup, "Tipo") or resultado.get("tipo_fila") or causa.tipo
    causa.movimiento_exp = _campo(sup, "Movimiento Exp") or causa.movimiento_exp
    # En la cabecera, el caratulado lo informa el cliente: si no lo trajo, se completa recien
    # cuando no hay otra causa con el mismo rol/anio (la clave natural lo incluye).
    caratulado_pjud = _campo(sup, "Caratulado")
    if caratulado_pjud and not causa.caratulado:
        ya = (
            await session.execute(
                select(CausaSuprema.id).where(
                    CausaSuprema.rol == causa.rol,
                    CausaSuprema.anio == causa.anio,
                    CausaSuprema.caratulado == caratulado_pjud,
                    CausaSuprema.id != causa.id,
                )
            )
        ).first()
        if ya is None:
            causa.caratulado = caratulado_pjud
    causa.observacion = resultado.get("observacion") or causa.observacion

    causa.ap_corte = _campo(ap, "Corte") or causa.ap_corte
    causa.ap_libro = _campo(ap, "Libro") or causa.ap_libro
    causa.ap_rol_ingreso = _campo(ap, "Rol Ing", "Rol Ingreso") or causa.ap_rol_ingreso
    causa.ap_recurso = _campo(ap, "Recurso") or causa.ap_recurso

    # Expediente de primera instancia: con el recurso "reservado" no hay datos (se conservan los
    # ya guardados). Las etiquetas no estan confirmadas en vivo (solo se vio "reservado"), asi
    # que se aceptan varios alias.
    if not primera.get("reservado"):
        causa.origen_rol = _campo(pri, "Rol-rit", "Rol - Rit", "Rol/Rit", "Rit", "Rol", "Causa Origen") or causa.origen_rol
        causa.origen_ruc = _campo(pri, "RUC", "Ruc") or causa.origen_ruc
        causa.origen_fecha_ingreso = _campo(pri, "Fecha Ingreso", "Fecha de Ingreso") or causa.origen_fecha_ingreso
        causa.origen_caratulado = _campo(pri, "Caratulado", "Carátula") or causa.origen_caratulado
        causa.origen_materia = _campo(pri, "Materia") or causa.origen_materia
        causa.origen_tribunal = _campo(pri, "Tribunal") or causa.origen_tribunal
        causa.origen_pais = _campo(pri, "País Origen", "Pais Origen", "País de Origen") or causa.origen_pais
    elif not any((pri, causa.origen_rol)):
        logger.info("Expediente de primera instancia reservado para %s", causa.rit)

    apelaciones = await _vincular_apelaciones(session, causa)
    await _vincular_causa_origen(session, causa, apelaciones)
    await session.commit()

    for d in (cabecera.get("suprema") or {}).get("descargas", []):
        n = clave_texto(d["label"])
        if n.startswith("certificado"):
            categoria = "certificado_envio"
            causa.certificado_envio_color = _hex(d.get("color"))
        elif n.startswith("ebook"):
            categoria = "ebook"
            causa.ebook_color = _hex(d.get("color"))
        else:
            logger.info("Descarga de cabecera no mapeada, se ignora: %r", d["label"])
            continue
        await _rep("Descargando documentos de la causa")
        await _obtener_o_descargar_doc(session, sesion_pjud, causa.id, categoria, categoria, d["url"])
        await session.commit()

    await _rep("Guardando documentos del recurso")
    await _reemplazar_textos(session, sesion_pjud, causa, cabecera)
    await _reemplazar_tomos(session, causa, cabecera)
    await _reemplazar_documentos_causa(session, sesion_pjud, causa, cabecera)

    await _rep("Guardando movimientos")
    hubo_cambios = await _sincronizar_movimientos(session, sesion_pjud, causa, resultado.get("movimientos") or {})
    await _rep("Guardando litigantes")
    await _reemplazar_litigantes(session, causa, resultado.get("litigantes") or {})
    await _reemplazar_agregados(session, causa, resultado.get("agregados") or {})

    logger.info("Sincronizacion de %s completada (hubo_cambios=%s)", causa.rit, hubo_cambios)
