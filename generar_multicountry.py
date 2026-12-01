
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

        minutos_actuales = hora * 60 + minuto

        # Detectar el cambio de día.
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
            "sinopsis": sinopsis,
            "fecha_consulta": fecha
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
# ELIMINAR DUPLICADOS POR FECHA Y HORA EXACTAS
# ==========================================================

def eliminar_duplicados(programas):
    unicos = {}

    duplicados = 0

    for programa in programas:
        # La clave incluye fecha, hora, minutos y segundos.
        # Dos días diferentes nunca se consideran duplicados
        # aunque tengan exactamente la misma hora.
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
        # No reemplazar silenciosamente un XML que no se pudo leer.
        raise RuntimeError(
            "No se pudo leer el XML anterior. "
            "Se detiene el proceso para proteger los datos."
        ) from error


# ==========================================================
# LEER PROGRAMAS EXISTENTES
# ==========================================================

def leer_programas_existentes(tv, fechas_actualizadas):
    programas = []

    for elemento in tv.findall("programme"):

        if elemento.get("channel") != CANAL_ID:
            continue

        fecha = fecha_programa(elemento)

        # Los programas de los días que se actualizarán
        # no se conservan, porque serán reemplazados.
        if fecha in fechas_actualizadas:
            continue

        try:
            inicio_texto = elemento.get("start", "")

            inicio = datetime.strptime(
                inicio_texto[:14],
                "%Y%m%d%H%M%S"
            ).replace(tzinfo=ZONA_HORARIA)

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

    limite = medianoche + timedelta(days=MAX_DIAS)

    print("\nPreparando actualización del XML...")

    # ------------------------------------------------------
    # 1. Reunir todos los programas recién extraídos.
    # ------------------------------------------------------

    programas_nuevos_brutos = []

    for programas in programas_por_fecha.values():
        programas_nuevos_brutos.extend(programas)

    # Los programas del día adicional sirven para calcular
    # el final del último programa, pero no se insertan.
    programas_nuevos_brutos.extend(
        programas_adicionales
    )

    # ------------------------------------------------------
    # 2. Eliminar duplicados exactos.
    # ------------------------------------------------------

    todos_nuevos, duplicados = eliminar_duplicados(
        programas_nuevos_brutos
    )

    print(
        "Programas nuevos únicos, incluido día adicional:",
        len(todos_nuevos)
    )

    # ------------------------------------------------------
    # 3. Seleccionar los programas que sí se insertarán.
    # ------------------------------------------------------

    programas_para_insertar = []

    for programa in todos_nuevos:

        inicio = programa["inicio"]

        # No insertar programas del día adicional.
        if not (medianoche <= inicio < limite):
            continue

        # Solo insertar programas procedentes de una fecha
        # que se consultó y extrajo correctamente.
        if programa.get("fecha_consulta") not in fechas_actualizadas:
            continue

        programas_para_insertar.append(programa)

    programas_para_insertar.sort(
        key=lambda programa: programa["inicio"]
    )

    # ------------------------------------------------------
    # 4. Leer los horarios conservados del XML anterior.
    # ------------------------------------------------------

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

    # ------------------------------------------------------
    # 5. Eliminar los registros anteriores únicamente
    #    de los días que se actualizaron correctamente.
    # ------------------------------------------------------

    for elemento in list(tv.findall("programme")):

        if elemento.get("channel") != CANAL_ID:
            continue

        fecha = fecha_programa(elemento)

        if fecha in fechas_actualizadas:
            tv.remove(elemento)

    # ------------------------------------------------------
    # 6. Calcular los finales usando el siguiente inicio.
    # ------------------------------------------------------

    insertados = 0
    sin_final = 0

    for programa in programas_para_insertar:

        inicio = programa["inicio"]

        # Siguiente programa nuevo, incluyendo el día adicional.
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

        # Siguiente programa que ya estaba conservado en el XML.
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

        # No inventar una duración si no hay siguiente horario.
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
            programa["sinopsis"]
        )

        insertados += 1

    # ------------------------------------------------------
    # 7. Ordenar todos los programas del XML.
    # ------------------------------------------------------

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

    # Reemplazo atómico del archivo anterior.
    archivo_temporal.replace(ARCHIVO_XML)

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

    programas_adicionales = []

    dias_correctos = 0
    dias_sin_datos = 0
    dias_con_error = 0

    detener_consultas = False

    # ------------------------------------------------------
    # 1. Consultar los siete días principales.
    # ------------------------------------------------------

    for numero_dia in range(MAX_DIAS):

        fecha = FECHA_INICIAL + timedelta(
            days=numero_dia
        )

        html, estado = obtener_html(fecha)

        if estado == "sin_datos":
            print(
                "No hay más programación disponible desde:",
                fecha
            )

            dias_sin_datos += 1
            detener_consultas = True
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
            detener_consultas = True
            break

        else:

            print(
                "Error al extraer el día:",
                fecha
            )

            dias_con_error += 1

        time.sleep(1)

    # ------------------------------------------------------
    # 2. Consultar un día adicional.
    # ------------------------------------------------------

    # Se utiliza exclusivamente para conocer el siguiente
    # inicio después del último día del período principal.
    # Nunca se incorporan sus programas al XML.

    if not detener_consultas:

        fecha_adicional = FECHA_INICIAL + timedelta(
            days=MAX_DIAS
        )

        print("\n" + "=" * 60)
        print("CONSULTA DEL DÍA ADICIONAL")
        print("=" * 60)

        print(
            "Fecha adicional:",
            fecha_adicional
        )

        html, estado = obtener_html(fecha_adicional)

        if estado == "correcto":

            programas, estado_extraccion = extraer_programas(
                html,
                fecha_adicional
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
                "Mi.tv no tiene programación disponible "
                "para el día adicional."
            )

        else:

            print(
                "Error consultando el día adicional."
            )

            dias_con_error += 1

    # ------------------------------------------------------
    # 3. Actualizar el XML.
    # ------------------------------------------------------

    insertados = 0
    sin_final = 0
    duplicados = 0

    if programas_por_fecha:

        insertados, sin_final, duplicados = actualizar_xml(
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
    # 4. Resumen.
    # ------------------------------------------------------

    print("\n" + "=" * 60)
    print("RESUMEN DE ACTUALIZACIÓN")
    print("=" * 60)

    print("Días actualizados:", dias_correctos)
    print("Días sin programación:", dias_sin_datos)
    print("Días con errores:", dias_con_error)

    print(
        "Programas insertados:",
        insertados
    )

    print(
        "Programas omitidos sin horario final:",
        sin_final
    )

    print(
        "Duplicados exactos eliminados:",
        duplicados
    )

    print("\nProceso finalizado.")


if __name__ == "__main__":
    main()
