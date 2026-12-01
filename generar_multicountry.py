
import re
import time
import requests
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from datetime import datetime, timedelta, date
from pathlib import Path
from zoneinfo import ZoneInfo


# ==========================================================
# CONFIGURACIÓN
# ==========================================================

CANAL_ID_ANTERIOR = "DCLA.multicountry"
CANAL_ID = "DisneyChannelLatinAmerica.ar@Panregional"

CANAL_NOMBRE = "DisneyChannel Multicountry"

# ÚNICA FUENTE DE PROGRAMACIÓN: GATOTV ECUADOR
URL_GATOTV = (
    "https://www.gatotv.com/canal/"
    "disney_channel_ecuador"
)

LOGO = (
    "https://commons.wikimedia.org/wiki/"
    "Special:FilePath/2025_Disney_Channel_logo.svg?width=512"
)

ZONA_HORARIA = ZoneInfo("America/Guayaquil")
OFFSET = "-0500"

# FECHA DESDE LA QUE COMIENZA LA EXTRACCIÓN
FECHA_INICIAL = date(2026, 11, 25)

# CANTIDAD MÁXIMA DE DÍAS PRINCIPALES
MAX_DIAS = 7

# ARCHIVO XML
ARCHIVO_XML = Path("disney_multicountry.xml")

TIMEOUT = 30
INTENTOS = 4
ESPERA = 2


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


def formato_xml(fecha):

    return (
        fecha.strftime("%Y%m%d%H%M%S")
        + " "
        + OFFSET
    )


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

    periodo = (
        coincidencia.group(3) or ""
    ).lower()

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
# EXTRAER ELEMENTOS DE GATOTV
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
                "lunes",
                "martes",
                "miércoles",
                "jueves",
                "viernes",
                "sábado",
                "domingo",
                "mañana",
                "tarde",
                "noche"
            ):
                continue

            return texto

    for selector in (
        "h2",
        "h3",
        "h4",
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


# ==========================================================
# INTERPRETAR FILAS DE GATOTV
# ==========================================================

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

    hora_inicio = horas[0]
    hora_fin = horas[1]

    titulo = limpiar(
        buscar_nombre_gatotv(
            elemento,
            celdas
        )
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

    # Si termina después de medianoche
    if fin <= inicio:
        fin += timedelta(days=1)

    if len(titulo) > 180:
        return None

    return {
        "inicio": inicio,
        "fin": fin,
        "titulo": titulo,
        "fecha_consulta": fecha
    }


# ==========================================================
# ELIMINAR DUPLICADOS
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

    for programa in programas[:10]:

        print(
            " ",
            programa["inicio"].strftime("%H:%M"),
            "-",
            programa["fin"].strftime("%H:%M"),
            programa["titulo"]
        )

    return programas, "correcto"


# ==========================================================
# CREAR XML VACÍO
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


# ==========================================================
# PREPARAR CANAL
# ==========================================================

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

    canal_correcto.set(
        "id",
        CANAL_ID
    )

    display_name = canal_correcto.find(
        "display-name"
    )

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

    icono.set(
        "src",
        LOGO
    )

    # Actualizar identificador de los programas anteriores
    for programa in tv.findall("programme"):

        if programa.get("channel") in (
            CANAL_ID,
            CANAL_ID_ANTERIOR
        ):

            programa.set(
                "channel",
                CANAL_ID
            )

    return canal_correcto


# ==========================================================
# CARGAR XML EXISTENTE
# ==========================================================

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
# OBTENER FECHA DE UN PROGRAMA XML
# ==========================================================

def fecha_programa(elemento):

    inicio = elemento.get(
        "start",
        ""
    )

    try:

        return datetime.strptime(
            inicio[:8],
            "%Y%m%d"
        ).date()

    except Exception:

        return None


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

            inicio_texto = elemento.get(
                "start",
                ""
            )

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
                )
            })

        except Exception:

            continue

    return programas


# ==========================================================
# CREAR ELEMENTO XMLTV
# ==========================================================

def crear_elemento_programa(
    tv,
    inicio,
    fin,
    titulo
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

        programas_nuevos_brutos.extend(
            programas
        )

    programas_nuevos_brutos.extend(
        programas_adicionales
    )

    todos_nuevos, duplicados = eliminar_duplicados(
        programas_nuevos_brutos
    )

    print(
        "Programas únicos extraídos:",
        len(todos_nuevos)
    )

    # Seleccionar únicamente programas de los días
    # principales que se extrajeron correctamente.

    programas_para_insertar = []

    for programa in todos_nuevos:

        inicio = programa["inicio"]

        if not (
            medianoche <= inicio < limite
        ):
            continue

        if (
            programa.get("fecha_consulta")
            not in fechas_actualizadas
        ):
            continue

        programas_para_insertar.append(
            programa
        )

    programas_para_insertar.sort(
        key=lambda programa: programa["inicio"]
    )

    # Leer los programas de días anteriores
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
    # ELIMINAR SOLAMENTE LOS DÍAS ACTUALIZADOS
    # ------------------------------------------------------

    for elemento in list(
        tv.findall("programme")
    ):

        if elemento.get("channel") != CANAL_ID:
            continue

        fecha = fecha_programa(elemento)

        if fecha in fechas_actualizadas:

            tv.remove(elemento)

    # ------------------------------------------------------
    # INSERTAR NUEVOS PROGRAMAS
    # ------------------------------------------------------

    insertados = 0
    sin_final = 0

    for programa in programas_para_insertar:

        inicio = programa["inicio"]

        fin_gatotv = programa.get("fin")

        if (
            fin_gatotv
            and fin_gatotv > inicio
        ):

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
            programa["titulo"]
        )

        insertados += 1

    # ------------------------------------------------------
    # ORDENAR TODOS LOS PROGRAMAS
    # ------------------------------------------------------

    programas_xml = list(
        tv.findall("programme")
    )

    programas_xml.sort(
        key=lambda elemento: elemento.get(
            "start",
            ""
        )
    )

    for elemento in programas_xml:
        tv.remove(elemento)

    for elemento in programas_xml:
        tv.append(elemento)

    print("\nActualización XML terminada.")

    print(
        "Programas insertados:",
        insertados
    )

    print(
        "Programas omitidos sin horario final:",
        sin_final
    )

    print(
        "Duplicados exactos detectados:",
        duplicados
    )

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

    # Reemplazar el XML anterior solamente
    # cuando el archivo temporal se haya escrito.

    archivo_temporal.replace(
        ARCHIVO_XML
    )

    print("\nXML guardado correctamente:")
    print(ARCHIVO_XML)


# ==========================================================
# PROCESO PRINCIPAL
# ==========================================================

def main():

    print("=" * 65)
    print("GENERADOR EPG DISNEY MULTICOUNTRY")
    print("FUENTE ÚNICA: GATOTV ECUADOR")
    print("=" * 65)

    print("Canal:", CANAL_NOMBRE)
    print("ID:", CANAL_ID)
    print("Fuente:", URL_GATOTV)
    print("Fecha inicial:", FECHA_INICIAL)
    print("Máximo de días:", MAX_DIAS)
    print("Zona horaria: Ecuador UTC-5")
    print("Metadatos externos: desactivados")
    print("Sin búsqueda de episodios ni sinopsis")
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

        print("\n" + "=" * 65)
        print("CONSULTANDO DÍA:", fecha)
        print("=" * 65)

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

        # Guardar únicamente si la extracción fue correcta.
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
    # CONSULTAR DÍA ADICIONAL PARA HORARIOS FINALES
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
    # RESUMEN FINAL
    # ------------------------------------------------------

    print("\n" + "=" * 65)
    print("RESUMEN DE ACTUALIZACIÓN")
    print("=" * 65)

    print(
        "Días actualizados:",
        dias_correctos
    )

    print(
        "Días sin programación:",
        dias_sin_datos
    )

    print(
        "Días con errores:",
        dias_con_error
    )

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


# ==========================================================
# EJECUTAR
# ==========================================================

if __name__ == "__main__":
    main()
