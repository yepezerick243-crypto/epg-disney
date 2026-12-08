
import re
import requests
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


# =========================================================
# CONFIGURACIÓN
# =========================================================

CANAL_ID = "DisneyChannelLatinAmerica.ar@Panregional"
NOMBRE_CANAL = "DisneyChannel Multicountry"

URL_BASE = "https://mi.tv/co/async/channel/disney-multicountry"

ARCHIVO_XML = Path("disney_multicountry.xml")

ZONA = ZoneInfo("America/Guayaquil")
ZONA_HORARIA_XML = "-0500"

# Buscar desde hoy, exactamente 7 días contando hoy.
FECHA_INICIAL = datetime.now(ZONA).date()
DIAS_BUSQUEDA = 7

LOGO = (
    "https://commons.wikimedia.org/wiki/"
    "Special:FilePath/2025_Disney_Channel_logo.svg"
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
    )
}

# =========================================================
# FECHAS XMLTV
# =========================================================

def fecha_xmltv(fecha_hora):
    return fecha_hora.strftime("%Y%m%d%H%M%S") + " " + ZONA_HORARIA_XML


def convertir_hora_a_datetime(fecha, hora_texto):
    """
    Convierte una hora de Mi.tv a datetime.
    Si la programación cruza medianoche, ajusta el día.
    """

    coincidencia = re.search(
        r"(\d{1,2}):(\d{2})",
        hora_texto
    )

    if not coincidencia:
        return None

    hora = int(coincidencia.group(1))
    minuto = int(coincidencia.group(2))

    if hora > 23 or minuto > 59:
        return None

    return datetime(
        fecha.year,
        fecha.month,
        fecha.day,
        hora,
        minuto,
        tzinfo=ZONA
    )


# =========================================================
# CONSULTAR MI.TV
# =========================================================

def consultar_mitv(fecha):
    fecha_texto = fecha.strftime("%Y-%m-%d")

    url = f"{URL_BASE}/{fecha_texto}/-300"

    print(f"\nConsultando Mi.tv: {fecha_texto}")

    try:
        respuesta = requests.get(
            url,
            headers=HEADERS,
            timeout=40
        )

        respuesta.raise_for_status()

        if not respuesta.text.strip():
            print("Respuesta vacía de Mi.tv.")
            return None

        return respuesta.text

    except requests.RequestException as error:
        print(f"Error consultando {fecha_texto}: {error}")
        return None


# =========================================================
# EXTRAER PROGRAMAS
# =========================================================

def extraer_programas(html, fecha):
    soup = BeautifulSoup(html, "html.parser")

    listas = soup.select("ul.broadcasts")

    if not listas:
        print("No se encontró ul.broadcasts.")
        return []

    programas = []
    vistos = set()

    for lista in listas:

        elementos = lista.select(":scope > li")

        if not elementos:
            elementos = lista.select("li")

        for elemento in elementos:

            hora_elemento = elemento.select_one(".time")

            if hora_elemento is None:
                continue

            hora_texto = hora_elemento.get_text(
                " ",
                strip=True
            )

            inicio = convertir_hora_a_datetime(
                fecha,
                hora_texto
            )

            if inicio is None:
                continue

            titulo_elemento = (
                elemento.select_one("h2")
                or elemento.select_one("a.program-link")
                or elemento.select_one(".title")
            )

            if titulo_elemento is None:
                continue

            titulo = titulo_elemento.get_text(
                " ",
                strip=True
            )

            if not titulo:
                continue

            subtitulo_elemento = elemento.select_one(
                ".sub-title"
            )

            subtitulo = ""

            if subtitulo_elemento:
                subtitulo = subtitulo_elemento.get_text(
                    " ",
                    strip=True
                )

            sinopsis_elemento = elemento.select_one(
                ".synopsis"
            )

            sinopsis = ""

            if sinopsis_elemento:
                sinopsis = sinopsis_elemento.get_text(
                    " ",
                    strip=True
                )

            clave = inicio.strftime("%Y%m%d%H%M")

            if clave in vistos:
                continue

            vistos.add(clave)

            programas.append({
                "inicio": inicio,
                "titulo": titulo,
                "subtitulo": subtitulo,
                "sinopsis": sinopsis
            })

            print(
                f"  {inicio.strftime('%H:%M')} "
                f"- {titulo}"
            )

    programas.sort(
        key=lambda programa: programa["inicio"]
    )

    print(
        f"Programas encontrados para "
        f"{fecha.strftime('%Y-%m-%d')}: "
        f"{len(programas)}"
    )

    return programas


# =========================================================
# CARGAR XML EXISTENTE
# =========================================================

def cargar_xml():
    """
    Carga el XML existente para conservar su programación.
    Si no existe, crea uno nuevo.
    """

    if ARCHIVO_XML.exists():

        if ARCHIVO_XML.stat().st_size == 0:
            raise RuntimeError(
                "El XML existente está vacío. "
                "No se sobrescribirá para evitar perder programas."
            )

        try:
            arbol = ET.parse(ARCHIVO_XML)
            raiz = arbol.getroot()

        except ET.ParseError as error:
            raise RuntimeError(
                f"El XML existente no se puede leer: {error}. "
                "No se borrará su contenido."
            )

    else:
        raiz = ET.Element("tv")
        arbol = ET.ElementTree(raiz)

    raiz.set("source-info-name", "Mi.tv")

    # Actualizar o crear la información del canal.
    canal = None

    for elemento in raiz.findall("channel"):
        if elemento.get("id") in (
            CANAL_ID,
            "DCLA.multicountry"
        ):
            canal = elemento
            break

    if canal is None:
        canal = ET.SubElement(
            raiz,
            "channel",
            {"id": CANAL_ID}
        )
    else:
        canal.set("id", CANAL_ID)

    # Evitar canales duplicados con el ID anterior.
    for elemento in list(raiz.findall("channel")):
        if elemento is not canal and elemento.get("id") in (
            CANAL_ID,
            "DCLA.multicountry"
        ):
            raiz.remove(elemento)

    canal.clear()
    canal.set("id", CANAL_ID)

    ET.SubElement(
        canal,
        "display-name"
    ).text = NOMBRE_CANAL

    ET.SubElement(
        canal,
        "icon",
        {"src": LOGO}
    )

    return arbol, raiz


# =========================================================
# CREAR NODO XMLTV
# =========================================================

def crear_programa_xml(programa):
    nodo = ET.Element(
        "programme",
        {
            "start": fecha_xmltv(programa["inicio"]),
            "channel": CANAL_ID
        }
    )

    ET.SubElement(
        nodo,
        "title",
        {"lang": "es"}
    ).text = programa["titulo"]

    if programa.get("subtitulo"):
        ET.SubElement(
            nodo,
            "sub-title",
            {"lang": "es"}
        ).text = programa["subtitulo"]

    if programa.get("sinopsis"):
        ET.SubElement(
            nodo,
            "desc",
            {"lang": "es"}
        ).text = programa["sinopsis"]

    return nodo


# =========================================================
# ACTUALIZAR XML SIN BORRAR PROGRAMAS ANTERIORES
# =========================================================

def actualizar_xml(programas_nuevos, fechas_actualizables):
    arbol, raiz = cargar_xml()

    fechas_texto = {
        fecha.strftime("%Y%m%d")
        for fecha in fechas_actualizables
    }

    conservados = []

    # Conservar programas de fechas que no se actualizaron.
    for nodo in raiz.findall("programme"):

        if nodo.get("channel") not in (
            CANAL_ID,
            "DCLA.multicountry"
        ):
            continue

        inicio = nodo.get("start", "")

        if len(inicio) < 8:
            conservados.append(nodo)
            continue

        fecha_programa = inicio[:8]

        if fecha_programa not in fechas_texto:
            nodo.set("channel", CANAL_ID)
            conservados.append(nodo)

    # Quitar únicamente los programas del canal que
    # pertenecen a las fechas que se actualizaron bien.
    for nodo in list(raiz.findall("programme")):

        if nodo.get("channel") in (
            CANAL_ID,
            "DCLA.multicountry"
        ):
            inicio = nodo.get("start", "")

            if inicio[:8] in fechas_texto:
                raiz.remove(nodo)

    # Añadir la nueva programación.
    for programa in programas_nuevos:
        raiz.append(
            crear_programa_xml(programa)
        )

    # Ordenar todos los programas por fecha y hora.
    programas_xml = raiz.findall("programme")

    programas_xml.sort(
        key=lambda nodo: nodo.get("start", "")
    )

    # Recalcular stop usando el siguiente programa
    # del mismo canal, sin borrar los títulos existentes.
    programas_canal = [
        nodo for nodo in programas_xml
        if nodo.get("channel") == CANAL_ID
    ]

    for i, nodo in enumerate(programas_canal):

        if i + 1 < len(programas_canal):

            siguiente_inicio = programas_canal[
                i + 1
            ].get("start")

            if siguiente_inicio:
                nodo.set("stop", siguiente_inicio)

    # Reordenar los nodos programme en el XML.
    for nodo in list(raiz.findall("programme")):
        raiz.remove(nodo)

    for nodo in programas_xml:
        raiz.append(nodo)

    # Guardado temporal y reemplazo seguro.
    archivo_temporal = Path(
        str(ARCHIVO_XML) + ".tmp"
    )

    arbol.write(
        archivo_temporal,
        encoding="UTF-8",
        xml_declaration=True
    )

    # Comprobar que el XML temporal sea válido.
    ET.parse(archivo_temporal)

    archivo_temporal.replace(ARCHIVO_XML)

    print("\nXML actualizado correctamente.")
    print(f"Archivo: {ARCHIVO_XML}")
    print(
        f"Fechas actualizadas: "
        f"{len(fechas_actualizables)}"
    )
    print(
        f"Programas nuevos: "
        f"{len(programas_nuevos)}"
    )


# =========================================================
# PROCESO PRINCIPAL
# =========================================================

def main():

    fecha_inicio = datetime.now(ZONA).date()

    fechas_busqueda = [
        fecha_inicio + timedelta(days=i)
        for i in range(DIAS_BUSQUEDA)
    ]

    print("======================================")
    print("DISNEY MULTICOUNTRY")
    print("ACTUALIZACIÓN DE 7 DÍAS")
    print("======================================")

    print(
        "Desde:",
        fechas_busqueda[0].strftime("%Y-%m-%d")
    )

    print(
        "Hasta:",
        fechas_busqueda[-1].strftime("%Y-%m-%d")
    )

    programas_nuevos = []
    fechas_actualizables = []

    for fecha in fechas_busqueda:

        html = consultar_mitv(fecha)

        if html is None:
            print(
                "Se conserva la programación anterior "
                "de esta fecha."
            )
            continue

        programas = extraer_programas(
            html,
            fecha
        )

        # Si no encontró programas, no borra los que
        # ya existían para esa fecha.
        if not programas:
            print(
                "No se encontraron programas. "
                "Se conserva el XML anterior."
            )
            continue

        fechas_actualizables.append(fecha)
        programas_nuevos.extend(programas)

    if not fechas_actualizables:
        print(
            "\nNo se obtuvo programación válida. "
            "El XML existente no se modificará."
        )
        return

    actualizar_xml(
        programas_nuevos,
        fechas_actualizables
    )


if __name__ == "__main__":
    main()
