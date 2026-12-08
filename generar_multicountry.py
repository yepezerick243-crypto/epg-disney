
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

import requests
from bs4 import BeautifulSoup


# =========================
# CONFIGURACIÓN
# =========================

# Página comprobada desde CMD: devuelve la programación del día.
START_URL = (
    "https://mi.tv/co/async/channel/"
    "disney-multicountry/-300"
)

# Enlace de navegación del canal; sus rutas se convertirán a /async/channel/.
CHANNEL_NAV_PREFIX = "/co/canales/disney-multicountry/"
ASYNC_BASE = "https://mi.tv/co/async/channel/disney-multicountry"

# ID solicitado para el XMLTV. El ID de mi.tv (slug del canal) es independiente.
CHANNEL_ID = "DisneyChannelLatinAmerica.ar@Panregional"
LEGACY_CHANNEL_IDS = {"DisneyChannel.mx"}

CHANNEL_NAME = "Disney Channel"

# Usar el XML que ya existe en el repositorio
OUTPUT_FILE = Path("disney_multicountry.xml")

TIMEZONE = ZoneInfo("America/Guayaquil")

# Hoy + los próximos 7 días = 8 días
DAYS_TO_FETCH = 8

# mi.tv organiza la programación aproximadamente desde las 5 a. m.
# Los horarios anteriores a las 5 a. m. se asignan al día siguiente
# de la página consultada.
DAY_START_HOUR = 5

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)


# =========================
# DESCARGAR PROGRAMACIÓN
# =========================

def download_page(url):
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml",
        "Referer": "https://mi.tv/co/",
    }

    logging.info("Descargando página: %s", url)

    response = requests.get(url, headers=headers, timeout=40)
    response.raise_for_status()

    if not response.text.strip():
        raise RuntimeError(f"mi.tv devolvió una página vacía: {url}")

    return response.text


# =========================
# LIMPIAR TEXTO
# =========================

def clean_text(text):
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# =========================
# FECHA REAL DE LA PÁGINA Y NAVEGACIÓN
# =========================

SPANISH_MONTHS = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
