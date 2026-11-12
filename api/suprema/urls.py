from api.config import settings


def url_publica_documento_suprema(causa_id, nombre_archivo: str, extension: str = ".pdf") -> str:
    base = settings.public_base_url.rstrip("/")
    return f"{base}/public/suprema/{causa_id}/{nombre_archivo}{extension}"
