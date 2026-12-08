
import re
import requests
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin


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

URL_BASE = "https://mi.tv/co/async/channel/disney-multicountry"

ZONA_XMLTV = "-0500"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
    ),
    "Referer": "https://mi.tv/co/canales/disney-multicountry",
    "X-Requested-With": "XMLHttpRequest",
}


# =========================================================
# FECHAS
# =========================================================

def fechas_a_consultar():
    return [
        FECHA_INICIAL + timedelta(days=i)
        for i in range(DIAS_BUSQUEDA)
    ]


def formato_xmltv(fecha, hora):
    return fecha.strftime("%Y%m%d") + hora + ZONA_XMLTV


# =========================================================
# CONSULTAR MI.TV
# =========================================================

def consultar_mitv(fecha):
    url = f"{URL_BASE}/{fecha.isoformat()}/-300"

    print(f"Consultando Mi.tv: {fecha}")

    try:
        respuesta = requests.get(
            url,
            headers=HEADERS,
            timeout=30
        )

        respuesta.raise_for_status()

        if not respuesta.text.strip():
            print("Respuesta vacía.")
            return None

        return respuesta.text

    except requests.RequestException as error:
        print(f"Error consultando {fecha}: {error}")
        return None


# =========================================================
# EXTRAER PROGRAMAS
# =========================================================

def limpiar(texto):
    if not texto:
        return ""

    return re.sub(r"\s+", " ", texto).strip()


def extraer_hora(elemento):
    if elemento is None:
        return None

    valor = elemento.get("datetime", "")
    if valor:
        coincidencia = re.search(r"(\d{1,2}):(\d{2})", valor)
        if coincidencia:
            return (
                int(coincidencia.group(1)),
                int(coincidencia.group(2))
            )

    texto = limpiar(elemento.get_text(" ", strip=True))
    coincidencia = re.search(r"(\d{1,2}):(\d{2})", texto)

    if not coincidencia:
        return None

    hora = int(coincidencia.group(1))
    minuto = int(coincidencia.group(2))

    if hora > 23 or minuto > 59:
        return None

    return hora, minuto


def extraer_programas(html, fecha):
    soup = BeautifulSoup(html, "html.parser")

    lista = soup.select_one("ul.broadcasts")

    if lista is None:
        print(f"No se encontró la programación de {fecha}.")
        return []

    elementos = lista.select(":scope > li")

    if not elementos:
        elementos = lista.select("li")

    programas = []

    for li in elementos:

        clases = li.get("class", [])

        if "native" in clases:
            continue

        elemento_hora = li.select_one(".time")

        hora = extraer_hora(elemento_hora)

        if hora is None:
            continue

        elemento_titulo = (
            li.select_one("h2")
            or li.select_one("a.program-link")
        )

        if elemento_titulo is None:
            continue

        titulo = limpiar(
            elemento_titulo.get_text(" ", strip=True)
        )

        if not titulo:
            continue

        subtitulo_elemento = li.select_one(".sub-title")
        sinopsis_elemento = li.select_one(".synopsis")

        subtitulo = limpiar(
            subtitulo_elemento.get_text(" ", strip=True)
        ) if subtitulo_elemento else ""

        sinopsis = limpiar(
            sinopsis_elemento.get_text(" ", strip=True)
        ) if sinopsis_elemento else ""

        if subtitulo and subtitulo.lower() not in titulo.lower():
            titulo = f"{titulo} - {subtitulo}"

        programas.append({
            "fecha": fecha,
            "hora": hora,
            "titulo": titulo,
            "sinopsis": sinopsis,
        })

    # Orden cronológico
    programas.sort(key=lambda p: p["hora"])

    # Eliminar duplicados
    resultado = []
    vistos = set()

    for programa in programas:
        clave = (
            programa["fecha"],
            programa["hora"],
            programa["titulo"]
        )

        if clave not in vistos:
            vistos.add(clave)
            resultado.append(programa)

    print(
        f"Programas encontrados para {fecha}: "
        f"{len(resultado)}"
    )

    return resultado


# =========================================================
# CARGAR XML
# =========================================================

def cargar_xml():
    if ARCHIVO_XML.exists():
        try:
            contenido = ARCHIVO_XML.read_text(
                encoding="utf-8"
            ).strip()

            if contenido:
                arbol = ET.parse(ARCHIVO_XML)
                raiz = arbol.getroot()

                if raiz.tag != "tv":
                    raise ValueError(
                        "El elemento principal del XML no es tv."
                    )

                print("XML anterior cargado correctamente.")
                return raiz

        except ET.ParseError:
            print(
                "XML incompleto o dañado. "
                "Se creará uno nuevo."
            )

    raiz = ET.Element("tv", {
        "generator-info-name": "Disney Multicountry EPG",
        "generator-info-url": "https://mi.tv/"
    })

    return raiz


# =========================================================
# CREAR CANAL
# =========================================================

def actualizar_canal(raiz):
    for canal in raiz.findall("channel"):
        if canal.get("id") in (
            CANAL_ID,
            "DCLA.multicountry"
        ):
            raiz.remove(canal)

    canal = ET.SubElement(
        raiz,
        "channel",
        {"id": CANAL_ID}
    )

    ET.SubElement(canal, "display-name").text = CANAL_NOMBRE
    ET.SubElement(
        canal,
        "icon",
        {"src": LOGO}
    )


# =========================================================
# CREAR PROGRAMA XMLTV
# =========================================================

def crear_programa(raiz, programa, siguiente=None):

    fecha = programa["fecha"]
    hora, minuto = programa["hora"]

    inicio = datetime(
        fecha.year,
        fecha.month,
        fecha.day,
        hora,
        minuto
    )

    atributos = {
        "start": formato_xmltv(fecha, f"{hora:02d}{minuto:02d}"),
        "channel": CANAL_ID
    }

    if siguiente is not None:
        fecha_fin = siguiente["fecha"]
        hora_fin, minuto_fin = siguiente["hora"]

        fin = datetime(
            fecha_fin.year,
            fecha_fin.month,
            fecha_fin.day,
            hora_fin,
            minuto_fin
        )

        if fin > inicio:
            atributos["stop"] = formato_xmltv(
                fecha_fin,
                f"{hora_fin:02d}{minuto_fin:02d}"
            )

    elemento = ET.SubElement(
        raiz,
        "programme",
        atributos
    )

    ET.SubElement(
        elemento,
        "title",
        {"lang": "es"}
    ).text = programa["titulo"]

    if programa["sinopsis"]:
        ET.SubElement(
            elemento,
            "desc",
            {"lang": "es"}
        ).text = programa["sinopsis"]


# =========================================================
# ACTUALIZAR PROGRAMACIÓN
# =========================================================

def actualizar_xml(raiz, programas_por_fecha):

    fechas = set(programas_por_fecha.keys())

    # Guardar programación de fechas que no se actualizarán.
    anteriores = []

    for programa in raiz.findall("programme"):

        inicio = programa.get("start", "")

        if len(inicio) < 8:
            continue

        try:
            fecha_programa = datetime.strptime(
                inicio[:8],
                "%Y%m%d"
            ).date()
        except ValueError:
            continue

        # Eliminar los programas anteriores de las fechas
        # que se consultaron correctamente.
        if fecha_programa in fechas:
            raiz.remove(programa)
        else:
            anteriores.append(programa)

    nuevos = []

    for fecha in sorted(fechas):
        programas = programas_por_fecha[fecha]

        for indice, programa in enumerate(programas):

            siguiente = None

            if indice + 1 < len(programas):
                siguiente = programas[indice + 1]

            nuevos.append((programa, siguiente))

    # Crear los programas nuevos.
    for programa, siguiente in nuevos:
        crear_programa(
            raiz,
            programa,
            siguiente
        )

    # Ordenar toda la programación por fecha y hora.
    programas_xml = raiz.findall("programme")

    programas_xml.sort(
        key=lambda p: p.get("start", "")
    )

    for programa in programas_xml:
        raiz.remove(programa)

    for programa in programas_xml:
        raiz.append(programa)

    print("Programación XML actualizada.")


# =========================================================
# GUARDAR XML
# =========================================================

def guardar_xml(raiz):

    arbol = ET.ElementTree(raiz)

    ET.indent(
        arbol,
        space="  ",
        level=0
    )

    temporal = ARCHIVO_XML.with_suffix(".xml.tmp")

    arbol.write(
        temporal,
        encoding="utf-8",
        xml_declaration=True
    )

    temporal.replace(ARCHIVO_XML)

    print(f"Archivo guardado: {ARCHIVO_XML}")


# =========================================================
# PROCESO PRINCIPAL
# =========================================================

def main():

    print("=" * 55)
    print("DISNEY MULTICOUNTRY")
    print("ACTUALIZACIÓN DEL 1 AL 8 DE DICIEMBRE DE 2026")
    print("=" * 55)

    raiz = cargar_xml()

    programas_por_fecha = {}

    for fecha in fechas_a_consultar():

        html = consultar_mitv(fecha)

        if html is None:
            print(
                f"No se actualizará {fecha}: "
                "falló la consulta."
            )
            continue

        programas = extraer_programas(
            html,
            fecha
        )

        if not programas:
            print(
                f"No se actualizará {fecha}: "
                "no se encontraron programas."
            )
            continue

        programas_por_fecha[fecha] = programas

    if not programas_por_fecha:
        print(
            "No se encontró programación válida. "
            "El XML no será modificado."
        )
        return

    actualizar_canal(raiz)

    actualizar_xml(
        raiz,
        programas_por_fecha
    )

    guardar_xml(raiz)

    print("=" * 55)
    print("PROCESO FINALIZADO")
    print(
        f"Fechas actualizadas: "
        f"{len(programas_por_fecha)} de {DIAS_BUSQUEDA}"
    )

    for fecha, programas in sorted(
        programas_por_fecha.items()
    ):
        print(f"{fecha}: {len(programas)} programas")

    print("=" * 55)


if __name__ == "__main__":
    main()
