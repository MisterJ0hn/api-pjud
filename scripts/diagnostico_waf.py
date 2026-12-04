"""Diagnostico de bloqueo WAF (F5) de PJUD desde el VPS. No toca la BD ni el codigo de prod.

Prueba, con el mismo lanzador que usan los workers (_lanzar_navegador), si el sitio carga o
rechaza ("La URL solicitada ha sido rechazada"), y muestra IP de salida y huellas del navegador.

Uso (con los workers pausados):
    docker compose run --rm --no-deps worker python -m scripts.diagnostico_waf
    docker compose run --rm --no-deps worker python -m scripts.diagnostico_waf --sin-parches
    docker compose run --rm --no-deps worker python -m scripts.diagnostico_waf --headed   (solo con display/xvfb)

Salida: veredicto OK / BLOQUEADO por cada URL, y screenshots en /tmp/waf_*.png
(para sacarlos: docker compose cp o montar volumen).
"""

import argparse
import asyncio
import json
import urllib.request

from playwright.async_api import async_playwright

from scraper.pjud_client_async import BASE_URL, HOME_URL, _lanzar_navegador

URLS = [HOME_URL, BASE_URL]
MARCAS_BLOQUEO = ("ha sido rechazada", "request rejected", "support id", "access denied")


def ip_salida() -> str:
    for u in ("https://api.ipify.org?format=json", "https://ifconfig.me/all.json"):
        try:
            with urllib.request.urlopen(u, timeout=10) as r:
                d = json.loads(r.read().decode())
                return d.get("ip") or d.get("ip_addr") or str(d)
        except Exception as e:  # noqa: BLE001
            ultimo = str(e)
    return f"no se pudo obtener ({ultimo})"


async def probar(headless: bool, parches: bool, variante: str = "") -> int:
    print(f"IP de salida: {ip_salida()}")
    print(f"headless={headless}  parches_anti_automatizacion={parches}\n")
    bloqueos = 0
    async with async_playwright() as p:
        if variante == "nuevo":  # headless "nuevo": mismo Chrome que el headed (UA, plugins, window.chrome)
            browser = await p.chromium.launch(
                headless=headless, channel="chromium",
                args=["--disable-blink-features=AutomationControlled"],
                ignore_default_args=["--enable-automation"])
            ctx = await browser.new_context(locale="es-CL", timezone_id="America/Santiago")
        elif variante == "ua":  # headless actual + UA sin "Headless"
            browser, ctx0 = await _lanzar_navegador(p, headless)
            ua = (await (await ctx0.new_page()).evaluate("navigator.userAgent")).replace("HeadlessChrome", "Chrome")
            await ctx0.close()
            ctx = await browser.new_context(locale="es-CL", timezone_id="America/Santiago", user_agent=ua)
        elif parches:
            browser, ctx = await _lanzar_navegador(p, headless)
        else:  # comportamiento anterior (el que el WAF empezo a rechazar)
            browser = await p.chromium.launch(headless=headless)
            ctx = await browser.new_context()
        page = await ctx.new_page()

        for i, url in enumerate(URLS):
            print(f"== {url}")
            try:
                resp = await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
                await page.wait_for_timeout(4000)
                status = resp.status if resp else None
                titulo = await page.title()
                cuerpo = (await page.inner_text("body"))[:600].replace("\n", " ")
                bloqueado = any(m in (cuerpo + " " + titulo).lower() for m in MARCAS_BLOQUEO) or status in (403, 406)
                bloqueos += bloqueado
                print(f"   status={status}  titulo={titulo!r}")
                print(f"   cuerpo: {cuerpo[:250]!r}")
                print(f"   VEREDICTO: {'BLOQUEADO' if bloqueado else 'OK'}")
            except Exception as e:  # noqa: BLE001
                bloqueos += 1
                print(f"   ERROR: {type(e).__name__}: {e}\n   VEREDICTO: BLOQUEADO/ERROR")
            await page.screenshot(path=f"/tmp/waf_{i}.png")

        huella = await page.evaluate("""() => ({
            webdriver: navigator.webdriver,
            ua: navigator.userAgent,
            lang: navigator.languages,
            tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
            plugins: navigator.plugins.length,
            cores: navigator.hardwareConcurrency,
            chrome: !!window.chrome,
        })""")
        print("\nHuella del navegador:", json.dumps(huella, ensure_ascii=False, indent=2))
        await browser.close()

    print(f"\nRESUMEN: {'BLOQUEADO' if bloqueos else 'OK, el sitio carga'} ({bloqueos}/{len(URLS)} URLs con bloqueo)")
    return 1 if bloqueos else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--headed", action="store_true", help="navegador visible (requiere display/xvfb)")
    ap.add_argument("--variante", choices=["nuevo", "ua"], default="", help="nuevo=channel chromium; ua=UA sin Headless")
    ap.add_argument("--sin-parches", action="store_true", help="lanzar Chromium con valores por defecto")
    a = ap.parse_args()
    raise SystemExit(asyncio.run(probar(headless=not a.headed, parches=not a.sin_parches, variante=a.variante)))
