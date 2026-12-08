
import re
import time
import requests
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from datetime import datetime, date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

# =====================================================
# CONFIGURACION
# =====================================================

BASE = "https://mi.tv"
CANAL_URI = "disney-multicountry"
PAIS = "co"

CANAL_ID = "DisneyChannelLatinAmerica.ar@Panregional"
CANAL_ID_ANTERIOR = "DCLA.multicountry"
CANAL_NOMBRE = "DisneyChannel Multicountry"

LOGO = (
    "https://commons.wikimedia.org/wiki/"
    "Special:FilePath/2025_Disney_Channel_logo.svg"
)

ZONA = ZoneInfo("America/Guayaquil")
OFFSET = -300

ARCHIVO_XML = Path("disney_multicountry.xml")

# PRIMERA ETAPA: DEL 01 AL 08 DE DICIEMBRE
FECHA_INICIAL = date(2026, 12, 1)
DIAS_BUSQUEDA = 8

URL = (
    f"{BASE}/{PAIS}/async/channel/"
    f"{CANAL_URI}"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Referer": f"{BASE}/{PAIS}/canales/{CANAL_URI}",
}

SESION = requests.Session()
SESION.headers.update(HEADERS)


# =====================================================
# CONSULTAR MI.TV
# =====================================================

def consultar_mitv(fecha):

    fecha_txt = fecha.strftime("%Y-%m-%d")

    direccion = (
        f"{URL}/{fecha_txt}/{OFFSET}"
    )

    for intento in range(1, 4):

        try:
            respuesta = SESION.get(
                direccion,
                timeout=35
            )

            if respuesta.status_code == 404:
                print(f"{fecha_txt}: todavía no publicado.")
                return None

            respuesta.raise_for_status()

            if not respuesta.text.strip():
                raise ValueError("Respuesta vacía")

            return respuesta.text

        except Exception as error:

            print(
                f"Error en {fecha_txt}, "
                f"intento {intento}: {error}"
            )

            time.sleep(2)

    return None


# =====================================================
# EXTRAER PROGRAMAS
# =====================================================

def limpiar(texto):

    return re.sub(
        r"\s+",
        " ",
        (texto or "").replace("\xa0", " ")
    ).strip()


def extraer_programas(html, fecha):

    soup = BeautifulSoup(html, "html.parser")

    lista = soup.select_one("ul.broadcasts")

    if lista is None:
        print("No se encontró la programación.")
        return None

    programas = []

    for li in lista.find_all("li", recursive=False):

        if "native" in li.get("class", []):
            continue

        enlace = li.select_one("a.program-link")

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
            r"(\d{1,2}):(\d{2})",
            hora_texto
        )

        if not coincidencia:
            continue

        hora = int(coincidencia.group(1))
        minuto = int(coincidencia.group(2))

        if hora > 23 or minuto > 59:
            continue

        titulo = limpiar(
            titulo_elemento.get_text(" ", strip=True)
        )

        if not titulo:
            continue

        inicio = datetime(
            fecha.year,
            fecha.month,
            fecha.day,
            hora,
            minuto,
            tzinfo=ZONA
        )

        subtitulo_elemento = enlace.select_one(".sub-title")
        sinopsis_elemento = enlace.select_one(".synopsis")

        subtitulo = (
            limpiar(subtitulo_elemento.get_text(" ", strip=True))
            if subtitulo_elemento else ""
        )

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
            re.IGNORECASE
        )

        if patron:
            temporada = patron.group(1)
            episodio = patron.group(2)
            titulo_episodio = limpiar(
                patron.group(3) or ""
            )

        else:

            patron = re.search(
                r"\bepisodio\s+(\d+)\b",
                subtitulo,
                re.IGNORECASE
            )

            if patron:
                episodio = patron.group(1)

        programas.append({
            "inicio": inicio,
            "titulo": titulo,
            "sinopsis": sinopsis,
            "temporada": temporada,
            "episodio": episodio,
            "titulo_episodio": titulo_episodio,
            "fecha": fecha
        })

    # Ordenar por hora, sin cambiar la fecha consultada.
    programas.sort(
        key=lambda p: p["inicio"]
    )

    # Evitar horarios duplicados.
    unicos = {}

    for programa in programas:
        unicos.setdefault(
            programa["inicio"],
            programa
        )

    programas = list(unicos.values())

    if not programas:
        print(f"{fecha}: no se encontraron programas.")
        return None

    print(
        f"{fecha}: {len(programas)} programas encontrados."
    )

    return programas


# =====================================================
# CARGAR XML EXISTENTE
# =====================================================

def cargar_xml():

    if ARCHIVO_XML.exists():

        try:
            tv = ET.parse(ARCHIVO_XML).getroot()

            if tv.tag != "tv":
                raise ValueError("XML inválido")

        except Exception as error:
            raise RuntimeError(
                "No se pudo leer el XML anterior. "
                "No se modificará el archivo."
            ) from error

    else:

        tv = ET.Element(
            "tv",
            {
                "generator-info-name": "Disney Multicountry EPG",
                "generator-info-url": (
                    f"{BASE}/{PAIS}/canales/{CANAL_URI}"
                )
            }
        )

    # Unificar el ID antiguo con el actual.
    canales = [
        c for c in tv.findall("channel")
        if c.get("id") in (
            CANAL_ID,
            CANAL_ID_ANTERIOR
        )
    ]

    if canales:
        canal = canales[0]

        for repetido in canales[1:]:
            tv.remove(repetido)

    else:
        canal = ET.SubElement(
            tv, "channel", {"id": CANAL_ID}
        )

    canal.set("id", CANAL_ID)

    for hijo in list(canal):
        canal.remove(hijo)

    ET.SubElement(
        canal, "display-name", {"lang": "es"}
    ).text = CANAL_NOMBRE

    ET.SubElement(
        canal, "icon", {"src": LOGO}
    )

    for programa in tv.findall("programme"):

        if programa.get("channel") == CANAL_ID_ANTERIOR:
            programa.set("channel", CANAL_ID)

    return tv


# =====================================================
# CREAR PROGRAMA XMLTV
# =====================================================

def formato_fecha(fecha):

    return fecha.strftime("%Y%m%d%H%M%S %z")


def crear_programa(tv, datos, fin):

    atributos = {
        "start": formato_fecha(datos["inicio"]),
        "channel": CANAL_ID
    }

    # El final es opcional. No inventar duración.
    if fin is not None:
        atributos["stop"] = formato_fecha(fin)

    elemento = ET.SubElement(
        tv, "programme", atributos
    )

    ET.SubElement(
        elemento, "title", {"lang": "es"}
    ).text = datos["titulo"]

    partes = []

    if datos["temporada"] and datos["episodio"]:

        texto = (
            f"Temporada {datos['temporada']} "
            f"Episodio {datos['episodio']}"
        )

        if datos["titulo_episodio"]:
            texto += f" - {datos['titulo_episodio']}"

        partes.append(texto)

    elif datos["episodio"]:

        texto = f"Episodio {datos['episodio']}"

        if datos["titulo_episodio"]:
            texto += f" - {datos['titulo_episodio']}"

        partes.append(texto)

    if datos["sinopsis"]:
        partes.append(datos["sinopsis"])

    if partes:

        ET.SubElement(
            elemento, "desc", {"lang": "es"}
        ).text = "\n".join(partes)

    if datos["temporada"] and datos["episodio"]:

        ET.SubElement(
            elemento,
            "episode-num",
            {"system": "onscreen"}
        ).text = (
            f"Temporada {datos['temporada']} "
            f"Episodio {datos['episodio']}"
        )

    elif datos["episodio"]:

        ET.SubElement(
            elemento,
            "episode-num",
            {"system": "onscreen"}
        ).text = f"Episodio {datos['episodio']}"


# =====================================================
# ACTUALIZAR SOLO LAS FECHAS CONSULTADAS CORRECTAMENTE
# =====================================================

def actualizar_xml(tv, resultados):

    fechas_correctas = set(resultados.keys())

    # Eliminar únicamente los registros de las fechas
    # que Mi.tv entregó y que se van a actualizar.
    for elemento in list(tv.findall("programme")):

        if elemento.get("channel") != CANAL_ID:
            continue

        inicio_txt = elemento.get("start", "")

        try:
            inicio = datetime.strptime(
                inicio_txt[:14],
                "%Y%m%d%H%M%S"
            )

            fecha_registro = inicio.date()

        except ValueError:
            continue

        if fecha_registro in fechas_correctas:
            tv.remove(elemento)

    insertados = 0

    # Insertar los programas nuevos.
    for fecha in sorted(resultados):

        programas = resultados[fecha]

        for indice, programa in enumerate(programas):

            fin = None

            # Usar únicamente el siguiente programa
            # del mismo día para calcular el final.
            if indice + 1 < len(programas):

                siguiente = programas[indice + 1]["inicio"]

                if siguiente > programa["inicio"]:
                    fin = siguiente

            crear_programa(
                tv,
                programa,
                fin
            )

            insertados += 1

    # Ordenar cronológicamente.
    elementos = list(tv.findall("programme"))

    elementos.sort(
        key=lambda e: e.get("start", "")
    )

    for elemento in elementos:
        tv.remove(elemento)

    for elemento in elementos:
        tv.append(elemento)

    return insertados


# =====================================================
# GUARDAR XML DE FORMA SEGURA
# =====================================================

def guardar_xml(tv):

    ET.indent(tv, space="    ")

    temporal = ARCHIVO_XML.with_suffix(".xml.tmp")

    ET.ElementTree(tv).write(
        temporal,
        encoding="utf-8",
        xml_declaration=True
    )

    temporal.replace(ARCHIVO_XML)


# =====================================================
# EJECUCION
# =====================================================

def main():

    print("=" * 55)
    print("DISNEY MULTICOUNTRY - PRIMERA ETAPA")
    print("BUSQUEDA DEL 01 AL 08 DE DICIEMBRE")
    print("=" * 55)

    tv = cargar_xml()

    resultados = {}

    for numero in range(DIAS_BUSQUEDA):

        fecha = FECHA_INICIAL + timedelta(days=numero)

        html = consultar_mitv(fecha)

        if html is None:
            print("Se conservan los datos anteriores de", fecha)
            continue

        programas = extraer_programas(html, fecha)

        if programas is None:
            print("No se actualizará esta fecha:", fecha)
            continue

        resultados[fecha] = programas

        time.sleep(0.5)

    if not resultados:

        print("\nNo hubo fechas válidas.")
        print("El XML anterior permanece intacto.")
        return

    insertados = actualizar_xml(
        tv,
        resultados
    )

    guardar_xml(tv)

    print("\n" + "=" * 55)
    print("PROCESO TERMINADO")
    print("=" * 55)

    print("Fechas actualizadas:", len(resultados))
    print("Programas insertados:", insertados)
    print("Archivo:", ARCHIVO_XML)

    print(
        "Los días que no se actualizaron "
        "conservaron sus registros anteriores."
    )


if __name__ == "__main__":
    main()
