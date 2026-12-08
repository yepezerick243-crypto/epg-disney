import logging
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

import requests
from bs4 import BeautifulSoup


# =====================================================
# CONFIGURACIÓN
# =====================================================

START_URL = (
    "https://mi.tv/co/async/channel/"
    "disney-multicountry/-300"
)

CHANNEL_NAV_PREFIX = (
    "/co/canales/disney-multicountry/"
)

ASYNC_BASE = (
    "https://mi.tv/co/async/channel/"
    "disney-multicountry"
)

CHANNEL_ID = "DisneyChannelLatinAmerica.ar@Panregional"

LEGACY_CHANNEL_IDS = {
    "DisneyChannel.mx"
}

CHANNEL_NAME = "Disney Channel"

OUTPUT_FILE = Path(
    "disney_multicountry.xml"
)

TIMEZONE = ZoneInfo(
    "America/Guayaquil"
)

# Hoy + los próximos 7 días
DAYS_TO_FETCH = 8

# Los programas antes de las 5 a. m.
# se asignan al día siguiente.
DAY_START_HOUR = 5

# Solo se permiten estos enlaces de navegación.
# Se excluyen las rutas con fechas antiguas.
ALLOWED_SLUGS = {
    "manana",
    "lunes",
    "martes",
    "miercoles",
    "jueves",
    "viernes",
    "sabado",
    "domingo",
}

SPANISH_MONTHS = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)


# =====================================================
# DESCARGAR PÁGINA
# =====================================================

def download_page(url):
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml",
        "Referer": "https://mi.tv/co/",
    }

    logging.info(
        "Descargando página: %s",
        url
    )

    response = requests.get(
        url,
        headers=headers,
        timeout=40
    )

    response.raise_for_status()

    if not response.text.strip():
        raise RuntimeError(
            f"mi.tv devolvió una página vacía: {url}"
        )

    return response.text


# =====================================================
# LIMPIAR TEXTO
# =====================================================

def clean_text(text):
    text = re.sub(
        r"\s+",
        " ",
        text
    )

    return text.strip()


# =====================================================
# OBTENER FECHA REAL DE LA PÁGINA
# =====================================================

def get_page_date(html, today):
    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    heading = soup.find("h1")

    if heading is None:
        raise RuntimeError(
            "No se encontró el encabezado de fecha de mi.tv."
        )

    heading_text = clean_text(
        heading.get_text(" ", strip=True)
    )

    match = re.search(
        r"\b(\d{1,2})\s+de\s+([a-záéíóú]+)",
        heading_text,
        re.IGNORECASE
    )

    if not match:
        raise RuntimeError(
            f"No se pudo leer la fecha: {heading_text}"
        )

    day_number = int(
        match.group(1)
    )

    month_name = match.group(2).lower()

    month_number = SPANISH_MONTHS.get(
        month_name
    )

    if month_number is None:
        raise RuntimeError(
            f"Mes no reconocido: {month_name}"
        )

    candidates = []

    for year in (
        today.year - 1,
        today.year,
        today.year + 1
    ):
        try:
            candidates.append(
                datetime(
                    year,
                    month_number,
                    day_number
                ).date()
            )

        except ValueError:
            continue

    if not candidates:
        raise RuntimeError(
            f"Fecha inválida: {heading_text}"
        )

    return min(
        candidates,
        key=lambda date: abs(
            (date - today).days
        )
    )


# =====================================================
# OBTENER ENLACES FUTUROS
# =====================================================

def get_future_page_urls(html):
    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    urls = []

    for link in soup.find_all(
        "a",
        href=True
    ):
        href = link["href"].strip()

        if not href.startswith(
            CHANNEL_NAV_PREFIX
        ):
            continue

        slug = (
            href.rstrip("/")
            .split("/")[-1]
            .lower()
        )

        # Ignorar enlaces con fechas específicas,
        # por ejemplo 2026-12-06 o 2026-11-30.
        if re.fullmatch(
            r"\d{4}-\d{2}-\d{2}",
            slug
        ):
            continue

        # Ignorar ayer, hoy y cualquier ruta
        # que no sea uno de los días permitidos.
        if slug not in ALLOWED_SLUGS:
            continue

        url = (
            f"{ASYNC_BASE}/{slug}/-300"
        )

        if url not in urls:
            urls.append(url)

    return urls


# =====================================================
# CONVERTIR HORA
# =====================================================

def parse_time(text):
    match = re.match(
        r"^\s*(\d{1,2}):(\d{2})\s*(am|pm)\s*",
        text,
        re.IGNORECASE
    )

    if not match:
        return None

    hour = int(
        match.group(1)
    )

    minute = int(
        match.group(2)
    )

    period = match.group(3).lower()

    if period == "am":
        hour = 0 if hour == 12 else hour

    else:
        hour = (
            12 if hour == 12
            else hour + 12
        )

    return (
        hour,
        minute,
        match.end()
    )


# =====================================================
# SEPARAR TÍTULO Y DESCRIPCIÓN
# =====================================================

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
        parts = content.split(
            " - ",
            1
        )

        if len(parts) > 1:
            title = parts[0]
            description = parts[1]

        else:
            title = content
            description = ""

    return (
        clean_text(title),
        clean_text(description)
    )


# =====================================================
# EXTRAER PROGRAMAS DE UNA PÁGINA
# =====================================================

def extract_programs(html, page_date):
    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    found = []
    seen = set()

    for link in soup.find_all("a"):
        text = clean_text(
            link.get_text(
                " ",
                strip=True
            )
        )

        parsed_time = parse_time(
            text
        )

        if not parsed_time:
            continue

        hour, minute, position = parsed_time

        content = clean_text(
            text[position:]
        )

        if not content:
            continue

        key = (
            hour,
            minute,
            content
        )

        if key in seen:
            continue

        seen.add(key)

        title, description = split_program_content(
            content
        )

        program_date = page_date

        # Los programas de madrugada
        # pertenecen al día siguiente.
        if hour < DAY_START_HOUR:
            program_date += timedelta(
                days=1
            )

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

    found.sort(
        key=lambda item: item["start"]
    )

    logging.info(
        "Programas encontrados para %s: %s",
        page_date.strftime("%Y-%m-%d"),
        len(found)
    )

    return found


# =====================================================
# RECORRER AUTOMÁTICAMENTE LOS 8 DÍAS
# =====================================================

def fetch_next_eight_days(today):
    end_date = today + timedelta(
        days=DAYS_TO_FETCH - 1
    )

    wanted_dates = {
        today + timedelta(days=offset)
        for offset in range(DAYS_TO_FETCH)
    }

    queue = [
        START_URL
    ]

    visited_urls = set()
    collected_page_dates = set()
    all_programs = []

    # Solo se recorrerán las rutas de días de semana.
    # Las fechas antiguas ya se filtran en
    # get_future_page_urls().
    max_pages = 15

    while (
        queue
        and len(
            collected_page_dates.intersection(
                wanted_dates
            )
        ) < DAYS_TO_FETCH
    ):
        url = queue.pop(0)

        if url in visited_urls:
            continue

        visited_urls.add(url)

        if len(visited_urls) > max_pages:
            raise RuntimeError(
                "Se alcanzó el límite de páginas "
                "sin completar los 8 días."
            )

        html = download_page(
            url
        )

        page_date = get_page_date(
            html,
            today
        )

        logging.info(
            "La página corresponde a: %s",
            page_date
        )

        # Solo guardar páginas de hoy
        # y de los próximos 7 días.
        if today <= page_date <= end_date:
            if page_date not in collected_page_dates:
                programs = extract_programs(
                    html,
                    page_date
                )

                all_programs.extend(
                    programs
                )

                collected_page_dates.add(
                    page_date
                )

        # Buscar los siguientes días,
        # pero no seguir fechas antiguas.
        for next_url in get_future_page_urls(html):
            if (
                next_url not in visited_urls
                and next_url not in queue
            ):
                queue.append(
                    next_url
                )

    missing_dates = sorted(
        wanted_dates - collected_page_dates
    )

    if missing_dates:
        missing_text = ", ".join(
            date.strftime("%Y-%m-%d")
            for date in missing_dates
        )

        raise RuntimeError(
            "No se pudieron recuperar todos los días: "
            f"{missing_text}. "
            "No se modificará el XML."
        )

    logging.info(
        "Se recuperaron los 8 días correctamente."
    )

    return all_programs


# =====================================================
# LEER XML EXISTENTE
# =====================================================

def load_existing_xml():
    if not OUTPUT_FILE.exists():
        logging.warning(
            "No existe %s. Se creará el archivo.",
            OUTPUT_FILE
        )

        root = ET.Element(
            "tv"
        )

        root.set(
            "source-info-name",
            "mi.tv"
        )

        root.set(
            "source-info-url",
            "https://mi.tv"
        )

        return ET.ElementTree(
            root
        )

    logging.info(
        "Usando XML existente: %s",
        OUTPUT_FILE
    )

    tree = ET.parse(
        OUTPUT_FILE
    )

    root = tree.getroot()

    channel = root.find(
        f"./channel[@id='{CHANNEL_ID}']"
    )

    # Migrar el ID antiguo si todavía existe.
    for legacy_id in LEGACY_CHANNEL_IDS:
        legacy_channel = root.find(
            f"./channel[@id='{legacy_id}']"
        )

        if legacy_channel is not None:
            if channel is None:
                legacy_channel.set(
                    "id",
                    CHANNEL_ID
                )

                channel = legacy_channel

            else:
                root.remove(
                    legacy_channel
                )

        for programme in root.findall(
            "programme"
        ):
            if programme.get("channel") == legacy_id:
                programme.set(
                    "channel",
                    CHANNEL_ID
                )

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


# =====================================================
# LEER FECHA XMLTV
# =====================================================

def parse_xmltv_datetime(value):
    try:
        parsed = datetime.strptime(
            value.strip(),
            "%Y%m%d%H%M%S %z"
        )

        return parsed.astimezone(
            TIMEZONE
        )

    except (
        ValueError,
        AttributeError
    ):
        return None


# =====================================================
# ACTUALIZAR XML EXISTENTE
# =====================================================

def update_xml(programs, today):
    tree = load_existing_xml()

    root = tree.getroot()

    end_date = today + timedelta(
        days=DAYS_TO_FETCH - 1
    )

    now = datetime.now(
        TIMEZONE
    )

    # Eliminar únicamente programas futuros
    # de hoy y de los próximos 7 días.
    #
    # Se conservan:
    # - Todos los programas de fechas pasadas.
    # - Los programas de hoy que ya terminaron.
    # - Los programas fuera de la ventana.

    for element in list(
        root.findall("programme")
    ):
        if element.get("channel") != CHANNEL_ID:
            continue

        start_text = element.get(
            "start",
            ""
        )

        start = parse_xmltv_datetime(
            start_text
        )

        if start is None:
            continue

        program_date = start.date()

        if today <= program_date <= end_date:
            if start >= now:
                root.remove(
                    element
                )

    # Evitar duplicados por fecha y hora.
    unique_programs = {}

    for program in programs:
        start = program["start"]

        if start.date() < today:
            continue

        if start.date() > end_date:
            continue

        # No agregar de nuevo programas
        # de hoy que ya pasaron.
        if (
            start.date() == today
            and start < now
        ):
            continue

        key = start.strftime(
            "%Y%m%d%H%M%S %z"
        )

        if key not in unique_programs:
            unique_programs[key] = program

    ordered_programs = sorted(
        unique_programs.values(),
        key=lambda item: item["start"]
    )

    # Agregar los programas nuevos.
    for index, program in enumerate(
        ordered_programs
    ):
        start = program["start"]

        if index + 1 < len(ordered_programs):
            stop = ordered_programs[
                index + 1
            ]["start"]

        else:
            stop = start + timedelta(
                minutes=30
            )

        if stop <= start:
            continue

        element = ET.SubElement(
            root,
            "programme",
            channel=CHANNEL_ID,
            start=start.strftime(
                "%Y%m%d%H%M%S %z"
            ),
            stop=stop.strftime(
                "%Y%m%d%H%M%S %z"
            )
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

    # Ordenar todos los programas del XML.
    programmes = root.findall(
        "programme"
    )

    def sort_key(element):
        parsed = parse_xmltv_datetime(
            element.get(
                "start",
                ""
            )
        )

        if parsed is None:
            return datetime.min.replace(
                tzinfo=TIMEZONE
            )

        return parsed

    programmes.sort(
        key=sort_key
    )

    for element in programmes:
        root.remove(
            element
        )

    for element in programmes:
        root.append(
            element
        )

    # Guardar temporalmente.
    temp_file = OUTPUT_FILE.with_suffix(
        ".xml.tmp"
    )

    ET.indent(
        tree,
        space="  "
    )

    tree.write(
        temp_file,
        encoding="UTF-8",
        xml_declaration=True
    )

    # Validar antes de reemplazar el XML.
    ET.parse(
        temp_file
    )

    # Reemplazar el mismo XML existente.
    temp_file.replace(
        OUTPUT_FILE
    )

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


# =====================================================
# EJECUCIÓN
# =====================================================

def main():
    today = datetime.now(
        TIMEZONE
    ).date()

    logging.info(
        "Actualizando EPG Disney Channel..."
    )

    logging.info(
        "Fecha de hoy: %s",
        today
    )

    logging.info(
        "Se buscarán hoy y los próximos 7 días."
    )

    # Descargar los 8 días.
    # Si falta alguna fecha, el XML no se modifica.
    all_programs = fetch_next_eight_days(
        today
    )

    # Actualizar el XML existente.
    update_xml(
        all_programs,
        today
    )


if __name__ == "__main__":
    main()
