from fastapi import FastAPI

from api.apelaciones.router import router as apelaciones_router
from api.auth.router import router as auth_router
from api.catalogo.router import router as catalogo_router
from api.civil.router import router as civil_router
from api.cobranza.router import router as cobranza_router
from api.familia.router import router as familia_router
from api.laboral.router import router as laboral_router
from api.penal.router import router as penal_router
from api.errors.handlers import registrar_exception_handlers
from api.logging_config import configurar_logger
from api.public_docs.router import router as public_docs_router
from api.suprema.router import router as suprema_router

configurar_logger("pjud.api", "api.log")

app = FastAPI(title="PJUD API", version="1.0")

registrar_exception_handlers(app)

app.include_router(auth_router)
app.include_router(apelaciones_router)
app.include_router(catalogo_router)
app.include_router(civil_router)
app.include_router(cobranza_router)
app.include_router(familia_router)
app.include_router(laboral_router)
app.include_router(penal_router)
app.include_router(suprema_router)
app.include_router(public_docs_router)


@app.get("/health")
async def health():
    return {"exito": True, "code": 200}
