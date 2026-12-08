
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

BASE_URL = "https://mi.tv/co/canales/disney-multicountry"

CHANNEL_ID = "DisneyChannel.mx"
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

def download_page(day):
    date_text = day.strftime("%Y-%m-%d")
    url = f"{BASE_URL}/{date_text}"

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml",
        "Referer": "https://mi.tv/co/",
    }

    logging.info("Descargando programación: %s", date_text)

    response = requests.get(
        url,
        headers=headers,
        timeout=40
    )

    response.raise_for_status()

    if not response.text.strip():
        raise RuntimeError(
            f"mi.tv devolvió una página vacía para {date_text}"
        )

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
# SEPARAR TÍTULO Y DESCRIPCIÓN
# =========================

def split_program_content(content):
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
        parts = content.split(" - ", 1)

        if len(parts) > 1:
            title = parts[0]
            description = parts[1]
        else:
            title = content
            description = ""

    return clean_text(title), clean_text(description)


# =========================
# EXTRAER PROGRAMAS
# =========================

def extract_programs(html, page_date):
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

        title, description = split_program_content(content)

        # Los programas de madrugada pertenecen al día siguiente
        # de la página consultada.
        program_date = page_date

        if hour < DAY_START_HOUR:
            program_date += timedelta(days=1)

        start_local = datetime(
            program_date.year,
            program_date.month,
            program_date.day,
            hour,
            minute,
            tzinfo=TIMEZONE
        )

        found.append({
            "start": start_local,
            "title": title,
            "description": description,
        })

    if not found:
        raise RuntimeError(
            f"No se encontraron programas para {page_date}. "
            "Se conservará el XML anterior."
        )

    found.sort(key=lambda item: item["start"])

    logging.info(
        "Programas encontrados para %s: %s",
        page_date.strftime("%Y-%m-%d"),
        len(found)
    )

    return found


# =========================
# LEER XML EXISTENTE
# =========================

def load_existing_xml():
    if not OUTPUT_FILE.exists():
        logging.warning(
            "No existe %s. Se creará el archivo.",
            OUTPUT_FILE
        )

        root = ET.Element("tv")
        root.set("source-info-name", "mi.tv")
        root.set("source-info-url", "https://mi.tv")

        return ET.ElementTree(root)

    logging.info("Usando XML existente: %s", OUTPUT_FILE)

    tree = ET.parse(OUTPUT_FILE)
    root = tree.getroot()

    # Asegurar que el canal exista
    channel = root.find(
        f"./channel[@id='{CHANNEL_ID}']"
    )

    if channel is None:
        channel = ET.SubElement(
            root,
            "channel",
            id=CHANNEL_ID
        )

        ET.SubElement(
            channel,
            "display-name"
        ).text = CHANNEL_NAME

    return tree


# =========================
# LEER FECHA XMLTV
# =========================

def parse_xmltv_datetime(value):
    try:
        parsed = datetime.strptime(
            value.strip(),
            "%Y%m%d%H%M%S %z"
        )

        return parsed.astimezone(TIMEZONE)

    except (ValueError, AttributeError):
        return None


# =========================
# ACTUALIZAR XML EXISTENTE
# =========================

def update_xml(programs, today):
    tree = load_existing_xml()
    root = tree.getroot()

    end_date = today + timedelta(days=DAYS_TO_FETCH - 1)

    now = datetime.now(TIMEZONE)

    # Eliminar únicamente los programas que vamos a actualizar:
    # desde hoy hasta el día 8, sin borrar programas pasados.
    #
    # Se conservan:
    # - Todas las fechas anteriores a hoy.
    # - Los programas de hoy que ya terminaron.
    # - Los programas futuros que estén fuera de la ventana.
    #
    # Se reemplazan:
    # - Los programas futuros de hoy.
    # - Los programas de los próximos 7 días.

    for element in list(root.findall("programme")):
        if element.get("channel") != CHANNEL_ID:
            continue

        start_text = element.get("start", "")
        start = parse_xmltv_datetime(start_text)

        if start is None:
            continue

        program_date = start.date()

        if today <= program_date <= end_date:
            # No borrar programas que ya pasaron.
            if start >= now:
                root.remove(element)

    # Ordenar y evitar duplicados por fecha/hora.
    unique_programs = {}

    for program in programs:
        start = program["start"]

        if start.date() < today:
            continue

        if start.date() > end_date:
            continue

        # No volver a agregar horarios de hoy que ya pasaron.
        # Se mantienen los que estaban guardados en el XML.
        if start.date() == today and start < now:
            continue

        key = start.strftime("%Y%m%d%H%M%S %z")

        if key not in unique_programs:
            unique_programs[key] = program

    ordered_programs = sorted(
        unique_programs.values(),
        key=lambda item: item["start"]
    )

    # Crear los nuevos elementos XMLTV.
    for index, program in enumerate(ordered_programs):
        start = program["start"]

        if index + 1 < len(ordered_programs):
            stop = ordered_programs[index + 1]["start"]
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

    # Ordenar todos los programas del XML por fecha y hora.
    programmes = root.findall("programme")

    def sort_key(element):
        parsed = parse_xmltv_datetime(
            element.get("start", "")
        )

        if parsed is None:
            return datetime.min.replace(tzinfo=TIMEZONE)

        return parsed

    programmes.sort(key=sort_key)

    for element in programmes:
        root.remove(element)

    for element in programmes:
        root.append(element)

    # Guardar temporalmente y validar antes de reemplazar.
    temp_file = OUTPUT_FILE.with_suffix(".xml.tmp")

    ET.indent(tree, space="  ")

    tree.write(
        temp_file,
        encoding="UTF-8",
        xml_declaration=True
    )

    # Comprobar que el XML temporal sea válido.
    ET.parse(temp_file)

    # Reemplazar el XML existente solo después de validar.
    temp_file.replace(OUTPUT_FILE)

    logging.info(
        "XML actualizado correctamente: %s",
        OUTPUT_FILE
    )

    logging.info(
        "Ventana actualizada: %s hasta %s",
        today.strftime("%Y-%m-%d"),
        end_date.strftime("%Y-%m-%d")
    )

    logging.info(
        "Programas nuevos agregados: %s",
        len(ordered_programs)
    )


# =========================
# EJECUCIÓN
# =========================

def main():
    today = datetime.now(TIMEZONE).date()

    logging.info("Actualizando EPG Disney Channel...")
    logging.info("Fecha de hoy: %s", today)
    logging.info("Se buscarán 8 días.")

    all_programs = []

    # Consultar hoy y los próximos 7 días.
    for offset in range(DAYS_TO_FETCH):
        page_date = today + timedelta(days=offset)

        html = download_page(page_date)

        programs = extract_programs(
            html,
            page_date
        )

        all_programs.extend(programs)

    # Actualizar el XML existente sin borrar el historial.
    update_xml(
        all_programs,
        today
    )


if __name__ == "__main__":
    main()
