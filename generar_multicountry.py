
import re
import requests
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from datetime import date, datetime, timedelta
from pathlib import Path


# =========================================================
# CONFIGURACIÓN
# =========================================================

FECHA_INICIAL = date(2026, 12, 1)
DIAS_BUSQUEDA = 8

ARCHIVO_XML = Path("disney_multicountry.xml")

CANAL_ID = "DisneyChannelLatinAmerica.ar@Panregional"
CANAL_NOMBRE = "DisneyChannel Multicountry"

LOGO = (
    "https://commons.wikimedia.org/wiki/"
    "Special:FilePath/2025_Disney_Channel_logo.svg"
)

URL_BASE = (
    "https://mi.tv/co/async/channel/"
    "disney-multicountry"
)

ZONA_HORARIA = "-0500"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
    ),
    "Referer": (
        "https://mi.tv/co/canales/"
        "disney-multicountry"
    ),
    "X-Requested-With": "XMLHttpRequest",
}


# =========================================================
# FECHAS
# =========================================================

def obtener_fechas():
    return [
        FECHA_INICIAL + timedelta(days=i)
        for i in range(DIAS_BUSQUEDA)
    ]


def formato_xmltv(fecha, hora):
    return (
        fecha.strftime("%Y%m%d")
        + hora
        + ZONA_HORARIA
    )


# =========================================================
# CONSULTAR MI.TV
# =========================================================

def consultar_mitv(fecha, sesion):

    url = (
        f"{URL_BASE}/"
        f"{fecha.isoformat()}/-300"
    )

    print()
    print(f"Consultando: {fecha}")

    try:
        respuesta = sesion.get(
            url,
            timeout=40
        )

        respuesta.raise_for_status()

        if not respuesta.text.strip():
            raise ValueError("Mi.tv devolvió una respuesta vacía.")

        return respuesta.text

    except Exception as error:
        raise RuntimeError(
            f"No se pudo consultar Mi.tv para {fecha}: {error}"
        )


# =========================================================
# LIMPIAR TEXTOS
# =========================================================

def limpiar(texto):

    if not texto:
        return ""

    return re.sub(
        r"\s+",
        " ",
        texto
    ).strip()


# =========================================================
# EXTRAER HORARIOS
# =========================================================

def extraer_hora(elemento):

    if elemento is None:
        return None

    valores = [
        elemento.get("datetime", ""),
        elemento.get("data-time", ""),
        elemento.get_text(" ", strip=True)
    ]

    for valor in valores:

        coincidencia = re.search(
            r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)",
            valor
        )

        if not coincidencia:
            continue

        hora = int(coincidencia.group(1))
        minuto = int(coincidencia.group(2))

        if 0 <= hora <= 23 and 0 <= minuto <= 59:
            return hora, minuto

    return None


# =========================================================
# EXTRAER PROGRAMAS DE MI.TV
# =========================================================

def extraer_programas(html, fecha):

    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    lista = soup.select_one("ul.broadcasts")

    if lista is None:
        raise RuntimeError(
            f"No se encontró ul.broadcasts para {fecha}. "
            "La estructura recibida de Mi.tv puede haber cambiado."
        )

    elementos = lista.select(":scope > li")

    if not elementos:
        elementos = lista.find_all(
            "li",
            recursive=True
        )

    programas = []

    for li in elementos:

        clases = li.get("class", [])

        if "native" in clases:
            continue

        # Horario
        elemento_hora = li.select_one(".time")

        hora = extraer_hora(elemento_hora)

        if hora is None:
            continue

        # Título
        elemento_titulo = (
            li.select_one("h2")
            or li.select_one("a.program-link")
        )

        if elemento_titulo is None:
            continue

        titulo = limpiar(
            elemento_titulo.get_text(
                " ",
                strip=True
            )
        )

        if not titulo:
            continue

        # Subtítulo
        elemento_subtitulo = li.select_one(".sub-title")

        subtitulo = ""

        if elemento_subtitulo:
            subtitulo = limpiar(
                elemento_subtitulo.get_text(
                    " ",
                    strip=True
                )
            )

        # Sinopsis
        elemento_sinopsis = li.select_one(".synopsis")

        sinopsis = ""

        if elemento_sinopsis:
            sinopsis = limpiar(
                elemento_sinopsis.get_text(
                    " ",
                    strip=True
                )
            )

        if subtitulo and subtitulo.lower() not in titulo.lower():
            titulo = f"{titulo} - {subtitulo}"

        programas.append({
            "fecha": fecha,
            "hora": hora,
            "titulo": titulo,
            "sinopsis": sinopsis
        })

    # Ordenar por horario
    programas.sort(
        key=lambda p: p["hora"]
    )

    # Eliminar duplicados
    resultado = []
    vistos = set()

    for programa in programas:

        clave = (
            programa["hora"],
            programa["titulo"]
        )

        if clave in vistos:
            continue

        vistos.add(clave)
        resultado.append(programa)

    if not resultado:
        raise RuntimeError(
            f"No se encontraron programas para {fecha}. "
            "No se generará un XML incompleto."
        )

    print(
        f"Programas encontrados: {len(resultado)}"
    )

    for programa in resultado:
        hora, minuto = programa["hora"]

        print(
            f"  {hora:02d}:{minuto:02d} "
            f"- {programa['titulo']}"
        )

    return resultado


# =========================================================
# CREAR ESTRUCTURA XML DESDE CERO
# =========================================================

def crear_xml():

    raiz = ET.Element(
        "tv",
        {
            "generator-info-name": "Disney Multicountry EPG",
            "generator-info-url": "https://mi.tv/"
        }
    )

    canal = ET.SubElement(
        raiz,
        "channel",
        {
            "id": CANAL_ID
        }
    )

    ET.SubElement(
        canal,
        "display-name",
        {
            "lang": "es"
        }
    ).text = CANAL_NOMBRE

    ET.SubElement(
        canal,
        "icon",
        {
            "src": LOGO
        }
    )

    return raiz


# =========================================================
# CONVERTIR PROGRAMAS A XMLTV
# =========================================================

def agregar_programas(raiz, todos_los_programas):

    programas = []

    for fecha in sorted(todos_los_programas):

        programas.extend(
            todos_los_programas[fecha]
        )

    # Orden cronológico incluyendo el cambio de día
    programas.sort(
        key=lambda p: (
            p["fecha"],
            p["hora"]
        )
    )

    # Evitar inicios duplicados
    unicos = []
    vistos = set()

    for programa in programas:

        fecha = programa["fecha"]
        hora, minuto = programa["hora"]

        inicio = datetime(
            fecha.year,
            fecha.month,
            fecha.day,
            hora,
            minuto
        )

        clave = (inicio, programa["titulo"])

        if clave in vistos:
            continue

        vistos.add(clave)

        programa["inicio"] = inicio

        unicos.append(programa)

    # Crear los elementos XML
    for indice, programa in enumerate(unicos):

        inicio = programa["inicio"]

        atributos = {
            "start": formato_xmltv(
                inicio.date(),
                inicio.strftime("%H%M")
            ),
            "channel": CANAL_ID
        }

        # El siguiente programa determina el final
        if indice + 1 < len(unicos):

            siguiente = unicos[indice + 1]
            fin = siguiente["inicio"]

            if fin > inicio:

                atributos["stop"] = formato_xmltv(
                    fin.date(),
                    fin.strftime("%H%M")
                )

        elemento = ET.SubElement(
            raiz,
            "programme",
            atributos
        )

        ET.SubElement(
            elemento,
            "title",
            {
                "lang": "es"
            }
        ).text = programa["titulo"]

        if programa["sinopsis"]:

            ET.SubElement(
                elemento,
                "desc",
                {
                    "lang": "es"
                }
            ).text = programa["sinopsis"]


# =========================================================
# GUARDAR XML
# =========================================================

def guardar_xml(raiz):

    arbol = ET.ElementTree(raiz)

    ET.indent(
        arbol,
        space="  "
    )

    temporal = ARCHIVO_XML.with_name(
        ARCHIVO_XML.name + ".tmp"
    )

    arbol.write(
        temporal,
        encoding="utf-8",
        xml_declaration=True
    )

    # Comprobar que el archivo generado sea XML válido
    ET.parse(temporal)

    temporal.replace(ARCHIVO_XML)

    print()
    print(f"XML creado correctamente: {ARCHIVO_XML}")


# =========================================================
# PROCESO PRINCIPAL
# =========================================================

def main():

    print("=" * 60)
    print("DISNEY MULTICOUNTRY")
    print("CREACIÓN DEL XML DESDE CERO")
    print("=" * 60)

    fechas = obtener_fechas()

    todos_los_programas = {}

    sesion = requests.Session()
    sesion.headers.update(HEADERS)

    # Consultar todas las fechas
    for fecha in fechas:

        html = consultar_mitv(
            fecha,
            sesion
        )

        programas = extraer_programas(
            html,
            fecha
        )

        todos_los_programas[fecha] = programas

    sesion.close()

    # Verificar que estén las ocho fechas
    if len(todos_los_programas) != DIAS_BUSQUEDA:
        raise RuntimeError(
            "No se consiguieron todas las fechas. "
            "No se creará el XML."
        )

    # Crear XML nuevo
    raiz = crear_xml()

    agregar_programas(
        raiz,
        todos_los_programas
    )

    guardar_xml(raiz)

    # Resumen
    total = sum(
        len(programas)
        for programas in todos_los_programas.values()
    )

    print()
    print("=" * 60)
    print("PROCESO FINALIZADO CORRECTAMENTE")
    print(f"Fechas consultadas: {len(fechas)}")
    print(f"Total de programas: {total}")
    print(
        f"Periodo: {FECHA_INICIAL} "
        f"al {fechas[-1]}"
    )
    print("=" * 60)


if __name__ == "__main__":
    main()
