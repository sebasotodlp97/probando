from __future__ import annotations

import argparse
import html
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote_plus
from urllib.request import Request, urlopen
from wsgiref.simple_server import make_server

BASE_URL = "https://www.portalinmobiliario.com/venta/oficina/las-condes-metropolitana"
DB_PATH = Path("publicaciones.db")
STATIC_DIR = Path("static")
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

DEMO_PUBLICACIONES = [
    {
        "external_id": "MLC-DEMO-1001",
        "titulo": "Oficina habilitada en Apoquindo",
        "precio": "7.200 UF",
        "ubicacion": "Las Condes, Metropolitana",
        "atributos": "85 m² totales | 2 baños | 1 privado",
        "link": BASE_URL,
    },
    {
        "external_id": "MLC-DEMO-1002",
        "titulo": "Oficina planta libre cerca de Metro El Golf",
        "precio": "9.850 UF",
        "ubicacion": "El Golf, Las Condes",
        "atributos": "120 m² totales | 3 baños | 2 estacionamientos",
        "link": BASE_URL,
    },
]


def utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def today_utc_date() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS publicaciones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                external_id TEXT UNIQUE NOT NULL,
                titulo TEXT NOT NULL,
                precio TEXT,
                ubicacion TEXT,
                atributos TEXT,
                link TEXT NOT NULL,
                fecha_creacion TEXT NOT NULL,
                fecha_ultima_actualizacion TEXT NOT NULL
            )
            """
        )

        cols = {r[1] for r in conn.execute("PRAGMA table_info(publicaciones)").fetchall()}
        if "fecha_creacion" not in cols:
            conn.execute(
                "ALTER TABLE publicaciones ADD COLUMN fecha_creacion TEXT DEFAULT ''"
            )
            conn.execute(
                "UPDATE publicaciones SET fecha_creacion = COALESCE(fecha_scrape, '') WHERE fecha_creacion = ''"
            )
        if "fecha_ultima_actualizacion" not in cols:
            conn.execute(
                "ALTER TABLE publicaciones ADD COLUMN fecha_ultima_actualizacion TEXT DEFAULT ''"
            )
            conn.execute(
                "UPDATE publicaciones SET fecha_ultima_actualizacion = COALESCE(fecha_scrape, fecha_creacion, '') WHERE fecha_ultima_actualizacion = ''"
            )


def _extract_external_id(link: str) -> str:
    match = re.search(r"/([A-Z]{2,}-\d+)", link)
    return match.group(1) if match else link


def _page_url(page: int) -> str:
    if page <= 1:
        return BASE_URL
    offset = (page - 1) * 48
    return f"{BASE_URL}_Desde_{offset}_NoIndex_True"


def _download(url: str) -> str:
    req = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=30) as response:
        return response.read().decode("utf-8", errors="replace")


def _parse_state_payload(html_text: str) -> list[dict[str, Any]]:
    match = re.search(r"window\.__PRELOADED_STATE__\s*=\s*(\{.*?\});", html_text, re.S)
    if not match:
        return []

    raw = match.group(1).replace("undefined", "null")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return []

    items = payload.get("initialState", {}).get("components", {}).get("items", [])
    publicaciones: list[dict[str, Any]] = []
    for item in items:
        if item.get("type") != "item":
            continue

        data = item.get("item", {})
        link = data.get("permalink") or ""
        if not link:
            continue

        title = data.get("title") or "Sin título"
        price_block = data.get("price", {})
        amount = price_block.get("amount")
        currency = price_block.get("currency_id") or ""
        price = f"{amount} {currency}" if amount else "No informado"

        location = (
            data.get("location", {}).get("address_line")
            or data.get("location", {}).get("neighborhood")
            or "No informada"
        )

        attrs = [a.get("value_name") for a in data.get("attributes", []) if a.get("value_name")]
        atributos = " | ".join(attrs) if attrs else "No informados"

        publicaciones.append(
            {
                "external_id": _extract_external_id(link),
                "titulo": str(title),
                "precio": str(price),
                "ubicacion": str(location),
                "atributos": str(atributos),
                "link": str(link),
            }
        )

    return publicaciones


def _upsert_publicaciones(publicaciones: list[dict[str, str]]) -> tuple[int, int]:
    nuevas, actualizadas = 0, 0
    now = utc_iso_now()

    with get_db() as conn:
        for p in publicaciones:
            row = conn.execute(
                "SELECT id FROM publicaciones WHERE external_id = ?",
                (p["external_id"],),
            ).fetchone()

            if row:
                conn.execute(
                    """
                    UPDATE publicaciones
                    SET titulo = ?, precio = ?, ubicacion = ?, atributos = ?, link = ?, fecha_ultima_actualizacion = ?
                    WHERE external_id = ?
                    """,
                    (
                        p["titulo"],
                        p["precio"],
                        p["ubicacion"],
                        p["atributos"],
                        p["link"],
                        now,
                        p["external_id"],
                    ),
                )
                actualizadas += 1
            else:
                conn.execute(
                    """
                    INSERT INTO publicaciones (
                        external_id, titulo, precio, ubicacion, atributos, link, fecha_creacion, fecha_ultima_actualizacion
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        p["external_id"],
                        p["titulo"],
                        p["precio"],
                        p["ubicacion"],
                        p["atributos"],
                        p["link"],
                        now,
                        now,
                    ),
                )
                nuevas += 1

    return nuevas, actualizadas


def scrapear_portal(max_paginas: int = 1) -> tuple[int, int]:
    all_publicaciones: list[dict[str, str]] = []
    for page in range(1, max_paginas + 1):
        content = _download(_page_url(page))
        all_publicaciones.extend(_parse_state_payload(content))
    return _upsert_publicaciones(all_publicaciones)


def cargar_datos_demo() -> tuple[int, int]:
    return _upsert_publicaciones(DEMO_PUBLICACIONES)


def limpiar_nuevas_de_hoy() -> int:
    today = today_utc_date()
    with get_db() as conn:
        result = conn.execute(
            "DELETE FROM publicaciones WHERE substr(fecha_creacion, 1, 10) = ?",
            (today,),
        )
    return result.rowcount


def _fetch_nuevas_hoy() -> list[sqlite3.Row]:
    today = today_utc_date()
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT *
            FROM publicaciones
            WHERE substr(fecha_creacion, 1, 10) = ?
            ORDER BY fecha_creacion DESC
            """,
            (today,),
        ).fetchall()
    return rows


def _render_html(publicaciones_hoy: list[sqlite3.Row], message: str = "") -> bytes:
    cards: list[str] = []
    for p in publicaciones_hoy:
        cards.append(
            f"""
            <article class=\"card\">
              <h3>{html.escape(p['titulo'])}</h3>
              <p><strong>Precio:</strong> {html.escape(p['precio'] or 'No informado')}</p>
              <p><strong>Ubicación:</strong> {html.escape(p['ubicacion'] or 'No informada')}</p>
              <p><strong>Atributos:</strong> {html.escape(p['atributos'] or 'No informados')}</p>
              <p><strong>Fecha creación:</strong> {html.escape(p['fecha_creacion'])}</p>
              <a href=\"{html.escape(p['link'])}\" target=\"_blank\" rel=\"noopener noreferrer\">Ver publicación original</a>
            </article>
            """
        )

    cards_html = "\n".join(cards) if cards else "<p>Hoy no hay publicaciones nuevas guardadas.</p>"
    alert = f"<p class='alert'>{html.escape(message)}</p>" if message else ""

    html_text = f"""<!doctype html>
<html lang=\"es\">
<head>
<meta charset=\"utf-8\" />
<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />
<title>Plataforma Inmobiliaria</title>
<link rel=\"stylesheet\" href=\"/static/styles.css\" />
</head>
<body>
<header>
  <h1>Nuevas publicaciones del día (Portalinmobiliario)</h1>
  <p>Mostrando solo nuevas de hoy: <code>{today_utc_date()}</code> (UTC).</p>
</header>
<main>
  <section class=\"actions\">
    <form method=\"post\" action=\"/scrapear\" class=\"form-inline\">
      <label for=\"paginas\">Páginas a scrapear:</label>
      <input id=\"paginas\" name=\"paginas\" type=\"number\" min=\"1\" max=\"10\" value=\"1\" />
      <button type=\"submit\">Buscar nuevas reales</button>
    </form>

    <form method=\"post\" action=\"/demo\" class=\"form-inline\">
      <button type=\"submit\" class=\"secondary\">Cargar demo (para probar botones)</button>
    </form>

    <form method=\"post\" action=\"/limpiar-hoy\" class=\"form-inline\">
      <button type=\"submit\" class=\"danger\">Limpiar nuevas de hoy</button>
    </form>

    {alert}
  </section>

  <section class=\"results\">
    <h2>Nuevas de hoy: {len(publicaciones_hoy)}</h2>
    <div class=\"cards\">{cards_html}</div>
  </section>
</main>
</body>
</html>"""
    return html_text.encode("utf-8")


def _serve_static(path: str) -> tuple[str, bytes] | None:
    file_path = STATIC_DIR / path.replace("/", "")
    if not file_path.exists() or file_path.suffix != ".css":
        return None
    return "text/css; charset=utf-8", file_path.read_bytes()


def _redirect(start_response, message: str):
    start_response("303 See Other", [("Location", f"/?msg={quote_plus(message)}")])
    return [b""]


def application(environ, start_response):
    method = environ.get("REQUEST_METHOD", "GET")
    path = environ.get("PATH_INFO", "/")

    if path.startswith("/static/") and method == "GET":
        static = _serve_static(path[len("/static/") :])
        if static:
            content_type, data = static
            start_response("200 OK", [("Content-Type", content_type)])
            return [data]

    if path == "/" and method == "GET":
        query = parse_qs(environ.get("QUERY_STRING", ""))
        message = query.get("msg", [""])[0]
        body = _render_html(_fetch_nuevas_hoy(), message)
        start_response("200 OK", [("Content-Type", "text/html; charset=utf-8")])
        return [body]

    if path == "/scrapear" and method == "POST":
        size = int(environ.get("CONTENT_LENGTH") or 0)
        raw_body = environ["wsgi.input"].read(size).decode("utf-8")
        form = parse_qs(raw_body)
        paginas = max(1, min(10, int(form.get("paginas", ["1"])[0])))

        try:
            nuevas, actualizadas = scrapear_portal(paginas)
            msg = f"Scraping OK: {nuevas} nuevas, {actualizadas} actualizadas."
        except Exception as exc:  # noqa: BLE001
            msg = (
                "No se pudo scrapear por red/proxy en este entorno. "
                f"Detalle: {exc}. Usa 'Cargar demo'."
            )
        return _redirect(start_response, msg)

    if path == "/demo" and method == "POST":
        nuevas, actualizadas = cargar_datos_demo()
        return _redirect(start_response, f"Demo OK: {nuevas} nuevas, {actualizadas} actualizadas.")

    if path == "/limpiar-hoy" and method == "POST":
        borradas = limpiar_nuevas_de_hoy()
        return _redirect(start_response, f"Limpieza OK: {borradas} publicaciones nuevas de hoy eliminadas.")

    start_response("404 Not Found", [("Content-Type", "text/plain; charset=utf-8")])
    return [b"Not Found"]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Plataforma de scraping Portalinmobiliario")
    parser.add_argument("--host", default="0.0.0.0", help="Host del servidor (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=5000, help="Puerto del servidor (default: 5000)")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    init_db()
    print(f"Servidor en http://127.0.0.1:{args.port}")
    with make_server(args.host, args.port, application) as server:
        server.serve_forever()
