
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

URL = "https://mi.tv/co/async/channel/disney-multicountry/-300"

CHANNEL_ID = "DisneyChannel.mx"
CHANNEL_NAME = "Disney Channel"

OUTPUT_FILE = "guide.xml"
TIMEZONE = ZoneInfo("America/Guayaquil")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)


# =========================
# DESCARGAR PROGRAMACIÓN
# =========================

def download_page():
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml",
        "Referer": "https://mi.tv/co/",
    }

    response = requests.get(
        URL,
        headers=headers,
        timeout=40
    )

    response.raise_for_status()

    if not response.text.strip():
        raise RuntimeError("mi.tv devolvió una página vacía")

    return response.text


# =========================
# LIMPIAR TEXTO
# =========================

def clean_text(text):
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# =========================
# EXTRAER HORARIO
# =========================

def parse_time(text):
    match = re.match(
        r"^\s*(\d{1,2}):(\d{2})\s*(am|pm)\s*",
        text,
        re.IGNORECASE
    )

    if not match:
        return None

    hour = int(match.group(1))
    minute = int(match.group(2))
    period = match.group(3).lower()

    if period == "am":
        hour = 0 if hour == 12 else hour
    else:
        hour = 12 if hour == 12 else hour + 12

    return hour, minute, match.end()


# =========================
# EXTRAER PROGRAMAS
# =========================

def extract_programs(html):
    soup = BeautifulSoup(html, "html.parser")

    found = []
    seen = set()

    for link in soup.find_all("a"):
        text = clean_text(link.get_text(" ", strip=True))

        parsed_time = parse_time(text)

        if not parsed_time:
            continue

        hour, minute, position = parsed_time

        content = clean_text(text[position:])

        if not content:
            continue

        key = (hour, minute, content)

        if key in seen:
            continue

        seen.add(key)

        # Separar el nombre del programa
        title_match = re.split(
            r"\s+(?=Temporada\s+\d+|Episodio\s+\d+)",
            content,
            maxsplit=1,
            flags=re.IGNORECASE
        )

        if len(title_match) > 1:
            title = title_match[0]
            description = title_match[1]
        else:
            # Alternativa si no aparece temporada
            parts = content.split(" - ", 1)

            if len(parts) > 1:
                title = parts[0]
                description = parts[1]
            else:
                title = content
                description = ""

        found.append({
            "hour": hour,
            "minute": minute,
            "title": clean_text(title),
            "description": clean_text(description),
        })

    # Ordenar por horario
    found.sort(
        key=lambda item: (
            item["hour"],
            item["minute"]
        )
    )

    if not found:
        raise RuntimeError(
            "No se encontraron programas en la página de mi.tv. "
            "Puede haber cambiado el HTML."
        )

    return found


# =========================
# CONVERTIR A XMLTV
# =========================

def create_xml(programs):
    root = ET.Element("tv")

    root.set("source-info-name", "mi.tv")
    root.set("source-info-url", "https://mi.tv")

    channel = ET.SubElement(
        root,
        "channel",
        id=CHANNEL_ID
    )

    ET.SubElement(
        channel,
        "display-name"
    ).text = CHANNEL_NAME

    today = datetime.now(TIMEZONE).date()

    starts = []
    current_date = today
    previous_minutes = None

    for program in programs:
        minutes = (
            program["hour"] * 60
            + program["minute"]
        )

        # Si el horario vuelve a una hora anterior,
        # corresponde al día siguiente.
        if (
            previous_minutes is not None
            and minutes < previous_minutes
        ):
            current_date += timedelta(days=1)

        start_local = datetime(
            current_date.year,
            current_date.month,
            current_date.day,
            program["hour"],
            program["minute"],
            tzinfo=TIMEZONE
        )

        starts.append(start_local)

        previous_minutes = minutes

    for index, program in enumerate(programs):
        start = starts[index]

        if index + 1 < len(starts):
            stop = starts[index + 1]
        else:
            stop = start + timedelta(minutes=30)

        if stop <= start:
            continue

        element = ET.SubElement(
            root,
            "programme",
            channel=CHANNEL_ID,
            start=start.strftime("%Y%m%d%H%M%S %z"),
            stop=stop.strftime("%Y%m%d%H%M%S %z")
        )

        ET.SubElement(
            element,
            "title",
            lang="es"
        ).text = program["title"]

        if program["description"]:
            ET.SubElement(
                element,
                "desc",
                lang="es"
            ).text = program["description"]

    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")

    # Guardar primero en un archivo temporal
    temp_file = OUTPUT_FILE + ".tmp"

    tree.write(
        temp_file,
        encoding="UTF-8",
        xml_declaration=True
    )

    # Validar que el XML pueda abrirse
    ET.parse(temp_file)

    # Reemplazar el archivo anterior solo si es válido
    Path(temp_file).replace(OUTPUT_FILE)

    logging.info(
        "XMLTV generado correctamente: %s programas",
        len(programs)
    )


# =========================
# EJECUCIÓN
# =========================

def main():
    logging.info("Descargando programación de mi.tv...")

    html = download_page()

    logging.info("Extrayendo programas...")

    programs = extract_programs(html)

    for program in programs:
        logging.info(
            "%02d:%02d - %s",
            program["hour"],
            program["minute"],
            program["title"]
        )

    create_xml(programs)


if __name__ == "__main__":
    main()
