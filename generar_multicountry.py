
import re
import time
import requests
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from datetime import datetime, timedelta, date
from pathlib import Path
from zoneinfo import ZoneInfo

# ==========================================================
# CONFIGURACION
# ==========================================================

BASE = "https://mi.tv"
PAIS = "co"
CANAL_URI = "disney-multicountry"
URL_CANAL = f"{BASE}/{PAIS}/canales/{CANAL_URI}"

CANAL_ID_ANTERIOR = "DCLA.multicountry"
CANAL_ID = "DisneyChannelLatinAmerica.ar@Panregional"
CANAL_NOMBRE = "DisneyChannel Multicountry"

LOGO = (
    "https://commons.wikimedia.org/wiki/"
    "Special:FilePath/2025_Disney_Channel_logo.svg?width=512"
)

ZONA_HORARIA = ZoneInfo("America/Guayaquil")
OFFSET = -300
ARCHIVO_XML = Path("disney_multicountry.xml")

FECHA_REFERENCIA = date(2026, 12, 1)
DIAS_BUSQUEDA = 20

TIMEOUT = 35
INTENTOS = 4
ESPERA = 2

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.9",
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
    "Referer": URL_CANAL,
}

SESION = requests.Session()
SESION.headers.update(HEADERS)


# ==========================================================
# FUNCIONES GENERALES
# ==========================================================

def limpiar(texto):
    if not texto:
        return ""
    return re.sub(r"\s+", " ", texto.replace("\xa0", " ")).strip()


def formato_xml(fecha):
    return fecha.strftime("%Y%m%d%H%M%S %z")


def inicio_del_mes(fecha):
    return date(fecha.year, fecha.month, 1)


def convertir_fecha_xml(texto):
    try:
        return datetime.strptime(
            texto[:14], "%Y%m%d%H%M%S"
        ).replace(tzinfo=ZONA_HORARIA)
    except (ValueError, TypeError):
        return None


# ==========================================================
# CONSULTAR MI.TV
# ==========================================================

def obtener_html_mitv(fecha):
    fecha_texto = fecha.strftime("%Y-%m-%d")

    url = (
        f"{BASE}/{PAIS}/async/channel/"
        f"{CANAL_URI}/{fecha_texto}/{OFFSET}"
    )

    print(f"\nConsultando Mi.tv: {fecha_texto}")
    print("URL:", url)

    for intento in range(1, INTENTOS + 1):
        try:
            respuesta = SESION.get(url, timeout=TIMEOUT)

            if respuesta.status_code == 404:
                print("Mi.tv todavía no tiene esa fecha (404).")
                return None, "sin_datos"

            respuesta.raise_for_status()

            if not respuesta.text.strip():
                raise ValueError("Mi.tv devolvió una respuesta vacía.")

            return respuesta.text, "correcto"

        except requests.RequestException as error:
            print(
                f"Error de Mi.tv, intento "
                f"{intento}/{INTENTOS}: {error}"
            )

        except Exception as error:
            print(
                f"Error al consultar Mi.tv, intento "
                f"{intento}/{INTENTOS}: {error}"
            )

        if intento < INTENTOS:
            time.sleep(ESPERA)

    return None, "error"


# ==========================================================
# EXTRAER PROGRAMACION DE MI.TV
# ==========================================================

def extraer_programas_mitv(html, fecha_base):
    soup = BeautifulSoup(html, "html.parser")
    lista = soup.select_one("ul.broadcasts")

    if lista is None:
        print("No se encontró ul.broadcasts en Mi.tv.")
        return [], "error"

    elementos = lista.find_all("li", recursive=False)

    programas = []
    dia_actual = fecha_base
    ultima_hora = None

    for elemento in elementos:

        if "native" in elemento.get("class", []):
            continue

        enlace = elemento.select_one("a.program-link")

        if enlace is None:
            continue

        hora_elemento = enlace.select_one(".time")
        titulo_elemento = enlace.select_one("h2")

        if hora_elemento is None or titulo_elemento is None:
            continue

        hora_texto = limpiar(
            hora_elemento.get_text(" ", strip=True)
        )

        coincidencia = re.search(
            r"(\d{1,2}):(\d{2})", hora_texto
        )

        if not coincidencia:
            continue

        hora = int(coincidencia.group(1))
        minuto = int(coincidencia.group(2))

        if hora > 23 or minuto > 59:
            continue

        minutos_del_dia = hora * 60 + minuto

        if (
            ultima_hora is not None
            and minutos_del_dia < ultima_hora
        ):
            dia_actual += timedelta(days=1)

        ultima_hora = minutos_del_dia

        inicio = datetime(
            dia_actual.year,
            dia_actual.month,
            dia_actual.day,
            hora,
            minuto,
            tzinfo=ZONA_HORARIA,
        )

        titulo = limpiar(
            titulo_elemento.get_text(" ", strip=True)
        )

        if not titulo:
            continue

        subtitulo_elemento = enlace.select_one(".sub-title")

        subtitulo = (
            limpiar(subtitulo_elemento.get_text(" ", strip=True))
            if subtitulo_elemento else ""
        )

        sinopsis_elemento = enlace.select_one(".synopsis")

        sinopsis = (
            limpiar(sinopsis_elemento.get_text(" ", strip=True))
            if sinopsis_elemento else ""
        )

        temporada = ""
        episodio = ""
        titulo_episodio = ""

        patron = re.search(
            r"temporada\s+(\d+)\s+episodio\s+(\d+)"
            r"(?:\s*[-–—]\s*(.*))?",
            subtitulo,
            re.IGNORECASE,
        )

        if patron:
            temporada = patron.group(1)
            episodio = patron.group(2)
            titulo_episodio = limpiar(
                patron.group(3) or ""
            )

        else:
            patron_episodio = re.search(
                r"\bepisodio\s+(\d+)\b",
                subtitulo,
                re.IGNORECASE,
            )

            if patron_episodio:
                episodio = patron_episodio.group(1)

        programas.append({
            "inicio": inicio,
            "titulo": titulo,
            "subtitulo": subtitulo,
            "sinopsis": sinopsis,
            "temporada": temporada,
            "episodio": episodio,
            "titulo_episodio": titulo_episodio,
            "fecha_consulta": fecha_base,
        })

    if not programas:
        print(
            "La página respondió, pero no se encontraron "
            "programas válidos."
        )
        return [], "error"

    programas.sort(key=lambda p: p["inicio"])

    print("Programas extraídos:", len(programas))

    for programa in programas[:8]:
        print(
            " ",
            programa["inicio"].strftime("%Y-%m-%d %H:%M"),
            "-",
            programa["titulo"],
        )

    return programas, "correcto"


# ==========================================================
# XML: CREAR Y PREPARAR CANAL
# ==========================================================

def crear_xml_vacio():
    tv = ET.Element("tv", {
        "generator-info-name": "Disney Multicountry EPG",
        "generator-info-url": URL_CANAL,
    })

    canal = ET.SubElement(
        tv, "channel", {"id": CANAL_ID}
    )

    ET.SubElement(
        canal, "display-name", {"lang": "es"}
    ).text = CANAL_NOMBRE

    ET.SubElement(
        canal, "icon", {"src": LOGO}
    )

    return tv


def preparar_canal(tv):
    canal_correcto = None

    for canal in list(tv.findall("channel")):

        if canal.get("id") in (
            CANAL_ID,
            CANAL_ID_ANTERIOR
        ):

            if canal_correcto is None:
                canal_correcto = canal
            else:
                tv.remove(canal)

    if canal_correcto is None:
        canal_correcto = ET.SubElement(
            tv, "channel", {"id": CANAL_ID}
        )

    canal_correcto.set("id", CANAL_ID)

    for hijo in list(canal_correcto):
        canal_correcto.remove(hijo)

    ET.SubElement(
        canal_correcto, "display-name", {"lang": "es"}
    ).text = CANAL_NOMBRE

    ET.SubElement(
        canal_correcto, "icon", {"src": LOGO}
    )

    for programa in tv.findall("programme"):

        if programa.get("channel") in (
            CANAL_ID,
            CANAL_ID_ANTERIOR
        ):
            programa.set("channel", CANAL_ID)


def cargar_xml():
    if not ARCHIVO_XML.exists():
        print("No existe XML anterior. Se creará uno nuevo.")
        return crear_xml_vacio()

    try:
        tv = ET.parse(ARCHIVO_XML).getroot()

        if tv.tag != "tv":
            raise ValueError("La raíz del XML no es <tv>.")

        preparar_canal(tv)
        return tv

    except Exception as error:
        raise RuntimeError(
            "No se pudo leer el XML anterior. Se detiene "
            "el proceso para proteger los datos existentes."
        ) from error


# ==========================================================
# LEER PROGRAMAS EXISTENTES
# ==========================================================

def leer_programas_existentes(tv):
    existentes = []

    for elemento in tv.findall("programme"):

        if elemento.get("channel") != CANAL_ID:
            continue

        inicio = convertir_fecha_xml(
            elemento.get("start", "")
        )

        if inicio is None:
            continue

        desc = elemento.findtext("desc", default="")

        temporada = ""
        episodio = ""
        titulo_episodio = ""

        patron = re.search(
            r"Temporada\s+(\d+)\s+Episodio\s+(\d+)"
            r"(?:\s*[—-]\s*([^\n]+))?",
            desc,
            re.IGNORECASE,
        )

        if patron:
            temporada = patron.group(1)
            episodio = patron.group(2)
            titulo_episodio = limpiar(
                patron.group(3) or ""
            )

        existentes.append({
            "inicio": inicio,
            "titulo": elemento.findtext(
                "title", default=""
            ),
            "sinopsis": desc,
            "temporada": temporada,
            "episodio": episodio,
            "titulo_episodio": titulo_episodio,
        })

    return existentes


# ==========================================================
# CREAR PROGRAMA XMLTV
# ==========================================================

def crear_elemento_programa(tv, datos, fin):

    programa = ET.SubElement(tv, "programme", {
        "start": formato_xml(datos["inicio"]),
        "stop": formato_xml(fin),
        "channel": CANAL_ID,
    })

    ET.SubElement(
        programa, "title", {"lang": "es"}
    ).text = datos["titulo"]

    partes = []

    temporada = datos.get("temporada", "")
    episodio = datos.get("episodio", "")
    titulo_episodio = datos.get("titulo_episodio", "")
    sinopsis = datos.get("sinopsis", "")

    if temporada and episodio:

        linea = (
            f"Temporada {temporada} "
            f"Episodio {episodio}"
        )

        if titulo_episodio:
            linea += f" — {titulo_episodio}"

        partes.append(linea)

    elif episodio:

        linea = f"Episodio {episodio}"

        if titulo_episodio:
            linea += f" — {titulo_episodio}"

        partes.append(linea)

    if sinopsis:
        partes.append(sinopsis)

    if partes:
        ET.SubElement(
            programa, "desc", {"lang": "es"}
        ).text = "\n".join(partes)

    if temporada and episodio:

        ET.SubElement(
            programa,
            "episode-num",
            {"system": "onscreen"},
        ).text = (
            f"Temporada {temporada} Episodio {episodio}"
        )

    elif episodio:

        ET.SubElement(
            programa,
            "episode-num",
            {"system": "onscreen"},
        ).text = f"Episodio {episodio}"


# ==========================================================
# GUARDAR XML
# ==========================================================

def guardar_xml(tv):
    ET.indent(tv, space="    ")

    temporal = ARCHIVO_XML.with_suffix(
        ARCHIVO_XML.suffix + ".tmp"
    )

    ET.ElementTree(tv).write(
        temporal,
        encoding="utf-8",
        xml_declaration=True,
    )

    temporal.replace(ARCHIVO_XML)

    print("\nXML guardado correctamente:", ARCHIVO_XML)


# ==========================================================
# ACTUALIZAR XML Y LIMPIAR MESES ANTERIORES
# ==========================================================

def actualizar_xml(
    tv,
    programas_por_fecha,
    fecha_inicio,
    fecha_limite,
):

    primer_dia_mes = inicio_del_mes(fecha_inicio)

    eliminados_mes = 0

    # Eliminar programas de meses anteriores.
    for elemento in list(tv.findall("programme")):

        if elemento.get("channel") != CANAL_ID:
            continue

        inicio = convertir_fecha_xml(
            elemento.get("start", "")
        )

        if inicio and inicio.date() < primer_dia_mes:
            tv.remove(elemento)
            eliminados_mes += 1

    # Reemplazar únicamente las fechas consultadas
    # que Mi.tv entregó correctamente.
    fechas_actualizadas = set(programas_por_fecha)

    for elemento in list(tv.findall("programme")):

        if elemento.get("channel") != CANAL_ID:
            continue

        inicio = convertir_fecha_xml(
            elemento.get("start", "")
        )

        if (
            inicio
            and inicio.date() in fechas_actualizadas
        ):
            tv.remove(elemento)

    nuevos = []

    for lista in programas_por_fecha.values():
        nuevos.extend(lista)

    # Evitar horarios duplicados.
    por_inicio = {}

    for programa in sorted(
        nuevos,
        key=lambda p: p["inicio"]
    ):
        por_inicio.setdefault(
            programa["inicio"],
            programa
        )

    nuevos = sorted(
        por_inicio.values(),
        key=lambda p: p["inicio"]
    )

    insertados = 0
    omitidos = 0

    # Calcular el final usando el siguiente horario disponible.
    for indice, programa in enumerate(nuevos):

        inicio = programa["inicio"]

        if not (
            fecha_inicio <= inicio.date() < fecha_limite
        ):
            continue

        fin = None

        if indice + 1 < len(nuevos):

            siguiente = nuevos[indice + 1]["inicio"]

            if siguiente > inicio:
                fin = siguiente

        if fin is None:
            fin = inicio + timedelta(minutes=30)

        if fin <= inicio:
            omitidos += 1
            continue

        crear_elemento_programa(
            tv, programa, fin
        )

        insertados += 1

    # Ordenar todos los programas cronológicamente.
    elementos = list(tv.findall("programme"))

    elementos.sort(
        key=lambda e: e.get("start", "")
    )

    for elemento in elementos:
        tv.remove(elemento)

    for elemento in elementos:
        tv.append(elemento)

    return insertados, omitidos, eliminados_mes


# ==========================================================
# PROCESO PRINCIPAL
# ==========================================================

def main():

    ahora = datetime.now(ZONA_HORARIA)
    hoy = ahora.date()

    primer_dia_mes = inicio_del_mes(hoy)

    # Nunca consultar fechas pasadas.
    fecha_inicio = max(
        hoy,
        FECHA_REFERENCIA
    )

    fecha_limite = (
        fecha_inicio + timedelta(days=DIAS_BUSQUEDA)
    )

    # Exactamente 20 fechas de consulta.
    fechas_consulta = [
        fecha_inicio + timedelta(days=i)
        for i in range(DIAS_BUSQUEDA)
    ]

    print("=" * 65)
    print("GENERADOR EPG DISNEY MULTICOUNTRY")
    print("FUENTE UNICA: MI.TV COLOMBIA")
    print("=" * 65)

    print("Canal:", CANAL_NOMBRE)
    print("ID:", CANAL_ID)
    print("URL:", URL_CANAL)
    print("Fecha actual Ecuador:", hoy)
    print("Referencia inicial:", FECHA_REFERENCIA)
    print("Primera fecha consultada:", fecha_inicio)
    print("Última fecha consultada:", fechas_consulta[-1])
    print("Límite de búsquedas:", DIAS_BUSQUEDA, "fechas")
    print("Zona horaria: America/Guayaquil (UTC-5)")
    print("XML:", ARCHIVO_XML)

    tv = cargar_xml()

    programas_por_fecha = {}

    dias_correctos = 0
    dias_sin_datos = 0
    dias_con_error = 0

    # Consultar las 20 fechas aunque haya respuestas 404.
    for fecha in fechas_consulta:

        html, estado = obtener_html_mitv(fecha)

        if estado == "sin_datos":

            dias_sin_datos += 1

            print(
                "Se continuará con la siguiente fecha."
            )

            time.sleep(0.4)
            continue

        if estado != "correcto":

            dias_con_error += 1

            print(
                "Error de consulta. Se conserva "
                "el XML anterior para ese día."
            )

            time.sleep(0.4)
            continue

        programas, estado_extraccion = (
            extraer_programas_mitv(html, fecha)
        )

        if estado_extraccion != "correcto":

            dias_con_error += 1

            print(
                "No se pudo interpretar el día. "
                "Se conservan los datos anteriores."
            )

            time.sleep(0.4)
            continue

        programas_por_fecha[fecha] = programas
        dias_correctos += 1

        print(
            f"Fecha preparada para actualizar: "
            f"{fecha} ({len(programas)} programas)"
        )

        time.sleep(0.5)

    # Si ninguna fecha fue válida, no modificar el XML.
    if not programas_por_fecha:

        print(
            "\nNo hubo fechas con programación válida."
        )

        print(
            "El XML anterior permanece sin cambios."
        )

    else:

        insertados, omitidos, eliminados_mes = (
            actualizar_xml(
                tv,
                programas_por_fecha,
                fecha_inicio,
                fecha_limite,
            )
        )

        guardar_xml(tv)

        print(
            "\nRegistros eliminados de meses anteriores:",
            eliminados_mes,
        )

        print(
            "Programas insertados/actualizados:",
            insertados,
        )

        print(
            "Programas omitidos:",
            omitidos,
        )

    print("\n" + "=" * 65)
    print("RESUMEN FINAL")
    print("=" * 65)

    print("Fechas consultadas:", DIAS_BUSQUEDA)
    print("Días con programación válida:", dias_correctos)

    print(
        "Días todavía no disponibles en Mi.tv:",
        dias_sin_datos,
    )

    print("Días con errores:", dias_con_error)

    print(
        "Fechas pasadas: no se consultaron y se "
        "conservaron dentro del mes actual."
    )

    print(
        "Meses anteriores al actual: eliminados del XML."
    )

    print("Proceso finalizado.")


if __name__ == "__main__":
    main()
