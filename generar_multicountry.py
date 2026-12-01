
import re
import time
import requests
import unicodedata
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from datetime import datetime, timedelta, date
from pathlib import Path
from zoneinfo import ZoneInfo
from difflib import SequenceMatcher


# ==========================================================
# CONFIGURACIÓN
# ==========================================================

PAIS = "co"

CANAL_ID = "DCLA.multicountry"
CANAL_NOMBRE = "Disney Channel Multicountry"

URL_BASE = "https://mi.tv/co/async/channel/disney-multicountry"

LOGO = (
    "https://upload.wikimedia.org/wikipedia/commons/"
    "3/38/Disney_channel_2019.png"
)

ZONA_HORARIA = ZoneInfo("America/Guayaquil")
OFFSET = "-0500"

FECHA_INICIAL = date(2026, 11, 25)
MAX_DIAS = 7

ARCHIVO_XML = Path("disney_multicountry.xml")

TIMEOUT = 30
INTENTOS = 4
ESPERA = 2

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
    "Referer": "https://mi.tv/co/",
}

SESION = requests.Session()
SESION.headers.update(HEADERS)

CACHE_TVMAZE = {}


# ==========================================================
# FUNCIONES GENERALES
# ==========================================================

def limpiar(texto):
    if not texto:
        return ""

    return re.sub(
        r"\s+",
        " ",
        texto.replace("\xa0", " ")
    ).strip()


def normalizar(texto):
    texto = limpiar(texto).lower()

    texto = unicodedata.normalize(
        "NFD",
        texto
    )

    texto = "".join(
        caracter
        for caracter in texto
        if unicodedata.category(caracter) != "Mn"
    )

    return re.sub(r"[^a-z0-9 ]", "", texto)


def similitud(a, b):
    return SequenceMatcher(
        None,
        normalizar(a),
        normalizar(b)
    ).ratio()


def formato_xml(fecha):
    return fecha.strftime("%Y%m%d%H%M%S") + " " + OFFSET


# ==========================================================
# CONSULTAR MI.TV
# ==========================================================

def obtener_html(fecha):
    fecha_texto = fecha.strftime("%Y-%m-%d")

    url = (
        f"{URL_BASE}/"
        f"{fecha_texto}/"
        f"-300"
    )

    print("\nConsultando Mi.tv:", fecha_texto)
    print("URL:", url)

    for intento in range(1, INTENTOS + 1):
        try:
            respuesta = SESION.get(
                url,
                timeout=TIMEOUT
            )

            if respuesta.status_code == 404:
                print("Mi.tv respondió 404.")
                return None, "sin_datos"

            respuesta.raise_for_status()

            if not respuesta.text.strip():
                raise ValueError("Mi.tv devolvió una respuesta vacía.")

            return respuesta.text, "correcto"

        except requests.exceptions.HTTPError as error:
            codigo = (
                error.response.status_code
                if error.response is not None
                else None
            )

            if codigo == 404:
                return None, "sin_datos"

            print(
                f"Error HTTP en intento {intento}:",
                error
            )

        except Exception as error:
            print(
                f"Error en intento {intento}:",
                error
            )

        if intento < INTENTOS:
            time.sleep(ESPERA)

    return None, "error"


# ==========================================================
# EXTRAER HORARIOS
# ==========================================================

def buscar_hora(elemento):
    selectores = [
        ".time",
        "time",
        "[class*='time']",
        "[class*='hour']"
    ]

    patron = (
        r"(?<!\d)(\d{1,2}):(\d{2})"
        r"\s*(am|pm)?"
    )

    for selector in selectores:
        encontrado = elemento.select_one(selector)

        if encontrado:
            texto = limpiar(
                encontrado.get_text(" ", strip=True)
            )

            coincidencia = re.search(
                patron,
                texto,
                flags=re.IGNORECASE
            )

            if coincidencia:
                return coincidencia.group(0).strip()

            atributo = encontrado.get("datetime", "")

            coincidencia = re.search(
                patron,
                atributo,
                flags=re.IGNORECASE
            )

            if coincidencia:
                return coincidencia.group(0).strip()

    texto_completo = elemento.get_text(
        " ",
        strip=True
    )

    coincidencia = re.search(
        patron,
        texto_completo,
        flags=re.IGNORECASE
    )

    if coincidencia:
        return coincidencia.group(0).strip()

    return ""


def convertir_hora(hora_texto):
    coincidencia = re.search(
        r"(?<!\d)(\d{1,2}):(\d{2})\s*(am|pm)?",
        hora_texto,
        flags=re.IGNORECASE
    )

    if not coincidencia:
        return None

    hora = int(coincidencia.group(1))
    minuto = int(coincidencia.group(2))
    periodo = (coincidencia.group(3) or "").lower()

    if minuto > 59:
        return None

    if periodo:
        if hora < 1 or hora > 12:
            return None

        if periodo == "am":
            if hora == 12:
                hora = 0

        elif periodo == "pm":
            if hora != 12:
                hora += 12

    elif hora > 23:
        return None

    return hora, minuto


# ==========================================================
# EXTRAER TÍTULOS Y SINOPSIS
# ==========================================================

def buscar_titulo(elemento):
    selectores = [
        "h2",
        "h3",
        ".title",
        "[class*='title']"
    ]

    for selector in selectores:
        encontrado = elemento.select_one(selector)

        if encontrado:
            texto = limpiar(
                encontrado.get_text(" ", strip=True)
            )

            if texto:
                return texto

    return ""


def buscar_subtitulo(elemento):
    selectores = [
        ".sub-title",
        ".subtitle",
        "[class*='sub-title']",
        "[class*='subtitle']"
    ]

    for selector in selectores:
        encontrado = elemento.select_one(selector)

        if encontrado:
            texto = limpiar(
                encontrado.get_text(" ", strip=True)
            )

            if texto:
                return texto

    return ""


def buscar_sinopsis(elemento):
    selectores = [
        ".synopsis",
        ".description",
        ".summary",
        "[class*='synopsis']",
        "[class*='description']"
    ]

    for selector in selectores:
        encontrado = elemento.select_one(selector)

        if encontrado:
            texto = limpiar(
                encontrado.get_text(" ", strip=True)
            )

            if texto:
                return texto

    return ""


# ==========================================================
# INFORMACIÓN DE EPISODIOS
# ==========================================================

def extraer_datos_episodio(subtitulo):
    temporada = ""
    episodio = ""
    nombre_episodio = ""

    if not subtitulo:
        return temporada, episodio, nombre_episodio

    patron = re.search(
        r"Temporada\s*(\d+)\s*"
        r"Episodio\s*(\d+)"
        r"(?:\s*[-–:]\s*(.*))?",
        subtitulo,
        flags=re.IGNORECASE
    )

    if patron:
        temporada = patron.group(1)
        episodio = patron.group(2)
        nombre_episodio = limpiar(
            patron.group(3) or ""
        )

    return temporada, episodio, nombre_episodio


# ==========================================================
# TVMAZE: CORRECCIÓN SEGURA DE EPISODIOS
# ==========================================================

def buscar_episodios_tvmaze(serie):
    clave = normalizar(serie)

    if clave in CACHE_TVMAZE:
        return CACHE_TVMAZE[clave]

    episodios = []

    try:
        respuesta = SESION.get(
            "https://api.tvmaze.com/search/shows",
            params={"q": serie},
            timeout=TIMEOUT
        )

        respuesta.raise_for_status()

        resultados = respuesta.json()

        if resultados:
            mejor = resultados[0]
            show_id = mejor["show"]["id"]

            respuesta_ep = SESION.get(
                f"https://api.tvmaze.com/shows/{show_id}/episodes",
                timeout=TIMEOUT
            )

            respuesta_ep.raise_for_status()

            episodios = respuesta_ep.json()

    except Exception as error:
        print(
            "TVMaze no disponible para",
            serie,
            ":",
            error
        )

    CACHE_TVMAZE[clave] = episodios

    return episodios


def corregir_episodio_tvmaze(
    serie,
    temporada,
    episodio,
    nombre_episodio
):
    if not serie or not nombre_episodio:
        return temporada, episodio, nombre_episodio

    episodios = buscar_episodios_tvmaze(serie)

    if not episodios:
        return temporada, episodio, nombre_episodio

    mejor = None
    mejor_puntuacion = 0

    for item in episodios:
        nombre_tvmaze = item.get("name", "")

        puntuacion = similitud(
            nombre_episodio,
            nombre_tvmaze
        )

        if puntuacion > mejor_puntuacion:
            mejor_puntuacion = puntuacion
            mejor = item

    # Solo corregir cuando el nombre coincide casi exactamente.
    if mejor and mejor_puntuacion >= 0.94:
        temporada_nueva = str(
            mejor.get("season", temporada)
        )

        episodio_nuevo = str(
            mejor.get("number", episodio)
        )

        nombre_nuevo = limpiar(
            mejor.get("name", nombre_episodio)
        )

        return (
            temporada_nueva,
            episodio_nuevo,
            nombre_nuevo
        )

    return temporada, episodio, nombre_episodio


# ==========================================================
# EXTRAER PROGRAMACIÓN DE UN DÍA
# ==========================================================

def extraer_programas(html, fecha):
    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    contenedor = soup.select_one("ul.broadcasts")

    if not contenedor:
        print("No se encontró ul.broadcasts.")
        return [], "error"

    elementos = contenedor.find_all(
        "li",
        recursive=False
    )

    print("Contenedores broadcasts: 1")
    print("Elementos LI encontrados:", len(elementos))

    if not elementos:
        print("La página contiene programación vacía.")
        return [], "sin_datos"

    programas = []

    fecha_actual = datetime(
        fecha.year,
        fecha.month,
        fecha.day,
        tzinfo=ZONA_HORARIA
    )

    ultima_hora = None

    for elemento in elementos:

        if "native" in elemento.get("class", []):
            continue

        hora_texto = buscar_hora(elemento)

        if not hora_texto:
            continue

        resultado_hora = convertir_hora(hora_texto)

        if resultado_hora is None:
            continue

        hora, minuto = resultado_hora

        # Detectar el cambio de día cuando el horario
        # vuelve a comenzar después de medianoche.
        minutos_actuales = hora * 60 + minuto

        if (
            ultima_hora is not None
            and minutos_actuales < ultima_hora
            and ultima_hora - minutos_actuales > 600
        ):
            fecha_actual += timedelta(days=1)

        ultima_hora = minutos_actuales

        inicio = fecha_actual.replace(
            hour=hora,
            minute=minuto,
            second=0,
            microsecond=0
        )

        titulo = buscar_titulo(elemento)

        if not titulo:
            continue

        subtitulo = buscar_subtitulo(elemento)
        sinopsis = buscar_sinopsis(elemento)

        temporada, episodio, nombre_episodio = (
            extraer_datos_episodio(subtitulo)
        )

        # Obtener el nombre de la serie y corregir
        # los datos solo si TVMaze encuentra una coincidencia segura.
        if temporada and episodio and nombre_episodio:
            (
                temporada,
                episodio,
                nombre_episodio
            ) = corregir_episodio_tvmaze(
                titulo,
                temporada,
                episodio,
                nombre_episodio
            )

        if temporada and episodio and nombre_episodio:
            titulo_completo = (
                f"{titulo} Temporada {temporada} "
                f"Episodio {episodio} - {nombre_episodio}"
            )

        elif temporada and episodio:
            titulo_completo = (
                f"{titulo} Temporada {temporada} "
                f"Episodio {episodio}"
            )

        else:
            titulo_completo = titulo

        programas.append({
            "inicio": inicio,
            "titulo": limpiar(titulo_completo),
            "sinopsis": sinopsis
        })

    print("Elementos con horario:", len(programas))

    if not programas:
        print(
            "No se pudieron interpretar los horarios. "
            "Se conservará la programación anterior."
        )

        return [], "error"

    programas.sort(
        key=lambda programa: programa["inicio"]
    )

    print("Programas extraídos:", len(programas))

    return programas, "correcto"


# ==========================================================
# CREAR ESTRUCTURA XMLTV
# ==========================================================

def crear_xml_vacio():
    tv = ET.Element(
        "tv",
        {
            "generator-info-name": "Disney Multicountry EPG",
            "generator-info-url": "https://mi.tv/co/"
        }
    )

    canal = ET.SubElement(
        tv,
        "channel",
        {"id": CANAL_ID}
    )

    ET.SubElement(
        canal,
        "display-name"
    ).text = CANAL_NOMBRE

    ET.SubElement(
        canal,
        "icon",
        {"src": LOGO}
    )

    return tv


def cargar_xml():
    if not ARCHIVO_XML.exists():
        print("No existe XML anterior. Se creará uno nuevo.")
        return crear_xml_vacio()

    try:
        tree = ET.parse(ARCHIVO_XML)
        tv = tree.getroot()

        # Asegurar que el canal exista.
        canal = tv.find(
            f"./channel[@id='{CANAL_ID}']"
        )

        if canal is None:
            canal = ET.SubElement(
                tv,
                "channel",
                {"id": CANAL_ID}
            )

            ET.SubElement(
                canal,
                "display-name"
            ).text = CANAL_NOMBRE

            ET.SubElement(
                canal,
                "icon",
                {"src": LOGO}
            )

        return tv

    except Exception as error:
        print("Error leyendo XML anterior:", error)
        print("Se creará una estructura XML nueva.")

        return crear_xml_vacio()


# ==========================================================
# GUARDAR PROGRAMAS EN XMLTV
# ==========================================================

def crear_elemento_programa(
    tv,
    inicio,
    fin,
    titulo,
    sinopsis
):
    programa = ET.SubElement(
        tv,
        "programme",
        {
            "start": formato_xml(inicio),
            "stop": formato_xml(fin),
            "channel": CANAL_ID
        }
    )

    ET.SubElement(
        programa,
        "title",
        {"lang": "es"}
    ).text = titulo

    if sinopsis:
        ET.SubElement(
            programa,
            "desc",
            {"lang": "es"}
        ).text = sinopsis


def fecha_programa(elemento):
    inicio = elemento.get("start", "")

    try:
        return datetime.strptime(
            inicio[:8],
            "%Y%m%d"
        ).date()

    except Exception:
        return None


def actualizar_xml(tv, programas_por_fecha):
    fechas_actualizadas = set(
        programas_por_fecha.keys()
    )

    # Eliminar solamente los programas de fechas
    # que se extrajeron correctamente.
    for programa in list(
        tv.findall("programme")
    ):
        fecha = fecha_programa(programa)

        if fecha in fechas_actualizadas:
            tv.remove(programa)

    # Reunir los programas nuevos y los anteriores.
    programas_nuevos = []

    for fecha, programas in programas_por_fecha.items():
        programas_nuevos.extend(programas)

    programas_nuevos.sort(
        key=lambda programa: programa["inicio"]
    )

    # Para calcular el último stop de cada día,
    # se utiliza el siguiente programa disponible.
    programas_existentes = []

    for elemento in tv.findall("programme"):
        try:
            inicio = datetime.strptime(
                elemento.get("start")[:14],
                "%Y%m%d%H%M%S"
            ).replace(tzinfo=ZONA_HORARIA)

            titulo = elemento.findtext("title", default="")
            sinopsis = elemento.findtext("desc", default="")

            programas_existentes.append({
                "inicio": inicio,
                "titulo": titulo,
                "sinopsis": sinopsis
            })

        except Exception:
            continue

    todos = programas_existentes + programas_nuevos

    todos.sort(
        key=lambda programa: programa["inicio"]
    )

    # Crear un índice con los inicios de programación.
    inicios = [
        programa["inicio"]
        for programa in todos
    ]

    for programa in programas_nuevos:
        inicio = programa["inicio"]

        posicion = inicios.index(inicio)

        if posicion + 1 < len(inicios):
            fin = inicios[posicion + 1]

        else:
            # Si no existe un siguiente programa,
            # se asigna una duración provisional de una hora.
            fin = inicio + timedelta(hours=1)

        if fin <= inicio:
            fin = inicio + timedelta(hours=1)

        crear_elemento_programa(
            tv,
            inicio,
            fin,
            programa["titulo"],
            programa["sinopsis"]
        )

    # Ordenar todos los programas por fecha y hora.
    programas_xml = list(
        tv.findall("programme")
    )

    programas_xml.sort(
        key=lambda elemento: elemento.get("start", "")
    )

    for elemento in programas_xml:
        tv.remove(elemento)

    for elemento in programas_xml:
        tv.append(elemento)


# ==========================================================
# GUARDAR XML
# ==========================================================

def guardar_xml(tv):
    ET.indent(
        tv,
        space="    "
    )

    arbol = ET.ElementTree(tv)

    arbol.write(
        ARCHIVO_XML,
        encoding="utf-8",
        xml_declaration=True
    )

    print("\nXML guardado correctamente:")
    print(ARCHIVO_XML)


# ==========================================================
# PROCESO PRINCIPAL
# ==========================================================

def main():
    print("=" * 60)
    print("GENERADOR EPG DISNEY MULTICOUNTRY - MI.TV")
    print("=" * 60)

    print("Canal:", CANAL_NOMBRE)
    print("País:", PAIS)
    print("Fecha inicial:", FECHA_INICIAL)
    print("Máximo de días:", MAX_DIAS)
    print("Zona horaria: Ecuador UTC-5")
    print("XML:", ARCHIVO_XML)

    tv = cargar_xml()

    programas_por_fecha = {}

    dias_correctos = 0
    dias_sin_datos = 0
    dias_con_error = 0

    # Consultar como máximo siete días.
    for numero_dia in range(MAX_DIAS):
        fecha = FECHA_INICIAL + timedelta(
            days=numero_dia
        )

        html, estado = obtener_html(fecha)

        if estado == "sin_datos":
            print(
                "No hay más programación disponible "
                "desde:",
                fecha
            )

            dias_sin_datos += 1
            break

        if estado == "error":
            print(
                "No se pudo consultar:",
                fecha
            )

            dias_con_error += 1
            continue

        programas, estado_extraccion = extraer_programas(
            html,
            fecha
        )

        if estado_extraccion == "correcto":
            programas_por_fecha[fecha] = programas
            dias_correctos += 1

        elif estado_extraccion == "sin_datos":
            print(
                "Día sin programación:",
                fecha
            )

            dias_sin_datos += 1
            break

        else:
            print(
                "Error al extraer el día:",
                fecha
            )

            dias_con_error += 1

        time.sleep(1)

    # Actualizar únicamente los días que se extrajeron
    # correctamente. Los días con error permanecen intactos.
    if programas_por_fecha:
        actualizar_xml(
            tv,
            programas_por_fecha
        )

    guardar_xml(tv)

    total_programas = sum(
        len(programas)
        for programas in programas_por_fecha.values()
    )

    print("\n" + "=" * 60)
    print("RESUMEN DE ACTUALIZACIÓN")
    print("=" * 60)

    print("Días actualizados:", dias_correctos)
    print("Días sin programación:", dias_sin_datos)
    print("Días con errores:", dias_con_error)
    print("Programas nuevos:", total_programas)

    print("\nProceso finalizado.")


if __name__ == "__main__":
    main()
