import re
import time
import json
import unicodedata
import requests
import xml.etree.ElementTree as ET

from difflib import SequenceMatcher
from bs4 import BeautifulSoup
from datetime import datetime, timedelta, time as dt_time
from zoneinfo import ZoneInfo
from pathlib import Path


# =====================================================
# CONFIGURACIÓN DISNEY MULTICOUNTRY
# =====================================================

BASE = "https://mi.tv"
PAIS = "co"
CANAL_URI = "disney-multicountry"

CANAL = "DCLA.multicountry"
NOMBRE = "Disney Channel Multicountry"

LOGO = (
    "https://upload.wikimedia.org/wikipedia/commons/"
    "3/38/Disney_channel_2019.png"
)

ZONA = ZoneInfo("America/Guayaquil")
OFFSET = -300  # Ecuador UTC-05

ARCHIVO = Path("disney_multicountry.xml")

# Fecha inicial fija
FECHA_INICIO = datetime(2026, 11, 25).date()

# Máximo de días a consultar, incluyendo el día inicial
MAX_DIAS_BUSQUEDA = 7


# =====================================================
# CONFIGURACIÓN TVMAZE
# =====================================================

TVMAZE_BASE = "https://api.tvmaze.com"
TVMAZE_SHOW_SEARCH = "Phineas and Ferb"

TVMAZE_CACHE_FILE = Path("tvmaze_phineas_episodes.json")

# Coincidencia conservadora para evitar corregir episodios equivocados
TVMAZE_MATCH_THRESHOLD = 0.88

PHINEAS_ALIASES = {
    "phineas y ferb",
    "phineas and ferb",
    "phineas ferb"
}


# =====================================================
# SESIÓN HTTP
# =====================================================

SESION = requests.Session()

SESION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;"
        "q=0.9,*/*;q=0.8"
    ),
    "Referer": (
        "https://mi.tv/co/canales/disney-multicountry"
    ),
})


# =====================================================
# UTILIDADES
# =====================================================

def limpiar(valor):
    if not valor:
        return ""

    return re.sub(r"\s+", " ", str(valor)).strip()


def normalizar(valor):
    valor = limpiar(valor).lower()

    valor = unicodedata.normalize("NFD", valor)

    valor = "".join(
        c for c in valor
        if unicodedata.category(c) != "Mn"
    )

    valor = re.sub(r"[^a-z0-9]+", " ", valor)

    return re.sub(r"\s+", " ", valor).strip()


def obtener_json(url, params=None, timeout=35, intentos=4):

    for intento in range(intentos):

        try:
            respuesta = SESION.get(
                url,
                params=params,
                timeout=timeout
            )

            respuesta.raise_for_status()

            return respuesta.json()

        except Exception as error:

            print(
                f"Error API/HTTP ({intento + 1}/{intentos}): "
                f"{error}"
            )

            if intento < intentos - 1:
                time.sleep(2 + intento)

    return None


# =====================================================
# TVMAZE: CACHÉ DE EPISODIOS
# =====================================================

def cargar_cache_tvmaze():

    if TVMAZE_CACHE_FILE.exists():

        try:

            datos = json.loads(
                TVMAZE_CACHE_FILE.read_text(
                    encoding="utf-8"
                )
            )

            if isinstance(datos, list) and datos:

                print(
                    "TVMaze: episodios cargados desde caché "
                    f"({len(datos)})."
                )

                return datos

        except Exception as error:

            print(
                "No se pudo leer la caché TVMaze:",
                error
            )

    return None


def guardar_cache_tvmaze(episodios):

    try:

        TVMAZE_CACHE_FILE.write_text(
            json.dumps(
                episodios,
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )

    except Exception as error:

        print(
            "No se pudo guardar caché TVMaze:",
            error
        )


# =====================================================
# TVMAZE: OBTENER EPISODIOS
# =====================================================

def obtener_episodios_tvmaze():

    cache = cargar_cache_tvmaze()

    if cache:
        return cache

    # Buscar la serie
    resultados = obtener_json(
        f"{TVMAZE_BASE}/search/shows",
        params={"q": TVMAZE_SHOW_SEARCH}
    )

    if not resultados:

        print(
            "TVMaze no respondió a la búsqueda. "
            "Se conservarán los datos de Mi.tv."
        )

        return []

    elegido = None

    for resultado in resultados:

        nombre = normalizar(
            resultado.get("show", {}).get("name", "")
        )

        if nombre == normalizar(TVMAZE_SHOW_SEARCH):

            elegido = resultado.get("show")
            break

    if elegido is None and resultados:

        elegido = resultados[0].get("show")

    if not elegido or not elegido.get("id"):

        print(
            "No se pudo identificar Phineas and Ferb "
            "en TVMaze."
        )

        return []

    show_id = elegido["id"]

    print(
        f"TVMaze: serie identificada como "
        f"{elegido.get('name')} (ID {show_id})."
    )

    # Obtener la lista de episodios
    episodios = obtener_json(
        f"{TVMAZE_BASE}/shows/{show_id}/episodes"
    )

    if not isinstance(episodios, list) or not episodios:

        print(
            "TVMaze no entregó episodios. "
            "Se conservarán los datos de Mi.tv."
        )

        return []

    guardar_cache_tvmaze(episodios)

    print(
        f"TVMaze: {len(episodios)} episodios descargados."
    )

    return episodios


# =====================================================
# TVMAZE: IDENTIFICAR PHINEAS Y FERB
# =====================================================

def es_phineas_ferb(programa):

    nombre = normalizar(programa)

    return any(
        alias in nombre
        for alias in PHINEAS_ALIASES
    )


def extraer_titulo_episodio(subtitulo):

    if not subtitulo:
        return ""

    patron = re.search(
        r"temporada\s+\d+\s+episodio\s+\d+"
        r"\s*[-–:]\s*(.+)$",
        subtitulo,
        flags=re.IGNORECASE
    )

    if patron:

        return limpiar(patron.group(1))

    # Si no trae numeración, usar el subtítulo
    # como posible título del episodio.
    if not re.search(
        r"temporada\s+\d+|episodio\s+\d+",
        subtitulo,
        re.IGNORECASE
    ):

        return limpiar(subtitulo)

    return ""


def buscar_episodio_tvmaze(
    titulo_mitv,
    episodios
):

    buscado = normalizar(titulo_mitv)

    if not buscado or not episodios:
        return None

    # Coincidencia exacta
    for episodio in episodios:

        nombre = normalizar(
            episodio.get("name", "")
        )

        if nombre == buscado:
            return episodio

    # Coincidencia aproximada
    mejor = None
    mejor_puntaje = 0.0

    for episodio in episodios:

        nombre = normalizar(
            episodio.get("name", "")
        )

        if not nombre:
            continue

        puntaje = SequenceMatcher(
            None,
            buscado,
            nombre
        ).ratio()

        if buscado in nombre or nombre in buscado:

            puntaje = max(
                puntaje,
                0.90
            )

        if puntaje > mejor_puntaje:

            mejor_puntaje = puntaje
            mejor = episodio

    if (
        mejor
        and mejor_puntaje >= TVMAZE_MATCH_THRESHOLD
    ):

        print(
            f"TVMaze match: '{titulo_mitv}' -> "
            f"'{mejor.get('name')}' "
            f"(similaridad {mejor_puntaje:.2f})"
        )

        return mejor

    print(
        "TVMaze sin coincidencia segura para:",
        titulo_mitv
    )

    return None


# =====================================================
# TVMAZE: CORREGIR EPISODIOS
# =====================================================

def corregir_phineas_ferb(
    programa,
    episodios_tvmaze
):

    if not es_phineas_ferb(
        programa.get("titulo", "")
    ):

        return programa

    if not episodios_tvmaze:
        return programa

    titulo_mitv = extraer_titulo_episodio(
        programa.get("subtitulo", "")
    )

    if not titulo_mitv:
        return programa

    episodio_tvmaze = buscar_episodio_tvmaze(
        titulo_mitv,
        episodios_tvmaze
    )

    if not episodio_tvmaze:
        return programa

    temporada = episodio_tvmaze.get("season")
    numero = episodio_tvmaze.get("number")

    titulo_oficial = limpiar(
        episodio_tvmaze.get("name", "")
    )

    if (
        temporada is None
        or numero is None
        or not titulo_oficial
    ):

        return programa

    # Se reemplaza la numeración incorrecta de Mi.tv
    # por la numeración del listado de TVMaze.
    programa["temporada"] = str(temporada)
    programa["episodio"] = str(numero)
    programa["titulo_episodio"] = titulo_oficial

    programa["episodio_corregido_tvmaze"] = True

    print(
        f"Episodio corregido: Temporada {temporada} "
        f"Episodio {numero} - {titulo_oficial}"
    )

    return programa


# =====================================================
# DESCARGA DE MI.TV
# =====================================================

def obtener_html(fecha):

    url = (
        f"{BASE}/{PAIS}/async/channel/{CANAL_URI}/"
        f"{fecha.strftime('%Y-%m-%d')}/{OFFSET}"
    )

    for intento in range(4):

        try:

            respuesta = SESION.get(
                url,
                timeout=40
            )

            # 404: Mi.tv no tiene esa fecha disponible.
            if respuesta.status_code == 404:

                print(
                    f"Fecha no disponible en Mi.tv: {fecha}"
                )

                return "NO_DATA"

            respuesta.raise_for_status()

            if not respuesta.text.strip():

                raise RuntimeError(
                    "Mi.tv devolvió una respuesta vacía."
                )

            return respuesta.text

        except Exception as error:

            print(
                f"Error de conexión ({intento + 1}/4): "
                f"{error}"
            )

            if intento < 3:
                time.sleep(3)

    return None


# =====================================================
# EXTRACCIÓN DE PROGRAMACIÓN
# =====================================================

def extraer_programas(html, fecha):

    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    lista = soup.select_one(
        "ul.broadcasts"
    )

    if lista is not None:

        elementos = lista.find_all(
            "li",
            recursive=False
        )

    else:

        elementos = soup.find_all("li")

    programas = []

    ultimo_inicio = None
    dia_actual = fecha

    for item in elementos:

        clases = item.get("class", [])

        # Ignorar publicidad
        if "native" in clases:
            continue

        hora_elemento = item.select_one(".time")
        titulo_elemento = item.select_one("h2")

        if (
            hora_elemento is None
            or titulo_elemento is None
        ):

            continue

        hora_texto = limpiar(
            hora_elemento.get_text(
                " ",
                strip=True
            )
        )

        coincidencia = re.search(
            r"\b(\d{1,2}):(\d{2})\b",
            hora_texto
        )

        if not coincidencia:
            continue

        hora = int(
            coincidencia.group(1)
        )

        minuto = int(
            coincidencia.group(2)
        )

        if hora > 23 or minuto > 59:
            continue

        # Detectar cambio de día al cruzar medianoche
        if ultimo_inicio is not None:

            hora_anterior = (
                ultimo_inicio.hour * 60
                + ultimo_inicio.minute
            )

            hora_nueva = (
                hora * 60
                + minuto
            )

            if hora_nueva < hora_anterior:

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

        titulo = limpiar(
            titulo_elemento.get_text(
                " ",
                strip=True
            )
        )

        subtitulo_elemento = item.select_one(
            ".sub-title"
        )

        sinopsis_elemento = item.select_one(
            ".synopsis"
        )

        enlace = item.select_one(
            "a[href]"
        )

        subtitulo = (
            limpiar(
                subtitulo_elemento.get_text(
                    " ",
                    strip=True
                )
            )
            if subtitulo_elemento
            else ""
        )

        sinopsis = (
            limpiar(
                sinopsis_elemento.get_text(
                    " ",
                    strip=True
                )
            )
            if sinopsis_elemento
            else ""
        )

        url_programa = (
            enlace.get("href", "")
            if enlace
            else ""
        )

        temporada = ""
        episodio = ""
        titulo_episodio = ""

        # Detectar información de episodio que trae Mi.tv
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
            "url": url_programa,
            "episodio_corregido_tvmaze": False,
        })

    return programas


# =====================================================
# CONSTRUCCIÓN XMLTV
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


# =====================================================
# DESCRIPCIÓN COMPLETA DEL EPISODIO
# =====================================================

def agregar_descripcion_episodio(
    nodo,
    datos
):

    temporada = datos["temporada"]
    episodio = datos["episodio"]

    titulo_episodio = datos[
        "titulo_episodio"
    ]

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

    # Formato completo solicitado
    if identificacion and titulo_episodio:

        partes.append(
            f"{identificacion} - {titulo_episodio}"
        )

    elif identificacion:

        partes.append(
            identificacion
        )

    elif titulo_episodio:

        partes.append(
            titulo_episodio
        )

    # Sinopsis original de Mi.tv
    if sinopsis:

        partes.append(
            sinopsis
        )

    if not partes:
        return

    descripcion = ET.SubElement(
        nodo,
        "desc"
    )

    descripcion.set(
        "lang",
        "es"
    )

    descripcion.text = "\n".join(
        partes
    )


# =====================================================
# CREAR NODO DE PROGRAMACIÓN
# =====================================================

def crear_nodo_programa(
    datos,
    final
):

    inicio = datos["inicio"]

    if final <= inicio:
        return None

    nodo = ET.Element(
        "programme",
        {
            "start": fecha_xml(inicio),
            "stop": fecha_xml(final),
            "channel": CANAL,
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

        elemento_episodio = ET.SubElement(
            nodo,
            "episode-num"
        )

        elemento_episodio.text = " ".join(
            partes
        )

    return nodo


# =====================================================
# CARGAR XML ANTERIOR
# =====================================================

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
# ACTUALIZACIÓN DEL CANAL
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

    nombres = canal.findall(
        "display-name"
    )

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

    iconos = canal.findall(
        "icon"
    )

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


# =====================================================
# FUNCIONES AUXILIARES XML
# =====================================================

def obtener_inicio_xml(nodo):

    try:

        inicio = datetime.strptime(
            nodo.get("start", ""),
            "%Y%m%d%H%M%S %z"
        )

        return inicio.astimezone(
            ZONA
        )

    except (
        ValueError,
        TypeError
    ):

        return None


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

    limite = (
        medianoche
        + timedelta(days=MAX_DIAS_BUSQUEDA)
    )

    fechas_objetivo = [
        fecha_inicio + timedelta(days=d)
        for d in range(MAX_DIAS_BUSQUEDA)
    ]

    print("=" * 58)
    print(
        "GENERADOR EPG DISNEY MULTICOUNTRY - MI.TV"
    )
    print("=" * 58)

    print(
        "Fecha inicial:",
        fecha_inicio
    )

    print(
        "Máximo de días:",
        MAX_DIAS_BUSQUEDA
    )

    print(
        "Zona horaria: Ecuador UTC-05:00"
    )

    print(
        "Última fecha prevista:",
        fecha_inicio
        + timedelta(days=MAX_DIAS_BUSQUEDA - 1)
    )

    # TVMaze es opcional.
    # Si falla, se conserva la información de Mi.tv.
    episodios_tvmaze = (
        obtener_episodios_tvmaze()
    )

    todos = []

    fechas_actualizables = set()
    fechas_vacias = []
    fechas_error = []

    fecha_ultima_disponible = None

    # Consultar hasta un máximo de 7 días
    for fecha in fechas_objetivo:

        fecha_texto = fecha.strftime(
            "%Y-%m-%d"
        )

        print(
            f"\nConsultando Mi.tv: {fecha_texto}"
        )

        html = obtener_html(
            fecha
        )

        # 404 significa que Mi.tv no ofrece datos para ese día.
        if html == "NO_DATA":

            fechas_vacias.append(
                fecha_texto
            )

            print(
                "Mi.tv indicó fecha no disponible. "
                "Se detiene la búsqueda."
            )

            break

        # Error de conexión: conservar programación anterior.
        if html is None:

            fechas_error.append(
                fecha_texto
            )

            print(
                "No se recibió HTML válido. "
                "Se conserva la programación previa."
            )

            continue

        try:

            soup = BeautifulSoup(
                html,
                "html.parser"
            )

            lista = soup.select_one(
                "ul.broadcasts"
            )

            if lista is None:

                if soup.find("li"):

                    registros = extraer_programas(
                        html,
                        fecha
                    )

                else:

                    raise RuntimeError(
                        "Respuesta sin estructura de programación."
                    )

            else:

                elementos = lista.find_all(
                    "li",
                    recursive=False
                )

                elementos_validos = [
                    item
                    for item in elementos
                    if "native"
                    not in item.get("class", [])
                ]

                # Si el día no tiene programas,
                # detener las consultas.
                if not elementos_validos:

                    fechas_vacias.append(
                        fecha_texto
                    )

                    print(
                        "Mi.tv no tiene programación "
                        "para este día. Se detiene."
                    )

                    break

                registros = extraer_programas(
                    html,
                    fecha
                )

            print(
                "Programas encontrados:",
                len(registros)
            )

            if registros:

                fecha_ultima_disponible = fecha

                todos.extend(
                    registros
                )

                fechas_actualizables.add(
                    fecha
                )

                # Corregir Phineas y Ferb con TVMaze.
                for programa in registros:

                    corregir_phineas_ferb(
                        programa,
                        episodios_tvmaze
                    )

            else:

                fechas_vacias.append(
                    fecha_texto
                )

                print(
                    "Sin programas interpretables. "
                    "Se conserva el XML anterior."
                )

                break

        except Exception as error:

            fechas_error.append(
                fecha_texto
            )

            print(
                "Error interpretando programación:",
                error
            )

        time.sleep(0.4)

    # Si no se obtuvo programación nueva,
    # no modificar el XML existente.
    if not fechas_actualizables:

        print(
            "\nACTUALIZACIÓN CANCELADA: "
            "no hubo programación nueva válida."
        )

        print(
            "El XML anterior se conserva sin cambios."
        )

        return

    # Eliminar duplicados por hora de inicio.
    unicos = {}

    for programa in todos:

        clave = programa["inicio"]

        if clave not in unicos:

            unicos[clave] = programa

    programas = sorted(
        unicos.values(),
        key=lambda p: p["inicio"]
    )

    # Cargar XML anterior
    root = cargar_xml()

    # Conservar horarios de días que no se actualizaron.
    inicios_conservados = []

    for nodo in root.findall(
        "programme"
    ):

        if nodo.get("channel") != CANAL:
            continue

        inicio = obtener_inicio_xml(
            nodo
        )

        if (
            inicio is not None
            and inicio.date()
            not in fechas_actualizables
        ):

            inicios_conservados.append(
                inicio
            )

    inicios_nuevos = [
        programa["inicio"]
        for programa in programas
    ]

    nuevos_nodos = []
    sin_final = 0

    # Crear nuevos nodos XMLTV.
    for programa in programas:

        inicio = programa["inicio"]

        if (
            inicio < medianoche
            or inicio >= limite
        ):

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

        # No inventar duración si no existe
        # un programa posterior para calcularla.
        if not candidatos:

            sin_final += 1

            continue

        final = min(
            candidatos
        )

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
            "No se generaron programas con "
            "horarios completos."
        )

        print(
            "El XML anterior se conserva."
        )

        return

    # =================================================
    # ACTUALIZAR HORARIOS SIN BORRAR DÍAS ANTERIORES
    # =================================================

    eliminados = 0

    for nodo in list(
        root.findall("programme")
    ):

        if nodo.get("channel") != CANAL:
            continue

        inicio = obtener_inicio_xml(
            nodo
        )

        # SOLO reemplazar los días que se extrajeron
        # correctamente. Los demás quedan intactos.
        if (
            inicio is not None
            and inicio.date()
            in fechas_actualizables
        ):

            root.remove(
                nodo
            )

            eliminados += 1

    # Insertar la nueva programación.
    # Si Mi.tv cambió un horario, el viejo ya fue retirado
    # y aquí se agrega el horario actualizado.
    for nodo in nuevos_nodos:

        root.append(
            nodo
        )

    # Actualizar canal y logo
    actualizar_canal(
        root
    )

    # Ordenar cronológicamente
    nodos = root.findall(
        "programme"
    )

    for nodo in nodos:

        root.remove(
            nodo
        )

    for nodo in sorted(
        nodos,
        key=lambda p: (
            p.get("start", ""),
            p.get("channel", "")
        )
    ):

        root.append(
            nodo
        )

    # =================================================
    # GUARDAR XML DE FORMA SEGURA
    # =================================================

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

    # Reemplazo atómico del archivo
    temporal.replace(
        ARCHIVO
    )

    # =================================================
    # RESUMEN
    # =================================================

    print("\n" + "=" * 58)
    print(
        "EXTRACCIÓN MULTICOUNTRY TERMINADA"
    )

    print(
        "Días actualizados:",
        len(fechas_actualizables)
    )

    for fecha_actualizada in sorted(
        fechas_actualizables
    ):

        print(
            "  Actualizada:",
            fecha_actualizada
        )

    print(
        "Días sin programación:",
        len(fechas_vacias)
    )

    for fecha_vacia in fechas_vacias:

        print(
            "  Sin datos:",
            fecha_vacia
        )

    print(
        "Días con errores:",
        len(fechas_error)
    )

    for fecha_error in fechas_error:

        print(
            "  Error:",
            fecha_error
        )

    print(
        "Último día con programación:",
        fecha_ultima_disponible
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
        "ID del canal:",
        CANAL
    )

    print(
        "XML generado:",
        ARCHIVO
    )

    print(
        "Caché TVMaze:",
        TVMAZE_CACHE_FILE
    )

    print("=" * 58)


# =====================================================
# EJECUCIÓN
# =====================================================

if __name__ == "__main__":
    main()
