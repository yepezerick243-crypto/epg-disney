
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
PAIS = "co"
CANAL_URI = "disney-multicountry"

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
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": f"{BASE}/{PAIS}/canales/{CANAL_URI}",
}

SESION = requests.Session()
SESION.headers.update(HEADERS)


# =====================================================
# FUNCIONES GENERALES
# =====================================================

def limpiar(texto):
    return re.sub(
        r"\s+",
        " ",
        (texto or "").replace("\xa0", " ")
    ).strip()


def formato_fecha(fecha):
    return fecha.strftime("%Y%m%d%H%M%S %z")


# =====================================================
# CONSULTAR MI.TV
# =====================================================

def consultar_mitv(fecha):

    fecha_txt = fecha.strftime("%Y-%m-%d")

    direccion = (
        f"{URL}/{fecha_txt}/{OFFSET}"
    )

    print(f"\nConsultando Mi.tv: {fecha_txt}")

    for intento in range(1, 4):

        try:
            respuesta = SESION.get(
                direccion,
                timeout=35
            )

            if respuesta.status_code == 404:
                print("Fecha todavía no publicada.")
                return None

            respuesta.raise_for_status()

            if not respuesta.text.strip():
                raise ValueError("Respuesta vacía.")

            return respuesta.text

        except Exception as error:

            print(
                f"Error, intento {intento}/3: {error}"
            )

            if intento < 3:
                time.sleep(2)

    return None


# =====================================================
# EXTRAER PROGRAMACION
# =====================================================

def extraer_programas(html, fecha):

    soup = BeautifulSoup(html, "html.parser")

    lista = soup.select_one("ul.broadcasts")

    if lista is None:
        print("No se encontró la lista de programación.")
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

        # Cada programa pertenece al día consultado.
        # No se cambia automáticamente al día siguiente.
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

    if not programas:
        print("No se encontraron programas válidos.")
        return None

    # Ordenar los horarios del mismo día.
    programas.sort(
        key=lambda p: p["inicio"]
    )

    # Eliminar horarios duplicados.
    unicos = {}

    for programa in programas:
        unicos.setdefault(
            programa["inicio"],
            programa
        )

    programas = list(unicos.values())

    print(
        f"Programas encontrados: {len(programas)}"
    )

    for programa in programas[:5]:

        print(
            programa["inicio"].strftime("%H:%M"),
            "-",
            programa["titulo"]
        )

    return programas


# =====================================================
# CARGAR O CREAR XML
# =====================================================

def cargar_xml():

    tv = None

    if ARCHIVO_XML.exists():

        try:

            contenido = ARCHIVO_XML.read_text(
                encoding="utf-8"
            ).strip()

            if contenido:

                tv = ET.fromstring(contenido)

                if tv.tag != "tv":
                    raise ValueError("La raíz no es <tv>.")

                print("XML anterior cargado correctamente.")

            else:

                print(
                    "XML vacío. Se creará uno nuevo."
                )

        except Exception as error:

            raise RuntimeError(
                "El XML contiene errores y no se modificará. "
                f"Detalle: {error}"
            ) from error

    if tv is None:

        tv = ET.Element(
            "tv",
            {
                "generator-info-name": "Disney Multicountry EPG",
                "generator-info-url": (
                    f"{BASE}/{PAIS}/canales/{CANAL_URI}"
                )
            }
        )

    # Unificar el canal antiguo con el nuevo.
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
            tv,
            "channel",
            {"id": CANAL_ID}
        )

    canal.set("id", CANAL_ID)

    for hijo in list(canal):
        canal.remove(hijo)

    ET.SubElement(
        canal,
        "display-name",
        {"lang": "es"}
    ).text = CANAL_NOMBRE

    ET.SubElement(
        canal,
        "icon",
        {"src": LOGO}
    )

    # Actualizar referencias al ID antiguo.
    for programa in tv.findall("programme"):

        if programa.get("channel") == CANAL_ID_ANTERIOR:
            programa.set("channel", CANAL_ID)

    return tv


# =====================================================
# CREAR PROGRAMA XMLTV
# =====================================================

def crear_programa(tv, datos, fin):

    atributos = {
        "start": formato_fecha(datos["inicio"]),
        "channel": CANAL_ID
    }

    # No inventar una hora de finalización.
    if fin is not None:
        atributos["stop"] = formato_fecha(fin)

    elemento = ET.SubElement(
        tv,
        "programme",
        atributos
    )

    ET.SubElement(
        elemento,
        "title",
        {"lang": "es"}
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
            elemento,
            "desc",
            {"lang": "es"}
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
# ACTUALIZAR XML
# =====================================================

def actualizar_xml(tv, resultados):

    fechas_correctas = set(resultados.keys())

    # Solo borrar los registros de fechas que se
    # pudieron consultar y extraer correctamente.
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

    # Insertar la nueva programación.
    for fecha in sorted(resultados):

        programas = resultados[fecha]

        for indice, programa in enumerate(programas):

            fin = None

            # Calcular el final con el siguiente programa
            # del mismo día, nunca con otro día.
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

    # Ordenar todos los programas por fecha y hora.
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
# GUARDAR XML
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

    print("XML guardado correctamente.")


# =====================================================
# PROCESO PRINCIPAL
# =====================================================

def main():

    print("=" * 55)
    print("DISNEY MULTICOUNTRY")
    print("PRIMERA ETAPA: 01 AL 08 DE DICIEMBRE")
    print("=" * 55)

    print("Fecha inicial:", FECHA_INICIAL)
    print("Días de búsqueda:", DIAS_BUSQUEDA)

    tv = cargar_xml()

    resultados = {}

    dias_correctos = 0
    dias_sin_datos = 0
    dias_con_error = 0

    for numero in range(DIAS_BUSQUEDA):

        fecha = FECHA_INICIAL + timedelta(days=numero)

        html = consultar_mitv(fecha)

        if html is None:

            dias_sin_datos += 1

            print(
                "Se conservan los registros anteriores de",
                fecha
            )

            continue

        programas = extraer_programas(
            html,
            fecha
        )

        if programas is None:

            dias_con_error += 1

            print(
                "No se actualizará esta fecha:",
                fecha
            )

            continue

        resultados[fecha] = programas
        dias_correctos += 1

        time.sleep(0.5)

    if not resultados:

        print("\nNo hubo fechas válidas.")
        print("El XML anterior permanece sin cambios.")
        return

    insertados = actualizar_xml(
        tv,
        resultados
    )

    guardar_xml(tv)

    print("\n" + "=" * 55)
    print("RESUMEN FINAL")
    print("=" * 55)

    print("Fechas consultadas:", DIAS_BUSQUEDA)
    print("Días actualizados:", dias_correctos)
    print("Días sin datos:", dias_sin_datos)
    print("Días con errores:", dias_con_error)
    print("Programas insertados:", insertados)
    print("Archivo:", ARCHIVO_XML)

    print(
        "\nLos días que no se actualizaron "
        "conservaron sus registros anteriores."
    )

    print("Proceso finalizado.")


if __name__ == "__main__":
    main()
