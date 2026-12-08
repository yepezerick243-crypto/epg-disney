
import re
import time
import requests
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from datetime import datetime, timedelta, time as dt_time
from zoneinfo import ZoneInfo
from pathlib import Path


# =====================================================
# CONFIGURACIÓN
# =====================================================

BASE = "https://mi.tv"
PAIS = "co"
CANAL_URI = "disney-multicountry"
CANAL = "DisneyChannelLatinAmerica.ar@Panregional"
NOMBRE = "Disney Channel"

LOGO = "https://commons.wikimedia.org/wiki/Special:FilePath/2025_Disney_Channel_logo.svg?width=512"

ZONA = ZoneInfo("America/Guayaquil")
OFFSET = -300

ARCHIVO = Path("disney.xml")
MAX_DIAS = 6

SESION = requests.Session()
SESION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Referer": "https://mi.tv/co/canales/disney-multicountry",
})


# =====================================================
# DESCARGA Y LECTURA DE MI.TV
# =====================================================

def obtener_html(fecha):
    url = (
        f"{BASE}/{PAIS}/async/channel/{CANAL_URI}/"
        f"{fecha.strftime('%Y-%m-%d')}/{OFFSET}"
    )

    for intento in range(4):
        try:
            respuesta = SESION.get(url, timeout=40)

            # Un 404 significa que mi.tv todavía no ofrece esa fecha.
            if respuesta.status_code == 404:
                print(f"Fecha no disponible en mi.tv: {fecha}")
                return None

            respuesta.raise_for_status()

            if not respuesta.text.strip():
                raise RuntimeError("mi.tv devolvió una respuesta vacía.")

            return respuesta.text

        except Exception as error:
            print(f"Error de conexión ({intento + 1}/4): {error}")

            if intento < 3:
                time.sleep(3)

    return None


def limpiar(valor):
    if not valor:
        return ""

    return re.sub(r"\s+", " ", str(valor)).strip()


def extraer_programas(html, fecha):
    soup = BeautifulSoup(html, "html.parser")
    lista = soup.select_one("ul.broadcasts")

    if lista is None:
        elementos = soup.find_all("li")
    else:
        elementos = lista.find_all("li", recursive=False)

    programas = []
    ultimo_inicio = None
    dia_actual = fecha
