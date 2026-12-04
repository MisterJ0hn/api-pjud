"""Diagnostico del login privado paso a paso (por que queda en /home/). No toca la BD.

Credenciales por variables de entorno (no quedan en el historial ni en los logs):
    docker compose run --rm --no-deps -e PJUD_RUT=12345678-9 -e PJUD_CLAVE='xxx' \
        worker python -m scripts.diagnostico_login [--metodo 1|2] [--headless]

metodo 1 = Clave Poder Judicial (default), 2 = Clave Unica.
Corre headed (Xvfb del entrypoint) como el worker. Deja capturas en /tmp/login_*.png.
Cada intento fallido suma reputacion negativa a la IP: no lo repitas en bucle.
"""

import argparse
import asyncio
import os

from playwright.async_api import async_playwright

from scraper.pjud_client_async import HOME_URL, PjudSessionPrivada, _lanzar_navegador

MARCAS_WAF = ("ha sido rechazada", "numero de soporte", "request rejected")


async def estado(page, etiqueta: str, n: int) -> str:
    titulo = await page.title()
    try:
        cuerpo = (await page.inner_text("body"))[:3000]
    except Exception:  # noqa: BLE001
        cuerpo = ""
    waf = any(m in (titulo + " " + cuerpo).lower() for m in MARCAS_WAF)
    # mensajes de error visibles (alertas / modales / textos en rojo)
    msgs = await page.evaluate("""() => [...document.querySelectorAll(
        '.alert, .modal.in, .text-danger, .error, [class*=error], [class*=invalid]')]
        .filter(e => e.offsetWidth || e.offsetHeight)
        .map(e => (e.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 200))
        .filter(Boolean).slice(0, 5)""")
    await page.screenshot(path=f"/tmp/login_{n}_{etiqueta}.png")
    print(f"[{n}] {etiqueta}: url={page.url}\n    titulo={titulo!r}  WAF={'SI' if waf else 'no'}")
    for m in msgs:
        print(f"    mensaje visible: {m!r}")
    return "waf" if waf else ""


async def main(metodo: int, headless: bool) -> int:
    rut, clave = os.environ.get("PJUD_RUT"), os.environ.get("PJUD_CLAVE")
    if not rut or not clave:
        print("Faltan PJUD_RUT / PJUD_CLAVE")
        return 2
    sesion = PjudSessionPrivada(rut, clave, metodo, headless=headless)
    async with async_playwright() as p:
        sesion._playwright = None  # el context manager se encarga de cerrar
        browser, ctx = await _lanzar_navegador(p, headless)
        page = await ctx.new_page()
        sesion._page = page

        # Respuestas del login que no sean 2xx/3xx (WAF o servidor)
        page.on("response", lambda r: print(f"    HTTP {r.status} {r.url[:110]}")
                if r.status >= 400 else None)

        await page.goto(HOME_URL, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(5000)
        if await estado(page, "home", 1) == "waf":
            print("\nVEREDICTO: el WAF rechaza ya en /home/ (bloqueo de huella/IP, no del login)")
            await browser.close()
            return 1

        try:
            if metodo == PjudSessionPrivada.METODO_CLAVE_UNICA:
                await sesion._login_clave_unica()
            else:
                await sesion._login_clave_pjud()
        except Exception as e:  # noqa: BLE001
            print(f"    ERROR en formulario: {type(e).__name__}: {e}")
            await estado(page, "error_form", 2)
            await browser.close()
            return 1

        for i in range(1, 8):  # ~16 s observando
            await page.wait_for_timeout(2000)
            ok = "indexN.php" in page.url
            if i in (1, 3, 7) or ok:
                await estado(page, "post_login", 2 + i)
            if ok:
                print("\nVEREDICTO: LOGIN OK")
                await browser.close()
                return 0
        print("\nVEREDICTO: login NO completado. Mira 'mensaje visible' y las capturas:\n"
              "  - WAF=SI                -> bloqueo del WAF en el POST de login\n"
              "  - mensaje de credenciales -> clave/rut incorrectos o cuenta bloqueada\n"
              "  - HTTP 4xx/5xx           -> rechazo del servidor/WAF\n"
              "  - nada visible           -> reCAPTCHA invisible puntuando bajo (IP/huella)")
        await browser.close()
        return 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--metodo", type=int, default=1, choices=[1, 2])
    ap.add_argument("--headless", action="store_true")
    a = ap.parse_args()
    raise SystemExit(asyncio.run(main(a.metodo, a.headless)))
