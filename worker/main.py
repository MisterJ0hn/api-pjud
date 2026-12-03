"""Proceso worker standalone: unico dueno de la sesion Playwright (una causa a la vez,
nunca en paralelo -- ver plan de diseno). Escucha `sync_job` en Postgres por polling
(mas simple y suficientemente rapido para el volumen esperado; LISTEN/NOTIFY nativo de
Postgres es un near-term follow-up si hiciera falta bajar la latencia de recogida).

Uso: python -m worker.main
"""

import asyncio
import functools
import os
import random
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from api.civil.cripto import descifrar
from api.common.acceso import (
    VISIBILIDAD_PRIVADA,
    VISIBILIDAD_PUBLICA,
    permitir_usuario,
    revocar_usuario,
)
from api.config import settings
from api.db.models.apelaciones import CausaApelaciones
from api.db.models.causas import Causa
from api.db.models.cobranza import CausaCobranza
from api.db.models.familia import CausaFamilia
from api.db.models.laboral import CausaLaboral
from api.db.models.penal import CausaPenal
from api.db.models.suprema import CausaSuprema
from api.db.models.sync_job import SyncJob
from api.db.session_async import AsyncSessionLocal
from api.logging_config import configurar_logger
from scraper.pjud_client_async import (
    CausaNoEncontrada,
    LoginPrivadoError,
    PjudSessionApelacionesAsync,
    PjudSessionApelacionesPrivada,
    PjudSessionAsync,
    PjudSessionCobranzaAsync,
    PjudSessionCobranzaPrivada,
    PjudSessionFamiliaPrivada,
    PjudSessionLaboralAsync,
    PjudSessionLaboralPrivada,
    PjudSessionPenalAsync,
    PjudSessionPenalPrivada,
    PjudSessionPrivada,
    PjudSessionSupremaAsync,
    PjudSessionSupremaPrivada,
)
from worker.callback import preparar_callback, run_callbacks
from worker.sync_apelaciones import LibroAmbiguoError, sincronizar_causa_apelaciones
from worker.sync_civil import sincronizar_causa
from worker.sync_cobranza import sincronizar_causa_cobranza
from worker.sync_familia import sincronizar_causa_familia
from worker.sync_laboral import sincronizar_causa_laboral
from worker.sync_penal import sincronizar_causa_penal
from worker.sync_suprema import sincronizar_causa_suprema

logger = configurar_logger("pjud.worker", "worker.log")

POLL_INTERVAL_S = 5
PACING_ENTRE_JOBS_S = 7
MAX_INTENTOS = 2
# Tiempo maximo de un job. Sin esto, un job colgado (navegador congelado, popup que no
# cierra, sitio que no responde) bloqueaba TODA la cola hasta reiniciar el worker. Debe ser
# menor que `sync_lock_timeout_minutes` (15) para cerrarse antes de que expire el lock.
JOB_TIMEOUT_S = 12 * 60
CIERRE_SESION_TIMEOUT_S = 30
# Enfriamiento tras no poder abrir la Consulta Unificada (p. ej. el WAF de PJUD rechaza la
# IP): el worker deja de tomar jobs y NO vuelve a tocar el sitio hasta que pase. Crece al
# doble con cada fallo seguido (5 min, 10, 20, 30 tope) y se reinicia al lograr abrirla.
ENFRIAMIENTO_INICIAL_S = 5 * 60
ENFRIAMIENTO_MAX_S = 30 * 60
# Interruptor de pausa sin reiniciar el worker: si existe este archivo (en el volumen de
# logs, visible desde `docker compose exec worker`), no se toma ningun job ni se abre el
# navegador. `touch /data/logs/pausa` pausa; `rm /data/logs/pausa` reanuda.
ARCHIVO_PAUSA = "pausa"

# `mensaje_error` del callback cuando falla el login en PJUD / cuando es cualquier otra falla.
MENSAJE_ERROR_LOGIN = "Fallo al ingresar con clave de usuario a pjud"
MENSAJE_ERROR_GENERICO = "Fallo la sincronizacion"

# "civil" | "familia" | "laboral" | "cobranza" -- que causa apunta el job (ver
# `SyncJob`, XOR de las 4 columnas causa_id/causa_familia_id/causa_laboral_id/
# causa_cobranza_id).
COMPETENCIA_MODELO = {
    "civil": Causa,
    "familia": CausaFamilia,
    "laboral": CausaLaboral,
    "cobranza": CausaCobranza,
    "penal": CausaPenal,
    "apelaciones": CausaApelaciones,
    "suprema": CausaSuprema,
}


def _competencia_job(job: SyncJob) -> str:
    if job.causa_familia_id is not None:
        return "familia"
    if job.causa_laboral_id is not None:
        return "laboral"
    if job.causa_cobranza_id is not None:
        return "cobranza"
    if job.causa_penal_id is not None:
        return "penal"
    if job.causa_apelaciones_id is not None:
        return "apelaciones"
    if job.causa_suprema_id is not None:
        return "suprema"
    return "civil"


def _causa_id_job(job: SyncJob, competencia: str):
    if competencia == "familia":
        return job.causa_familia_id
    if competencia == "laboral":
        return job.causa_laboral_id
    if competencia == "cobranza":
        return job.causa_cobranza_id
    if competencia == "penal":
        return job.causa_penal_id
    if competencia == "apelaciones":
        return job.causa_apelaciones_id
    if competencia == "suprema":
        return job.causa_suprema_id
    return job.causa_id


async def _reportar_progreso(causa_id, competencia: str, texto: str) -> None:
    """Escribe el paso actual de la sincronizacion en `<causas>.sync_detalle`, en una
    sesion corta e independiente de la transaccion del job (solo toca esa columna).
    Se expone en `consultar_civil` / `consultar_familia` / `consultar_laboral` como
    `detalle_estado`."""
    modelo = COMPETENCIA_MODELO[competencia]
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(update(modelo).where(modelo.id == causa_id).values(sync_detalle=texto))
            await session.commit()
    except Exception:
        logger.exception("No se pudo registrar el progreso '%s'", texto)


async def _barrer_jobs_huerfanos() -> None:
    """Al arrancar, libera jobs que quedaron 'en_progreso' porque el worker murio a
    medio proceso -- sin esto, la causa quedaria bloqueada (409 permanente) hasta que
    expirara sola el lock por tiempo."""
    async with AsyncSessionLocal() as session:
        umbral = datetime.now(timezone.utc) - timedelta(minutes=settings.sync_lock_timeout_minutes)
        huerfanos = (
            await session.execute(select(SyncJob).where(SyncJob.estado == "en_progreso", SyncJob.iniciado_en < umbral))
        ).scalars().all()
        for job in huerfanos:
            job.estado = "error"
            job.error_mensaje = "Job huerfano: worker reiniciado a medio proceso"
            job.finalizado_en = datetime.now(timezone.utc)
            _limpiar_credenciales(job)
            preparar_callback(job, MENSAJE_ERROR_GENERICO)
            competencia = _competencia_job(job)
            causa = await session.get(COMPETENCIA_MODELO[competencia], _causa_id_job(job, competencia))
            if causa is not None and causa.estado_sync == "Sincronizando":
                causa.estado_sync = "Error"
                causa.sync_detalle = None
        await session.commit()
        if huerfanos:
            logger.warning("Liberados %d jobs huerfanos", len(huerfanos))


async def _tomar_siguiente_job() -> int | None:
    async with AsyncSessionLocal() as session:
        job = (
            await session.execute(
                select(SyncJob)
                .where(SyncJob.estado == "pendiente")
                .order_by(SyncJob.encolado_en)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if job is None:
            return None
        job.estado = "en_progreso"
        job.iniciado_en = datetime.now(timezone.utc)
        job.intentos += 1
        await session.commit()
        return job.id


def _limpiar_credenciales(job: SyncJob) -> None:
    """Borra las credenciales de PJUD de la fila apenas el job llega a un estado terminal.
    En el camino de reintento (job vuelve a 'pendiente') se conservan."""
    job.rut_cifrado = None
    job.clave_cifrada = None
    job.metodo_login = None


# Por competencia: sesion publica (Consulta Unificada), sesion privada (Mis Causas) y
# funcion de sincronizacion. `None` en la publica de civil = se reusa la sesion compartida
# y de larga duracion de `run()`; las demas abren su propia sesion por job porque sus ids
# de popup son atributos de clase (no se puede reusar `sesion_pjud` sin cambiarle la clase).
SESIONES_PUBLICAS = {
    "civil": None,
    "laboral": PjudSessionLaboralAsync,
    "cobranza": PjudSessionCobranzaAsync,
    "penal": PjudSessionPenalAsync,
    "apelaciones": PjudSessionApelacionesAsync,
    "suprema": PjudSessionSupremaAsync,
}
SESIONES_PRIVADAS = {
    "civil": PjudSessionPrivada,
    "familia": PjudSessionFamiliaPrivada,
    "laboral": PjudSessionLaboralPrivada,
    "cobranza": PjudSessionCobranzaPrivada,
    "penal": PjudSessionPenalPrivada,
    "apelaciones": PjudSessionApelacionesPrivada,
    "suprema": PjudSessionSupremaPrivada,
}
SINCRONIZADORES = {
    "civil": sincronizar_causa,
    "laboral": sincronizar_causa_laboral,
    "cobranza": sincronizar_causa_cobranza,
    "penal": sincronizar_causa_penal,
    "apelaciones": sincronizar_causa_apelaciones,
    "suprema": sincronizar_causa_suprema,
}


async def _sincronizar_publica_luego_privada(
    session, compartida: "SesionCompartida", job: SyncJob, causa, competencia: str, privada: bool, progreso, abiertas: dict
) -> str:
    """Busca primero en la Consulta Unificada (publica). Solo si la causa no aparece ahi
    y el job trae credenciales, cae a "Mis Causas" (login). Sin credenciales, una causa no
    encontrada en la Unificada es error, igual que antes."""
    sincronizar = SINCRONIZADORES[competencia]
    clase_publica = SESIONES_PUBLICAS[competencia]
    try:
        if clase_publica is None:
            sesion_pjud = await compartida.obtener()
            await sincronizar(session, sesion_pjud, causa, progreso=progreso)
        else:
            sesion_publica = clase_publica(headless=settings.playwright_headless)
            await sesion_publica.iniciar()
            try:
                await sincronizar(session, sesion_publica, causa, progreso=progreso)
            finally:
                await sesion_publica.cerrar()
        return VISIBILIDAD_PUBLICA
    except (CausaNoEncontrada, LibroAmbiguoError) as exc:
        if not privada:
            if isinstance(exc, LibroAmbiguoError):
                raise LibroAmbiguoError(
                    f"{exc} La solicitud no trae credenciales (rut/clave/metodo_login), "
                    "asi que no se pudo resolver buscando en Mis Causas."
                ) from exc
            raise
        # Libro ambiguo: la Consulta Unificada devuelve una fila por libro, pero Mis Causas
        # solo lista las causas del usuario, asi que ahi puede resolverse.
        logger.info(
            "Causa %s no resuelta en la Consulta Unificada (%s); se busca en Mis Causas",
            causa.id, type(exc).__name__,
        )

    clase_privada = SESIONES_PRIVADAS[competencia]
    rut = descifrar(job.rut_cifrado)
    clave = descifrar(job.clave_cifrada)
    sesion_privada = clase_privada(
        rut, clave, job.metodo_login or clase_privada.METODO_CLAVE_PJUD, headless=settings.playwright_headless
    )
    abiertas["privada"] = sesion_privada
    await progreso("Causa no encontrada en Consulta Unificada; buscando en Mis Causas")
    try:
        await sesion_privada.iniciar()
    except LoginPrivadoError as exc:
        # Sin esto el error solo diria "login fallido" y ocultaria que el problema de fondo es
        # que la Consulta Unificada no devolvio la causa.
        raise LoginPrivadoError(
            f"La causa no se encontro en la Consulta Unificada y no se pudo iniciar sesion para "
            f"buscarla en Mis Causas: {exc}"
        ) from exc
    await sincronizar(session, sesion_privada, causa, privada=True, progreso=progreso)
    return VISIBILIDAD_PRIVADA


async def _procesar_job(compartida: "SesionCompartida", job_id: int) -> None:
    async with AsyncSessionLocal() as session:
        job = await session.get(SyncJob, job_id)
        competencia = _competencia_job(job)
        modelo = COMPETENCIA_MODELO[competencia]
        causa_id = _causa_id_job(job, competencia)
        causa = await session.get(modelo, causa_id)
        etiqueta = causa.rol_formateado if competencia == "civil" else causa.rit

        privada = job.rut_cifrado is not None
        logger.info("Job %s (%s) iniciado; credenciales=%s", job.id, etiqueta, "si" if privada else "no")
        # RUT del usuario que pidio el sync (ya normalizado); se lee antes de que las
        # credenciales se limpien al terminar el job.
        rut_usuario = descifrar(job.rut_cifrado) if privada else None
        sesion_privada: PjudSessionPrivada | None = None
        sesiones_abiertas: dict = {}
        progreso = functools.partial(_reportar_progreso, causa_id, competencia)

        try:
            if competencia == "familia":
                # Familia es siempre privada (el endpoint exige credenciales).
                rut = descifrar(job.rut_cifrado)
                clave = descifrar(job.clave_cifrada)
                sesion_privada = PjudSessionFamiliaPrivada(
                    rut, clave, job.metodo_login or PjudSessionFamiliaPrivada.METODO_CLAVE_PJUD,
                    headless=settings.playwright_headless,
                )
                await progreso("Iniciando sesion en la Oficina Judicial Virtual")
                await sesion_privada.iniciar()
                await sincronizar_causa_familia(session, sesion_privada, causa, progreso=progreso)
                visibilidad = VISIBILIDAD_PRIVADA
            else:
                visibilidad = await _sincronizar_publica_luego_privada(
                    session, compartida, job, causa, competencia, privada, progreso, sesiones_abiertas
                )

            causa.estado_sync = "Completo"
            # Consulta Unificada -> publica; solo Mis Causas -> privada (ver api/common/acceso.py).
            causa.visibilidad = visibilidad
            # Causa que solo se ve en Mis Causas: este usuario queda autorizado a consultarla.
            if visibilidad == VISIBILIDAD_PRIVADA and rut_usuario is not None:
                await permitir_usuario(session, competencia, causa_id, rut_usuario)
            causa.fecha_ultima_sincronizacion = datetime.now(timezone.utc)
            causa.ultimo_error = None
            # UPDATE explicito: `_reportar_progreso` escribio sync_detalle desde otra
            # sesion, asi que el ORM de esta no detecta el cambio a None.
            await session.execute(update(modelo).where(modelo.id == causa_id).values(sync_detalle=None))
            job.estado = "completo"
            job.finalizado_en = datetime.now(timezone.utc)
            _limpiar_credenciales(job)
            preparar_callback(job)
            await session.commit()
            logger.info("Job %s (%s) completado", job.id, etiqueta)
        except (CausaNoEncontrada, LoginPrivadoError, LibroAmbiguoError) as exc:
            await session.rollback()
            job = await session.get(SyncJob, job_id)
            causa = await session.get(modelo, causa_id)
            causa.estado_sync = "Error"
            causa.ultimo_error = str(exc)
            # Sync con credenciales y la causa no aparece en Mis Causas del usuario: pierde el acceso.
            if isinstance(exc, CausaNoEncontrada) and rut_usuario is not None:
                await revocar_usuario(session, competencia, causa_id, rut_usuario)
            # UPDATE explicito: `_reportar_progreso` pudo escribir sync_detalle desde otra
            # sesion durante el intento; una asignacion ORM normal no lo detectaria si el
            # valor en memoria de `causa` ya era None (ver comentario en el camino exitoso).
            await session.execute(update(modelo).where(modelo.id == causa_id).values(sync_detalle=None))
            job.estado = "error"
            job.error_mensaje = str(exc)
            job.finalizado_en = datetime.now(timezone.utc)
            _limpiar_credenciales(job)
            preparar_callback(job, MENSAJE_ERROR_LOGIN if isinstance(exc, LoginPrivadoError) else str(exc))
            await session.commit()
            logger.warning("Job %s: %s (%s)", job.id, type(exc).__name__, exc)
        except Exception as exc:
            await session.rollback()
            # `job.id` quedo expirado tras el flush fallido: leerlo aca dispararia un
            # lazy-load sincrono sobre la conexion rota (MissingGreenlet) y tumbaria
            # el worker entero. Usar el int que ya tenemos.
            logger.exception("Job %s fallo", job_id)
            job = await session.get(SyncJob, job_id)
            causa = await session.get(modelo, causa_id)
            if job.intentos < MAX_INTENTOS:
                job.estado = "pendiente"
                job.error_mensaje = str(exc)
            else:
                causa.estado_sync = "Error"
                causa.ultimo_error = str(exc)
                await session.execute(update(modelo).where(modelo.id == causa_id).values(sync_detalle=None))
                job.estado = "error"
                job.error_mensaje = str(exc)
                job.finalizado_en = datetime.now(timezone.utc)
                _limpiar_credenciales(job)
                preparar_callback(job, MENSAJE_ERROR_GENERICO)
            await session.commit()
        finally:
            sesion_privada = sesion_privada or sesiones_abiertas.get("privada")
            if sesion_privada is not None:
                try:
                    await asyncio.wait_for(sesion_privada.cerrar(), CIERRE_SESION_TIMEOUT_S)
                except Exception:
                    logger.exception("Error al cerrar la sesion privada del job %s", job_id)


async def _marcar_job_timeout(job_id: int) -> None:
    """Deja el job (y su causa) en error tras agotar `JOB_TIMEOUT_S`, libera las credenciales
    y avisa al callback, para que la cola siga y el cliente no espere para siempre."""
    mensaje = f"Tiempo maximo excedido ({JOB_TIMEOUT_S // 60} min): la sincronizacion quedo colgada"
    async with AsyncSessionLocal() as session:
        job = await session.get(SyncJob, job_id)
        if job is None or job.estado != "en_progreso":
            return
        competencia = _competencia_job(job)
        modelo = COMPETENCIA_MODELO[competencia]
        causa_id = _causa_id_job(job, competencia)
        causa = await session.get(modelo, causa_id)
        job.estado = "error"
        job.error_mensaje = mensaje
        job.finalizado_en = datetime.now(timezone.utc)
        _limpiar_credenciales(job)
        preparar_callback(job, MENSAJE_ERROR_GENERICO)
        if causa is not None:
            causa.estado_sync = "Error"
            causa.ultimo_error = mensaje
        await session.execute(update(modelo).where(modelo.id == causa_id).values(sync_detalle=None))
        await session.commit()


class SesionCompartida:
    """Sesion publica de larga duracion (solo la usan los jobs civiles), abierta de forma
    perezosa: el navegador no se abre al arrancar el worker sino al llegar el primer job que
    la necesita. Asi, si PJUD rechaza la IP, el worker arranca igual, no se cae ni entra en un
    bucle de reinicios, y el fallo cae en el manejo normal de errores del job. Tras un fallo
    al abrirla queda en enfriamiento (`en_enfriamiento`) para no seguir golpeando al sitio."""

    def __init__(self) -> None:
        self._sesion: PjudSessionAsync | None = None
        self._fallos = 0
        self._enfriar_hasta = 0.0

    @property
    def abierta(self) -> bool:
        return self._sesion is not None

    def segundos_de_enfriamiento(self) -> int:
        return max(0, int(self._enfriar_hasta - time.monotonic()))

    async def obtener(self) -> PjudSessionAsync:
        if self._sesion is not None:
            return self._sesion
        sesion = PjudSessionAsync(headless=settings.playwright_headless)
        try:
            await sesion.iniciar()
        except Exception:
            await self._cerrar_silencioso(sesion)
            self._fallos += 1
            espera = min(ENFRIAMIENTO_INICIAL_S * 2 ** (self._fallos - 1), ENFRIAMIENTO_MAX_S)
            self._enfriar_hasta = time.monotonic() + espera
            logger.error(
                "No se pudo abrir la Consulta Unificada (fallo %d seguido); el worker no tomara "
                "jobs durante %d s para no insistir contra PJUD", self._fallos, espera
            )
            raise
        self._fallos = 0
        self._enfriar_hasta = 0.0
        self._sesion = sesion
        return sesion

    async def cerrar(self) -> None:
        sesion, self._sesion = self._sesion, None
        if sesion is not None:
            await self._cerrar_silencioso(sesion)

    @staticmethod
    async def _cerrar_silencioso(sesion: PjudSessionAsync) -> None:
        """Cierra con plazo, por si el cierre tambien se cuelga. Nunca propaga."""
        try:
            await asyncio.wait_for(sesion.cerrar(), CIERRE_SESION_TIMEOUT_S)
        except Exception:
            logger.exception("No se pudo cerrar la sesion publica")


def _pausado() -> bool:
    return os.path.exists(os.path.join(settings.log_dir, ARCHIVO_PAUSA))


async def run() -> None:
    await _barrer_jobs_huerfanos()

    compartida = SesionCompartida()
    logger.info(
        "Worker de sincronizacion iniciado (headless=%s); la sesion publica se abre con el primer job",
        settings.playwright_headless,
    )

    tarea_callbacks = asyncio.create_task(run_callbacks())
    pausa_avisada = False
    enfriamiento_avisado = False
    try:
        while True:
            if _pausado():
                if not pausa_avisada:
                    logger.warning(
                        "Worker en PAUSA (existe %s): no se toman jobs ni se toca PJUD",
                        os.path.join(settings.log_dir, ARCHIVO_PAUSA),
                    )
                    pausa_avisada = True
                    # El navegador compartido no tiene por que seguir abierto mientras dura la pausa.
                    await compartida.cerrar()
                await asyncio.sleep(POLL_INTERVAL_S)
                continue
            if pausa_avisada:
                logger.info("Pausa levantada; el worker retoma la cola")
                pausa_avisada = False

            restante = compartida.segundos_de_enfriamiento()
            if restante > 0:
                if not enfriamiento_avisado:
                    logger.warning("Worker en enfriamiento: sin tomar jobs por %d s mas", restante)
                    enfriamiento_avisado = True
                await asyncio.sleep(min(POLL_INTERVAL_S, restante))
                continue
            enfriamiento_avisado = False

            job_id = await _tomar_siguiente_job()
            if job_id is None:
                await asyncio.sleep(POLL_INTERVAL_S)
                continue

            try:
                await asyncio.wait_for(_procesar_job(compartida, job_id), JOB_TIMEOUT_S)
            except asyncio.TimeoutError:
                logger.error("Job %s excedio %d s; se marca en error y se reinicia el navegador", job_id, JOB_TIMEOUT_S)
                await _marcar_job_timeout(job_id)
                # Perezoso: se reabre solo cuando otro job lo pida.
                await compartida.cerrar()
            await asyncio.sleep(PACING_ENTRE_JOBS_S + random.uniform(0, 2))
    finally:
        tarea_callbacks.cancel()
        await compartida.cerrar()


if __name__ == "__main__":
    asyncio.run(run())
