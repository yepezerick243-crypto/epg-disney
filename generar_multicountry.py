

import re
import time
import requests
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from datetime import datetime, timedelta, time as dt_time
from zoneinfo import ZoneInfo
from pathlib import Path


# =====================================================
# CONFIGURACIÓN
# =====================================================

BASE = "https://mi.tv"
PAIS = "co"
CANAL_URI = "disney-multicountry"

CANAL = "DCLA.multicountry"
NOMBRE = "Disney Channel Multicountry"

URL_CANAL = (
    "https://mi.tv/co/canales/disney-multicountry"
)

LOGO = (
    "https://upload.wikimedia.org/wikipedia/commons/"
    "3/38/Disney_channel_2019.png"
)

ZONA = ZoneInfo("America/Guayaquil")
OFFSET = -300

ARCHIVO = Path("disney_multicountry.xml")

# Fecha inicial fija solicitada
FECHA_INICIO = datetime(2026, 11, 25).date()

# Máximo de días que se actualizarán
MAX_DIAS = 7

SESION = requests.Session()

SESION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,"
        "application/xml;q=0.9,*/*;q=0.8"
    ),
    "Referer": URL_CANAL,
})


# =====================================================
# DESCARGA DE MI.TV
# =====================================================

def obtener_html(fecha):

    fecha_texto = fecha.strftime("%Y-%m-%d")

    url = (
        f"{BASE}/{PAIS}/async/channel/"
        f"{CANAL_URI}/{fecha_texto}/{OFFSET}"
    )

    print("URL:", url)

    for intento in range(4):

        try:

            respuesta = SESION.get(
                url,
                timeout=40
            )

            if respuesta.status_code == 404:

                print("Fecha no disponible:", fecha_texto)

                return "NO_DATA"

            respuesta.raise_for_status()

            if not respuesta.text.strip():

                raise RuntimeError(
                    "Mi.tv devolvió una respuesta vacía."
                )

            return respuesta.text

        except Exception as error:

            print(
                f"Error de conexión "
                f"({intento + 1}/4): {error}"
            )

            if intento < 3:
                time.sleep(3)

    return "ERROR"


# =====================================================
# LIMPIEZA DE TEXTO
# =====================================================

def limpiar(valor):

    if not valor:
        return ""

    return re.sub(
        r"\s+",
        " ",
        str(valor)
    ).strip()


# =====================================================
# EXTRACCIÓN DE HORARIOS
# =====================================================

def buscar_hora(elemento):

    selectores = [
        ".time",
        "time",
        "[class*='time']",
        "[class*='hour']"
    ]

    for selector in selectores:

        encontrado = elemento.select_one(selector)

        if encontrado:

            texto = limpiar(
                encontrado.get_text(" ", strip=True)
            )

            coincidencia = re.search(
                r"\b(\d{1,2}):(\d{2})\b",
                texto
            )

            if coincidencia:
                return coincidencia.group(0)

            atributo = encontrado.get("datetime", "")

            coincidencia = re.search(
                r"\b(\d{1,2}):(\d{2})\b",
                atributo
            )

            if coincidencia:
                return coincidencia.group(0)

    texto_completo = limpiar(
        elemento.get_text(" ", strip=True)
    )

    coincidencia = re.search(
        r"\b(\d{1,2}):(\d{2})\b",
        texto_completo
    )

    if coincidencia:
        return coincidencia.group(0)

    return ""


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

            titulo = limpiar(
                encontrado.get_text(" ", strip=True)
            )

            if titulo:
                return titulo

    # Alternativa: buscar el enlace principal
    enlace = elemento.select_one("a[href]")

    if enlace:

        titulo = limpiar(
            enlace.get_text(" ", strip=True)
        )

        titulo = re.sub(
            r"\b\d{1,2}:\d{2}\b",
            "",
            titulo
        ).strip()

        if titulo:
            return titulo

    return ""


def extraer_programas(html, fecha):

    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    # Buscar primero la estructura habitual de Mi.tv
    contenedores = soup.select(
        "ul.broadcasts, .broadcasts"
    )

    elementos = []

    if contenedores:

        for contenedor in contenedores:

            elementos.extend(
                contenedor.find_all(
                    ["li", "article", "div"],
                    recursive=False
                )
            )

    else:

        # Estructura alternativa
        elementos = soup.find_all("li")

    # Evitar repetir elementos
    elementos_unicos = []
    vistos = set()

    for elemento in elementos:

        identificador = id(elemento)

        if identificador not in vistos:

            vistos.add(identificador)
            elementos_unicos.append(elemento)

    programas = []

    ultimo_inicio = None
    dia_actual = fecha

    for item in elementos_unicos:

        hora_texto = buscar_hora(item)

        if not hora_texto:
            continue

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

        titulo = buscar_titulo(item)

        if not titulo:
            continue

        # Excluir anuncios sin horario de programación
        clases = item.get("class", [])

        if "native" in clases:
            continue

        if ultimo_inicio is not None:

            anterior = (
                ultimo_inicio.hour * 60
                + ultimo_inicio.minute
            )

            nuevo = hora * 60 + minuto

            if nuevo < anterior:
                dia_actual += timedelta(days=1)

        inicio = datetime.combine(
            dia_actual,
            dt_time(
                hour=hora,
                minute=minuto
            ),
            tzinfo=ZONA
        )

        ultimo_inicio = inicio

        # Subtítulo
        subtitulo_elemento = item.select_one(
            ".sub-title, [class*='sub-title']"
        )

        subtitulo = (
            limpiar(
                subtitulo_elemento.get_text(
                    " ",
                    strip=True
                )
            )
            if subtitulo_elemento else ""
        )

        # Sinopsis original de Mi.tv
        sinopsis_elemento = item.select_one(
            ".synopsis, [class*='synopsis']"
        )

        sinopsis = (
            limpiar(
                sinopsis_elemento.get_text(
                    " ",
                    strip=True
                )
            )
            if sinopsis_elemento else ""
        )

        enlace = item.select_one("a[href]")

        url_programa = (
            enlace.get("href", "")
            if enlace else ""
        )

        temporada = ""
        episodio = ""
        titulo_episodio = ""

        patron = re.search(
            r"temporada\s+(\d+)\s+episodio\s+(\d+)"
            r"(?:\s*[-–:]\s*(.*))?",
            subtitulo,
            flags=re.IGNORECASE
        )

        if patron:

            temporada = patron.group(1)
            episodio = patron.group(2)

            titulo_episodio = limpiar(
                patron.group(3) or ""
            )

        programas.append({

            "inicio": inicio,
            "titulo": titulo,
            "subtitulo": subtitulo,
            "titulo_episodio": titulo_episodio,
            "sinopsis": sinopsis,
            "temporada": temporada,
            "episodio": episodio,
            "url": url_programa

        })

    # Diagnóstico cuando no se encuentran programas
    if not programas:

        print("Diagnóstico de Mi.tv:")
        print(
            "Contenedores broadcasts:",
            len(contenedores)
        )

        print(
            "Elementos LI encontrados:",
            len(soup.find_all("li"))
        )

        print(
            "Elementos con horario:",
            len([
                x for x in soup.find_all(
                    ["li", "article", "div"]
                )
                if buscar_hora(x)
            ])
        )

        print(
            "Fragmento recibido:",
            limpiar(soup.get_text(" ", strip=True))[:500]
        )

    return programas


# =====================================================
# XMLTV
# =====================================================

def fecha_xml(instante):

    return instante.strftime(
        "%Y%m%d%H%M%S %z"
    )


def agregar_texto(
    padre,
    etiqueta,
    valor,
    idioma="es"
):

    valor = limpiar(valor)

    if not valor:
        return None

    elemento = ET.SubElement(
        padre,
        etiqueta
    )

    elemento.text = valor

    if idioma:
        elemento.set("lang", idioma)

    return elemento


def agregar_descripcion_episodio(nodo, datos):

    temporada = datos["temporada"]
    episodio = datos["episodio"]
    titulo_episodio = datos["titulo_episodio"]
    sinopsis = datos["sinopsis"]

    partes = []

    if temporada and episodio:

        identificacion = (
            f"Temporada {temporada} "
            f"Episodio {episodio}"
        )

    elif temporada:

        identificacion = (
            f"Temporada {temporada}"
        )

    elif episodio:

        identificacion = (
            f"Episodio {episodio}"
        )

    else:

        identificacion = ""

    if identificacion and titulo_episodio:

        partes.append(
            f"{identificacion} - {titulo_episodio}"
        )

    elif identificacion:

        partes.append(identificacion)

    elif titulo_episodio:

        partes.append(titulo_episodio)

    if sinopsis:
        partes.append(sinopsis)

    if not partes:
        return

    descripcion = ET.SubElement(
        nodo,
        "desc"
    )

    descripcion.set("lang", "es")

    descripcion.text = "\n".join(partes)


def crear_nodo_programa(datos, final):

    inicio = datos["inicio"]

    if final <= inicio:
        return None

    nodo = ET.Element(
        "programme",
        {
            "start": fecha_xml(inicio),
            "stop": fecha_xml(final),
            "channel": CANAL
        }
    )

    agregar_texto(
        nodo,
        "title",
        datos["titulo"]
    )

    agregar_descripcion_episodio(
        nodo,
        datos
    )

    temporada = datos["temporada"]
    episodio = datos["episodio"]

    if temporada or episodio:

        partes = []

        if temporada:
            partes.append(
                f"Temporada {temporada}"
            )

        if episodio:
            partes.append(
                f"Episodio {episodio}"
            )

        elemento = ET.SubElement(
            nodo,
            "episode-num"
        )

        elemento.text = " ".join(partes)

    return nodo


# =====================================================
# CANAL
# =====================================================

def actualizar_canal(root):

    canal = next(
        (
            elemento
            for elemento in root.findall("channel")
            if elemento.get("id") == CANAL
        ),
        None
    )

    if canal is None:

        canal = ET.SubElement(
            root,
            "channel",
            {"id": CANAL}
        )

    nombres = canal.findall("display-name")

    if nombres:

        nombres[0].text = NOMBRE

        for extra in nombres[1:]:
            canal.remove(extra)

    else:

        agregar_texto(
            canal,
            "display-name",
            NOMBRE,
            None
        )

    iconos = canal.findall("icon")

    if iconos:

        iconos[0].set(
            "src",
            LOGO
        )

        for extra in iconos[1:]:
            canal.remove(extra)

    else:

        ET.SubElement(
            canal,
            "icon",
            {"src": LOGO}
        )


def cargar_xml():

    if ARCHIVO.exists():

        try:

            root = ET.parse(
                ARCHIVO
            ).getroot()

            if root.tag == "tv":

                actualizar_canal(root)

                return root

        except ET.ParseError:

            print(
                "XML anterior dañado. "
                "Se creará uno nuevo."
            )

    root = ET.Element(
        "tv",
        {
            "generator-info-name":
            "EPG Disney Multicountry mi.tv"
        }
    )

    actualizar_canal(root)

    return root


# =====================================================
# FUNCIONES AUXILIARES
# =====================================================

def obtener_inicio_xml(nodo):

    try:

        inicio = datetime.strptime(
            nodo.get("start", ""),
            "%Y%m%d%H%M%S %z"
        )

        return inicio.astimezone(ZONA)

    except (ValueError, TypeError):

        return None


def guardar_xml(root):

    ET.indent(
        root,
        space="    "
    )

    temporal = ARCHIVO.with_suffix(
        ARCHIVO.suffix + ".tmp"
    )

    ET.ElementTree(root).write(
        temporal,
        encoding="utf-8",
        xml_declaration=True
    )

    temporal.replace(ARCHIVO)


# =====================================================
# PROCESO PRINCIPAL
# =====================================================

def main():

    fecha_inicio = FECHA_INICIO

    medianoche = datetime.combine(
        fecha_inicio,
        dt_time.min,
        tzinfo=ZONA
    )

    limite = medianoche + timedelta(
        days=MAX_DIAS
    )

    fechas_objetivo = [
        fecha_inicio + timedelta(days=i)
        for i in range(MAX_DIAS)
    ]

    # Día adicional para calcular el final del último programa
    fecha_adicional = (
        fecha_inicio + timedelta(days=MAX_DIAS)
    )

    fechas_consulta = (
        fechas_objetivo + [fecha_adicional]
    )

    print("=" * 58)
    print("GENERADOR EPG DISNEY MULTICOUNTRY - MI.TV")
    print("=" * 58)

    print("Canal:", NOMBRE)
    print("País:", PAIS)
    print("URL:", URL_CANAL)
    print("Fecha inicial:", fecha_inicio)
    print("Máximo de días:", MAX_DIAS)
    print("Zona horaria: Ecuador UTC-05:00")
    print("Última fecha prevista:", fechas_objetivo[-1])

    todos = []
    fechas_actualizables = set()
    fechas_vacias = []
    fechas_error = []

    for fecha in fechas_consulta:

        fecha_texto = fecha.strftime(
            "%Y-%m-%d"
        )

        print(
            "\nConsultando Mi.tv:",
            fecha_texto
        )

        html = obtener_html(fecha)

        if html == "NO_DATA":

            print(
                "Mi.tv no ofrece datos para esta fecha."
            )

            # No seguir consultando fechas posteriores
            break

        if html == "ERROR":

            fechas_error.append(fecha_texto)

            print(
                "Error de descarga. "
                "Se conserva la información anterior."
            )

            continue

        try:

            registros = extraer_programas(
                html,
                fecha
            )

            print(
                "Programas encontrados:",
                len(registros)
            )

            if registros:

                todos.extend(registros)

                if fecha in fechas_objetivo:

                    fechas_actualizables.add(
                        fecha
                    )

            else:

                soup = BeautifulSoup(
                    html,
                    "html.parser"
                )

                # Una respuesta con estructura desconocida
                # no se considera un día vacío válido.
                if (
                    soup.select_one("ul.broadcasts")
                    is None
                    and not soup.find("li")
                ):

                    raise RuntimeError(
                        "Mi.tv devolvió HTML sin "
                        "estructura reconocible."
                    )

                fechas_error.append(fecha_texto)

                print(
                    "No se pudo interpretar la programación. "
                    "Se conservarán los datos anteriores."
                )

        except Exception as error:

            fechas_error.append(fecha_texto)

            print(
                "Error al interpretar:",
                error
            )

        time.sleep(0.5)

    # =================================================
    # CARGAR XML ANTERIOR
    # =================================================

    root = cargar_xml()

    if not fechas_actualizables:

        print("\n" + "=" * 58)

        print(
            "ACTUALIZACIÓN CANCELADA"
        )

        print(
            "No se encontró programación nueva válida."
        )

        print(
            "El XML anterior se conserva sin cambios."
        )

        # Crear XML inicial si todavía no existe.
        # Así el workflow no falla con git add.
        if not ARCHIVO.exists():

            guardar_xml(root)

            print(
                "Se creó XML inicial con los datos del canal."
            )

        print("=" * 58)

        return

    # =================================================
    # ELIMINAR DUPLICADOS
    # =================================================

    unicos = {}

    for programa in todos:

        clave = programa["inicio"]

        if clave not in unicos:

            unicos[clave] = programa

    programas = sorted(
        unicos.values(),
        key=lambda p: p["inicio"]
    )

    # =================================================
    # CONSERVAR DÍAS ANTERIORES
    # =================================================

    inicios_conservados = []

    for nodo in root.findall("programme"):

        if nodo.get("channel") != CANAL:
            continue

        inicio = obtener_inicio_xml(nodo)

        if inicio is None:
            continue

        if inicio.date() not in fechas_actualizables:

            inicios_conservados.append(
                inicio
            )

    inicios_nuevos = [
        programa["inicio"]
        for programa in programas
    ]

    nuevos_nodos = []
    sin_final = 0

    # =================================================
    # CONSTRUIR PROGRAMAS
    # =================================================

    for programa in programas:

        inicio = programa["inicio"]

        if inicio < medianoche or inicio >= limite:
            continue

        siguientes_nuevos = [
            valor
            for valor in inicios_nuevos
            if valor > inicio
        ]

        final_nuevo = (
            min(siguientes_nuevos)
            if siguientes_nuevos
            else None
        )

        siguientes_conservados = [
            valor
            for valor in inicios_conservados
            if valor > inicio
        ]

        final_conservado = (
            min(siguientes_conservados)
            if siguientes_conservados
            else None
        )

        candidatos = [
            valor
            for valor in (
                final_nuevo,
                final_conservado
            )
            if valor is not None
        ]

        if not candidatos:

            sin_final += 1
            continue

        final = min(candidatos)

        nodo = crear_nodo_programa(
            programa,
            final
        )

        if nodo is not None:

            nuevos_nodos.append(
                nodo
            )

    if not nuevos_nodos:

        print(
            "\nNo se generaron programas "
            "con horarios completos."
        )

        print(
            "El XML anterior se conserva."
        )

        if not ARCHIVO.exists():
            guardar_xml(root)

        return

    # =================================================
    # REEMPLAZAR SOLO LOS DÍAS ACTUALIZADOS
    # =================================================

    eliminados = 0

    for nodo in list(
        root.findall("programme")
    ):

        if nodo.get("channel") != CANAL:
            continue

        inicio = obtener_inicio_xml(nodo)

        if inicio is None:
            continue

        if inicio.date() in fechas_actualizables:

            root.remove(nodo)

            eliminados += 1

    for nodo in nuevos_nodos:

        root.append(nodo)

    actualizar_canal(root)

    # =================================================
    # ORDENAR CRONOLÓGICAMENTE
    # =================================================

    nodos = root.findall("programme")

    for nodo in nodos:
        root.remove(nodo)

    for nodo in sorted(
        nodos,
        key=lambda p: (
            p.get("start", ""),
            p.get("channel", "")
        )
    ):

        root.append(nodo)

    # =================================================
    # GUARDAR XML
    # =================================================

    guardar_xml(root)

    # =================================================
    # RESUMEN
    # =================================================

    print("\n" + "=" * 58)
    print("EXTRACCIÓN TERMINADA")
    print("=" * 58)

    print(
        "Fechas actualizadas:",
        len(fechas_actualizables)
    )

    for fecha in sorted(
        fechas_actualizables
    ):

        print(
            "Actualizada:",
            fecha
        )

    print(
        "Fechas con errores:",
        len(fechas_error)
    )

    for fecha in fechas_error:

        print(
            "Error:",
            fecha
        )

    print(
        "Programas nuevos:",
        len(nuevos_nodos)
    )

    print(
        "Registros antiguos reemplazados:",
        eliminados
    )

    print(
        "Programas sin hora final:",
        sin_final
    )

    print(
        "Programas acumulados:",
        len(root.findall("programme"))
    )

    print(
        "Archivo generado:",
        ARCHIVO
    )

    print(
        "ID del canal:",
        CANAL
    )

    print("=" * 58)


if __name__ == "__main__":

    main()
