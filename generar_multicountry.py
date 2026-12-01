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

CANAL_ID_ANTERIOR = "DCLA.multicountry"
CANAL_ID = "DisneyChannelLatinAmerica.ar@Panregional"

CANAL_NOMBRE = "DisneyChannel Multicountry"

# GatoTV: fuente principal de programación y horarios
URL_GATOTV = (
    "https://www.gatotv.com/canal/"
    "disney_channel_ecuador"
)

# Mi.tv: fuente complementaria de episodios y sinopsis
URL_MITV = (
    "https://mi.tv/co/async/channel/"
    "disney-multicountry"
)

LOGO = (
    "https://commons.wikimedia.org/wiki/"
    "Special:FilePath/2025_Disney_Channel_logo.svg?width=512"
)

ZONA_HORARIA = ZoneInfo("America/Guayaquil")
OFFSET = "-0500"

FECHA_INICIAL = date(2026, 11, 25)
MAX_DIAS = 7

ARCHIVO_XML = Path("disney_multicountry.xml")

TIMEOUT = 30
INTENTOS = 4
ESPERA = 2

# Similitud mínima entre los nombres de los programas
SIMILITUD_MINIMA = 0.70

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,"
        "application/json,*/*"
    ),
    "Referer": "https://www.gatotv.com/",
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

    return re.sub(
        r"[^a-z0-9 ]",
        "",
        texto
    ).strip()


def similitud(a, b):
    a_normalizado = normalizar(a)
    b_normalizado = normalizar(b)

    if not a_normalizado or not b_normalizado:
        return 0.0

    if a_normalizado == b_normalizado:
        return 1.0

    puntuacion_normal = SequenceMatcher(
        None,
        a_normalizado,
        b_normalizado
    ).ratio()

    palabras_a = set(a_normalizado.split())
    palabras_b = set(b_normalizado.split())

    if palabras_a and palabras_b:
        interseccion = len(palabras_a & palabras_b)
        union = len(palabras_a | palabras_b)

        puntuacion_palabras = (
            interseccion / union if union else 0
        )
    else:
        puntuacion_palabras = 0

    if (
        len(a_normalizado) >= 4
        and a_normalizado in b_normalizado
    ):
        puntuacion_contenido = 0.90

    elif (
        len(b_normalizado) >= 4
        and b_normalizado in a_normalizado
    ):
        puntuacion_contenido = 0.90

    else:
        puntuacion_contenido = 0

    return max(
        puntuacion_normal,
        puntuacion_palabras,
        puntuacion_contenido
    )


def formato_xml(fecha):
    return fecha.strftime("%Y%m%d%H%M%S") + " " + OFFSET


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
        if not 1 <= hora <= 12:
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


def obtener_horas(texto):
    patron = (
        r"(?<!\d)(\d{1,2}):(\d{2})"
        r"\s*(am|pm)?"
    )

    coincidencias = re.findall(
        patron,
        texto,
        flags=re.IGNORECASE
    )

    resultado = []

    for hora, minuto, periodo in coincidencias:
        texto_hora = f"{hora}:{minuto} {periodo}"
        convertido = convertir_hora(texto_hora)

        if convertido is not None:
            resultado.append(convertido)

    return resultado


def datetime_hora(fecha, hora, minuto):
    return datetime(
        fecha.year,
        fecha.month,
        fecha.day,
        hora,
        minuto,
        tzinfo=ZONA_HORARIA
    )


# ==========================================================
# CONSULTAR GATOTV
# ==========================================================

def obtener_html_gatotv(fecha):
    fecha_texto = fecha.strftime("%Y-%m-%d")

    url = f"{URL_GATOTV}/{fecha_texto}"

    print("\nConsultando GatoTV:", fecha_texto)
    print("URL:", url)

    for intento in range(1, INTENTOS + 1):
        try:
            respuesta = SESION.get(
                url,
                timeout=TIMEOUT
            )

            if respuesta.status_code == 404:
                print("GatoTV respondió 404.")
                return None, "sin_datos"

            respuesta.raise_for_status()

            if not respuesta.text.strip():
                raise ValueError(
                    "GatoTV devolvió una página vacía."
                )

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
                f"Error HTTP GatoTV, intento {intento}:",
                error
            )

        except Exception as error:
            print(
                f"Error GatoTV intento {intento}:",
                error
            )

        if intento < INTENTOS:
            time.sleep(ESPERA)

    return None, "error"


# ==========================================================
# CONSULTAR MI.TV
# ==========================================================

def obtener_html_mitv(fecha):
    fecha_texto = fecha.strftime("%Y-%m-%d")

    url = (
        f"{URL_MITV}/"
        f"{fecha_texto}/"
        f"-300"
    )

    print("\nConsultando Mi.tv para metadatos:", fecha_texto)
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
                raise ValueError(
                    "Mi.tv devolvió una respuesta vacía."
                )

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
                f"Error HTTP Mi.tv intento {intento}:",
                error
            )

        except Exception as error:
            print(
                f"Error Mi.tv intento {intento}:",
                error
            )

        if intento < INTENTOS:
            time.sleep(ESPERA)

    return None, "error"


# ==========================================================
# EXTRACCIÓN DE ELEMENTOS DE GATOTV
# ==========================================================

def texto_elemento(elemento):
    return limpiar(
        elemento.get_text(" ", strip=True)
    )


def buscar_nombre_gatotv(elemento, celdas):
    enlaces = elemento.find_all("a")

    for enlace in enlaces:
        texto = texto_elemento(enlace)

        if texto:
            if texto.lower() in (
                "lunes", "martes", "miércoles",
                "jueves", "viernes", "sábado",
                "domingo", "mañana", "tarde", "noche"
            ):
                continue

            return texto

    for selector in (
        "h2", "h3", "h4",
        "[class*='title']",
        "[class*='program']"
    ):
        encontrado = elemento.select_one(selector)

        if encontrado:
            texto = texto_elemento(encontrado)

            if texto:
                return texto

    if len(celdas) >= 3:
        texto = texto_elemento(celdas[2])

        if texto:
            return texto

    texto = texto_elemento(elemento)

    for hora in re.findall(
        r"\d{1,2}:\d{2}\s*(?:am|pm)?",
        texto,
        flags=re.IGNORECASE
    ):
        texto = texto.replace(hora, "", 1)

    return limpiar(texto)


def extraer_filas_gatotv(soup):
    filas = []

    for fila in soup.find_all("tr"):
        celdas = fila.find_all(
            ["td", "th"],
            recursive=False
        )

        if len(celdas) >= 3:
            filas.append(fila)

    if filas:
        return filas

    selectores = [
        "[class*='schedule-row']",
        "[class*='program-row']",
        "[class*='broadcast']",
        "[class*='schedule-item']",
        "[class*='program-item']",
        "[class*='programacion']"
    ]

    encontrados = []

    for selector in selectores:
        encontrados.extend(
            soup.select(selector)
        )

    unicos = []
    vistos = set()

    for elemento in encontrados:
        identidad = id(elemento)

        if identidad not in vistos:
            vistos.add(identidad)
            unicos.append(elemento)

    return unicos


def interpretar_fila_gatotv(elemento, fecha):
    celdas = elemento.find_all(
        ["td", "th"],
        recursive=False
    )

    texto = texto_elemento(elemento)
    horas = []

    for celda in celdas:
        horas_celda = obtener_horas(
            texto_elemento(celda)
        )

        if horas_celda:
            horas.extend(horas_celda)

    if len(horas) < 2:
        horas = obtener_horas(texto)

    if len(horas) < 2:
        return None

    hora_inicio, hora_fin = horas[0], horas[1]

    titulo = limpiar(
        buscar_nombre_gatotv(elemento, celdas)
    )

    if not titulo:
        return None

    inicio = datetime_hora(
        fecha,
        hora_inicio[0],
        hora_inicio[1]
    )

    fin = datetime_hora(
        fecha,
        hora_fin[0],
        hora_fin[1]
    )

    if fin <= inicio:
        fin += timedelta(days=1)

    if len(titulo) > 180:
        return None

    return {
        "inicio": inicio,
        "fin": fin,
        "titulo": titulo,
        "sinopsis": "",
        "fecha_consulta": fecha
    }


# ==========================================================
# EXTRAER PROGRAMACIÓN DE GATOTV
# ==========================================================

def extraer_programas_gatotv(html, fecha):
    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    filas = extraer_filas_gatotv(soup)

    print(
        "Elementos de programación encontrados en GatoTV:",
        len(filas)
    )

    programas = []

    for elemento in filas:
        programa = interpretar_fila_gatotv(
            elemento,
            fecha
        )

        if programa:
            programas.append(programa)

    programas, duplicados = eliminar_duplicados(
        programas
    )

    if duplicados:
        print(
            "Filas duplicadas de GatoTV eliminadas:",
            duplicados
        )

    if not programas:
        print(
            "No se pudieron interpretar los datos de GatoTV."
        )

        return [], "error"

    programas.sort(
        key=lambda programa: programa["inicio"]
    )

    print(
        "Programas de GatoTV extraídos:",
        len(programas)
    )

    for programa in programas[:5]:
        print(
            " ",
            programa["inicio"].strftime("%H:%M"),
            "-",
            programa["fin"].strftime("%H:%M"),
            programa["titulo"]
        )

    return programas, "correcto"


# ==========================================================
# EXTRAER METADATOS DE MI.TV
# ==========================================================

def buscar_hora_mitv(elemento):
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
            texto = texto_elemento(encontrado)

            coincidencia = re.search(
                patron,
                texto,
                flags=re.IGNORECASE
            )

            if coincidencia:
                return coincidencia.group(0).strip()

            atributo = encontrado.get(
                "datetime",
                ""
            )

            coincidencia = re.search(
                patron,
                atributo,
                flags=re.IGNORECASE
            )

            if coincidencia:
                return coincidencia.group(0).strip()

    texto_completo = texto_elemento(elemento)

    coincidencia = re.search(
        patron,
        texto_completo,
        flags=re.IGNORECASE
    )

    if coincidencia:
        return coincidencia.group(0).strip()

    return ""


def buscar_titulo_mitv(elemento):
    selectores = [
        "h2",
        "h3",
        ".title",
        "[class*='title']"
    ]

    for selector in selectores:
        encontrado = elemento.select_one(selector)

        if encontrado:
            texto = texto_elemento(encontrado)

            if texto:
                return texto

    return ""


def buscar_subtitulo_mitv(elemento):
    selectores = [
        ".sub-title",
        ".subtitle",
        "[class*='sub-title']",
        "[class*='subtitle']"
    ]

    for selector in selectores:
        encontrado = elemento.select_one(selector)

        if encontrado:
            texto = texto_elemento(encontrado)

            if texto:
                return texto

    return ""


def buscar_sinopsis_mitv(elemento):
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
            texto = texto_elemento(encontrado)

            if texto:
                return texto

    return ""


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


def construir_descripcion(
    temporada,
    episodio,
    nombre_episodio,
    sinopsis
):
    partes = []

    if temporada and episodio:
        encabezado = (
            f"Temporada {temporada} "
            f"Episodio {episodio}"
        )

        if nombre_episodio:
            encabezado += f" — {nombre_episodio}"

        partes.append(encabezado)

    elif nombre_episodio:
        partes.append(nombre_episodio)

    if sinopsis:
        partes.append(limpiar(sinopsis))

    return "\n".join(partes)


def extraer_metadatos_mitv(html, fecha):
    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    contenedor = soup.select_one(
        "ul.broadcasts"
    )

    if not contenedor:
        print(
            "Mi.tv: no se encontró ul.broadcasts."
        )

        return [], "error"

    elementos = contenedor.find_all(
        "li",
        recursive=False
    )

    metadatos = []

    for elemento in elementos:

        if "native" in elemento.get("class", []):
            continue

        hora_texto = buscar_hora_mitv(elemento)

        convertido = convertir_hora(hora_texto)

        if convertido is None:
            continue

        hora, minuto = convertido

        inicio = datetime_hora(
            fecha,
            hora,
            minuto
        )

        titulo = limpiar(
            buscar_titulo_mitv(elemento)
        )

        if not titulo:
            continue

        subtitulo = buscar_subtitulo_mitv(
            elemento
        )

        sinopsis = buscar_sinopsis_mitv(
            elemento
        )

        temporada, episodio, nombre_episodio = (
            extraer_datos_episodio(subtitulo)
        )

        descripcion = construir_descripcion(
            temporada,
            episodio,
            nombre_episodio,
            sinopsis
        )

        metadatos.append({
            "inicio": inicio,
            "titulo": titulo,
            "descripcion": descripcion
        })

    metadatos.sort(
        key=lambda programa: programa["inicio"]
    )

    print(
        "Metadatos de Mi.tv extraídos:",
        len(metadatos)
    )

    return metadatos, "correcto"


# ==========================================================
# EMPAREJAR GATOTV CON MI.TV
# MISMA SERIE + VENTANA TEMPORAL
# ==========================================================

def enriquecer_programacion(
    programas_gatotv,
    metadatos_mitv
):
    print("\nEmparejando GatoTV con Mi.tv...")
    print("Método: misma serie + ventana temporal.")
    print("Regla especial: si GatoTV comienza en :59, buscar desde :59.")

    usados_mitv = set()
    enriquecidos = 0

    for programa in programas_gatotv:

        mejor_candidato = None
        mejor_indice = None

        mejor_diferencia = float("inf")
        mejor_similitud = 0

        inicio_gatotv = programa["inicio"]

        # Si GatoTV comienza en :59, la búsqueda empieza
        # en ese mismo minuto.
        #
        # Para cualquier otro minuto, empieza desde :00.

        if inicio_gatotv.minute == 59:

            inicio_ventana = inicio_gatotv

        else:

            inicio_ventana = inicio_gatotv.replace(
                minute=0,
                second=0,
                microsecond=0
            )

        # La ventana termina en la siguiente hora.
        # El límite superior se incluye.

        fin_ventana = inicio_ventana.replace(
            minute=0,
            second=0,
            microsecond=0
        ) + timedelta(hours=1)

        print(
            "\n  BUSCANDO:",
            programa["titulo"],
            "| GatoTV:",
            inicio_gatotv.strftime("%H:%M"),
            "| Ventana Mi.tv:",
            inicio_ventana.strftime("%H:%M"),
            "a",
            fin_ventana.strftime("%H:%M")
        )

        for indice, candidato in enumerate(metadatos_mitv):

            if indice in usados_mitv:
                continue

            hora_mitv = candidato["inicio"]

            # Comprobar que Mi.tv esté dentro
            # del intervalo permitido.

            if not (
                inicio_ventana
                <= hora_mitv
                <= fin_ventana
            ):
                continue

            # Comprobar que sea la misma serie.

            puntuacion_nombre = similitud(
                programa["titulo"],
                candidato["titulo"]
            )

            if puntuacion_nombre < SIMILITUD_MINIMA:
                continue

            # Elegir la emisión más cercana al horario
            # exacto de inicio de GatoTV.

            diferencia = abs(
                (
                    inicio_gatotv
                    - hora_mitv
                ).total_seconds()
            ) / 60

            if mejor_candidato is None:

                mejor_candidato = candidato
                mejor_indice = indice
                mejor_diferencia = diferencia
                mejor_similitud = puntuacion_nombre

            elif diferencia < mejor_diferencia:

                mejor_candidato = candidato
                mejor_indice = indice
                mejor_diferencia = diferencia
                mejor_similitud = puntuacion_nombre

            elif (
                diferencia == mejor_diferencia
                and puntuacion_nombre > mejor_similitud
            ):

                mejor_candidato = candidato
                mejor_indice = indice
                mejor_diferencia = diferencia
                mejor_similitud = puntuacion_nombre

        if mejor_candidato:

            descripcion = limpiar(
                mejor_candidato["descripcion"]
            )

            # Solo consumir el candidato cuando tiene
            # información de episodio o sinopsis.

            if descripcion:

                usados_mitv.add(mejor_indice)

                programa["sinopsis"] = descripcion
                enriquecidos += 1

                print(
                    "  COINCIDENCIA:",
                    programa["titulo"],
                    "| Mi.tv:",
                    mejor_candidato["titulo"],
                    "| Hora Mi.tv:",
                    mejor_candidato["inicio"].strftime("%H:%M"),
                    "| Diferencia:",
                    round(mejor_diferencia, 1),
                    "min",
                    "| Similitud:",
                    round(mejor_similitud, 2)
                )

            else:

                print(
                    "  COINCIDE, PERO SIN METADATOS:",
                    programa["titulo"],
                    "| Mi.tv:",
                    mejor_candidato["inicio"].strftime("%H:%M"),
                    "| Se conserva solo el título."
                )

        else:

            print(
                "  SIN COINCIDENCIA EN LA VENTANA:",
                programa["titulo"],
                "| Ventana:",
                inicio_ventana.strftime("%H:%M"),
                "a",
                fin_ventana.strftime("%H:%M"),
                "| Se conserva solo el título."
            )

    print(
        "\nProgramas enriquecidos con Mi.tv:",
        enriquecidos
    )

    return programas_gatotv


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
# ELIMINAR DUPLICADOS POR FECHA Y HORA EXACTAS
# ==========================================================

def eliminar_duplicados(programas):
    unicos = {}
    duplicados = 0

    for programa in programas:

        clave = programa["inicio"]

        if clave not in unicos:
            unicos[clave] = programa
        else:
            duplicados += 1

    resultado = sorted(
        unicos.values(),
        key=lambda programa: programa["inicio"]
    )

    if duplicados:
        print(
            "Duplicados exactos eliminados:",
            duplicados
        )

    return resultado, duplicados


# ==========================================================
# CREAR ESTRUCTURA XMLTV
# ==========================================================

def crear_xml_vacio():
    tv = ET.Element(
        "tv",
        {
            "generator-info-name": "Disney Multicountry EPG",
            "generator-info-url": URL_GATOTV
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


def preparar_canal(tv):
    canales = tv.findall("channel")

    canal_correcto = None

    for canal in canales:

        identificador = canal.get("id", "")

        if identificador in (
            CANAL_ID,
            CANAL_ID_ANTERIOR
        ):
            if canal_correcto is None:
                canal_correcto = canal
            else:
                tv.remove(canal)

    if canal_correcto is None:
        canal_correcto = ET.SubElement(
            tv,
            "channel",
            {"id": CANAL_ID}
        )

    canal_correcto.set("id", CANAL_ID)

    display_name = canal_correcto.find("display-name")

    if display_name is None:
        display_name = ET.SubElement(
            canal_correcto,
            "display-name"
        )

    display_name.text = CANAL_NOMBRE

    icono = canal_correcto.find("icon")

    if icono is None:
        icono = ET.SubElement(
            canal_correcto,
            "icon"
        )

    icono.set("src", LOGO)

    for programa in tv.findall("programme"):

        if programa.get("channel") in (
            CANAL_ID,
            CANAL_ID_ANTERIOR
        ):
            programa.set("channel", CANAL_ID)

    return canal_correcto


def cargar_xml():
    if not ARCHIVO_XML.exists():
        print(
            "No existe XML anterior. "
            "Se creará uno nuevo."
        )

        return crear_xml_vacio()

    try:
        tree = ET.parse(ARCHIVO_XML)
        tv = tree.getroot()

        preparar_canal(tv)

        return tv

    except Exception as error:
        raise RuntimeError(
            "No se pudo leer el XML anterior. "
            "Se detiene el proceso para proteger los datos."
        ) from error


# ==========================================================
# LEER PROGRAMAS EXISTENTES
# ==========================================================

def leer_programas_existentes(
    tv,
    fechas_actualizadas
):
    programas = []

    for elemento in tv.findall("programme"):

        if elemento.get("channel") != CANAL_ID:
            continue

        fecha = fecha_programa(elemento)

        if fecha in fechas_actualizadas:
            continue

        try:
            inicio_texto = elemento.get("start", "")

            inicio = datetime.strptime(
                inicio_texto[:14],
                "%Y%m%d%H%M%S"
            ).replace(
                tzinfo=ZONA_HORARIA
            )

            programas.append({
                "inicio": inicio,
                "titulo": elemento.findtext(
                    "title",
                    default=""
                ),
                "sinopsis": elemento.findtext(
                    "desc",
                    default=""
                )
            })

        except Exception:
            continue

    return programas


# ==========================================================
# CREAR ELEMENTOS XMLTV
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


# ==========================================================
# ACTUALIZAR XML
# ==========================================================

def actualizar_xml(
    tv,
    programas_por_fecha,
    programas_adicionales
):
    fechas_actualizadas = set(
        programas_por_fecha.keys()
    )

    medianoche = datetime(
        FECHA_INICIAL.year,
        FECHA_INICIAL.month,
        FECHA_INICIAL.day,
        tzinfo=ZONA_HORARIA
    )

    limite = medianoche + timedelta(
        days=MAX_DIAS
    )

    print("\nPreparando actualización del XML...")

    programas_nuevos_brutos = []

    for programas in programas_por_fecha.values():
        programas_nuevos_brutos.extend(programas)

    programas_nuevos_brutos.extend(
        programas_adicionales
    )

    todos_nuevos, duplicados = eliminar_duplicados(
        programas_nuevos_brutos
    )

    print(
        "Programas únicos, incluido día adicional:",
        len(todos_nuevos)
    )

    programas_para_insertar = []

    for programa in todos_nuevos:

        inicio = programa["inicio"]

        if not (medianoche <= inicio < limite):
            continue

        if (
            programa.get("fecha_consulta")
            not in fechas_actualizadas
        ):
            continue

        programas_para_insertar.append(programa)

    programas_para_insertar.sort(
        key=lambda programa: programa["inicio"]
    )

    programas_existentes = leer_programas_existentes(
        tv,
        fechas_actualizadas
    )

    inicios_conservados = [
        programa["inicio"]
        for programa in programas_existentes
    ]

    inicios_nuevos = [
        programa["inicio"]
        for programa in todos_nuevos
    ]

    print(
        "Programas anteriores conservados:",
        len(programas_existentes)
    )

    # Retirar únicamente los días actualizados
    for elemento in list(tv.findall("programme")):

        if elemento.get("channel") != CANAL_ID:
            continue

        fecha = fecha_programa(elemento)

        if fecha in fechas_actualizadas:
            tv.remove(elemento)

    insertados = 0
    sin_final = 0

    for programa in programas_para_insertar:

        inicio = programa["inicio"]

        fin_gatotv = programa.get("fin")

        if fin_gatotv and fin_gatotv > inicio:
            fin = fin_gatotv

        else:
            finales_nuevos = [
                fecha
                for fecha in inicios_nuevos
                if fecha > inicio
            ]

            final_nuevo = (
                min(finales_nuevos)
                if finales_nuevos
                else None
            )

            finales_conservados = [
                fecha
                for fecha in inicios_conservados
                if fecha > inicio
            ]

            final_conservado = (
                min(finales_conservados)
                if finales_conservados
                else None
            )

            candidatos = [
                fecha
                for fecha in (
                    final_nuevo,
                    final_conservado
                )
                if fecha is not None
            ]

            if not candidatos:
                sin_final += 1

                print(
                    "Sin horario final válido, se omite:",
                    programa["titulo"],
                    inicio
                )

                continue

            fin = min(candidatos)

        if fin <= inicio:
            sin_final += 1

            print(
                "Horario final inválido, se omite:",
                programa["titulo"]
            )

            continue

        crear_elemento_programa(
            tv,
            inicio,
            fin,
            programa["titulo"],
            programa.get("sinopsis", "")
        )

        insertados += 1

    # Ordenar todos los programas cronológicamente
    programas_xml = list(tv.findall("programme"))

    programas_xml.sort(
        key=lambda elemento: elemento.get("start", "")
    )

    for elemento in programas_xml:
        tv.remove(elemento)

    for elemento in programas_xml:
        tv.append(elemento)

    print("\nActualización XML terminada.")
    print("Programas insertados:", insertados)
    print("Programas omitidos sin horario final:", sin_final)
    print("Duplicados exactos detectados:", duplicados)

    return insertados, sin_final, duplicados


# ==========================================================
# GUARDAR XML DE FORMA SEGURA
# ==========================================================

def guardar_xml(tv):
    ET.indent(
        tv,
        space="    "
    )

    arbol = ET.ElementTree(tv)

    archivo_temporal = ARCHIVO_XML.with_suffix(
        ARCHIVO_XML.suffix + ".tmp"
    )

    arbol.write(
        archivo_temporal,
        encoding="utf-8",
        xml_declaration=True
    )

    archivo_temporal.replace(ARCHIVO_XML)

    print("\nXML guardado correctamente:")
    print(ARCHIVO_XML)


# ==========================================================
# PROCESO PRINCIPAL
# ==========================================================

def main():
    print("=" * 65)
    print("GENERADOR EPG DISNEY MULTICOUNTRY")
    print("GATOTV ECUADOR + METADATOS MI.TV")
    print("=" * 65)

    print("Canal:", CANAL_NOMBRE)
    print("ID:", CANAL_ID)
    print("Fuente horarios:", URL_GATOTV)
    print("Fuente episodios:", URL_MITV)
    print("Fecha inicial:", FECHA_INICIAL)
    print("Máximo de días:", MAX_DIAS)
    print("Zona horaria: Ecuador UTC-5")
    print("Método: misma serie + ventana temporal")
    print("Regla especial: si GatoTV comienza en :59, buscar desde :59")
    print("XML:", ARCHIVO_XML)

    tv = cargar_xml()

    programas_por_fecha = {}
    programas_adicionales = []

    dias_correctos = 0
    dias_sin_datos = 0
    dias_con_error = 0

    detener_consultas = False

    # ------------------------------------------------------
    # CONSULTAR LOS SIETE DÍAS PRINCIPALES
    # ------------------------------------------------------

    for numero_dia in range(MAX_DIAS):

        fecha = FECHA_INICIAL + timedelta(
            days=numero_dia
        )

        html_gatotv, estado_gatotv = (
            obtener_html_gatotv(fecha)
        )

        if estado_gatotv == "sin_datos":

            print(
                "GatoTV no tiene más programación desde:",
                fecha
            )

            dias_sin_datos += 1
            detener_consultas = True
            break

        if estado_gatotv == "error":

            print(
                "Error consultando GatoTV:",
                fecha
            )

            dias_con_error += 1
            continue

        programas, estado_extraccion = (
            extraer_programas_gatotv(
                html_gatotv,
                fecha
            )
        )

        if estado_extraccion != "correcto":

            print(
                "Falló la extracción GatoTV:",
                fecha,
                ". Se conserva el día anterior."
            )

            dias_con_error += 1
            continue

        # --------------------------------------------------
        # MI.TV SOLO APORTA EPISODIOS Y SINOPSIS
        # --------------------------------------------------

        html_mitv, estado_mitv = (
            obtener_html_mitv(fecha)
        )

        metadatos_mitv = []

        if estado_mitv == "correcto":

            metadatos_mitv, estado_meta = (
                extraer_metadatos_mitv(
                    html_mitv,
                    fecha
                )
            )

            if estado_meta == "correcto":

                programas = enriquecer_programacion(
                    programas,
                    metadatos_mitv
                )

            else:

                print(
                    "No se pudieron leer los metadatos "
                    "de Mi.tv. Se usarán solo los títulos "
                    "de GatoTV."
                )

        else:

            print(
                "Mi.tv no disponible para",
                fecha,
                ". Se usarán solo los títulos de GatoTV."
            )

        programas_por_fecha[fecha] = programas

        dias_correctos += 1

        print(
            "\nDía guardado para actualización:",
            fecha,
            "| Programas:",
            len(programas)
        )

        time.sleep(1)

    # ------------------------------------------------------
    # CONSULTAR DÍA ADICIONAL PARA FINALES
    # ------------------------------------------------------

    if not detener_consultas:

        fecha_adicional = FECHA_INICIAL + timedelta(
            days=MAX_DIAS
        )

        print("\n" + "=" * 65)
        print("CONSULTA DEL DÍA ADICIONAL GATOTV")
        print("=" * 65)

        print(
            "Fecha adicional:",
            fecha_adicional
        )

        html_gatotv, estado = (
            obtener_html_gatotv(fecha_adicional)
        )

        if estado == "correcto":

            programas, estado_extraccion = (
                extraer_programas_gatotv(
                    html_gatotv,
                    fecha_adicional
                )
            )

            if estado_extraccion == "correcto":

                programas_adicionales = programas

                print(
                    "Programas adicionales para calcular finales:",
                    len(programas_adicionales)
                )

            elif estado_extraccion == "sin_datos":

                print(
                    "El día adicional no tiene programación."
                )

            else:

                print(
                    "No se pudieron extraer los programas "
                    "del día adicional."
                )

                dias_con_error += 1

        elif estado == "sin_datos":

            print(
                "GatoTV no tiene programación "
                "para el día adicional."
            )

        else:

            print(
                "Error consultando GatoTV para "
                "el día adicional."
            )

            dias_con_error += 1

    # ------------------------------------------------------
    # ACTUALIZAR XML
    # ------------------------------------------------------

    insertados = 0
    sin_final = 0
    duplicados = 0

    if programas_por_fecha:

        (
            insertados,
            sin_final,
            duplicados
        ) = actualizar_xml(
            tv,
            programas_por_fecha,
            programas_adicionales
        )

        guardar_xml(tv)

    else:

        print(
            "\nNo hubo días extraídos correctamente."
        )

        print(
            "Se conserva el XML anterior sin modificarlo."
        )

    # ------------------------------------------------------
    # RESUMEN
    # ------------------------------------------------------

    print("\n" + "=" * 65)
    print("RESUMEN DE ACTUALIZACIÓN")
    print("=" * 65)

    print("Días actualizados:", dias_correctos)
    print("Días sin programación:", dias_sin_datos)
    print("Días con errores:", dias_con_error)
    print("Programas insertados:", insertados)
    print("Programas omitidos sin horario final:", sin_final)
    print("Duplicados exactos eliminados:", duplicados)

    print("\nProceso finalizado.")


if __name__ == "__main__":
    main()
