
import re
import time
import unicodedata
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
CANAL = "DisneyChannelLatinAmerica.ar@Panregional"
NOMBRE = "Disney Channel"

LOGO = "https://upload.wikimedia.org/wikipedia/commons/3/38/Disney_channel_2019.png"

ZONA = ZoneInfo("America/Guayaquil")
OFFSET = -300

ARCHIVO = Path("disney.xml")
MAX_DIAS = 6

SESION = requests.Session()
SESION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Referer": "https://mi.tv/co/canales/disney-multicountry",
})


# =====================================================
# DÍAS Y MESES
# =====================================================

DIAS_SEMANA = [
    "lunes",
    "martes",
    "miercoles",
    "jueves",
    "viernes",
    "sabado",
    "domingo",
]

MESES = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}


def normalizar(texto):
    texto = unicodedata.normalize("NFD", texto.lower())
    return "".join(
        c for c in texto
        if unicodedata.category(c) != "Mn"
    )


def limpiar(valor):
    if not valor:
        return ""

    return re.sub(r"\s+", " ", str(valor)).strip()


# =====================================================
# DIRECCIONES DE MI.TV
# =====================================================

def obtener_segmento(fecha, fecha_inicio):
    diferencia = (fecha - fecha_inicio).days

    if diferencia == 0:
        return ""

    if diferencia == 1:
        return "manana"

    if 2 <= diferencia <= 6:
        return DIAS_SEMANA[fecha.weekday()]

    raise ValueError(
        "No se ha confirmado el enlace de Mi.tv para esta fecha: "
        + str(fecha)
    )


def construir_url(fecha, fecha_inicio):
    segmento = obtener_segmento(fecha, fecha_inicio)

    if segmento:
        return (
            f"{BASE}/{PAIS}/async/channel/"
            f"{CANAL_URI}/{segmento}/{OFFSET}"
        )

    return (
        f"{BASE}/{PAIS}/async/channel/"
        f"{CANAL_URI}/{OFFSET}"
    )


# =====================================================
# DESCARGA
# =====================================================

def obtener_html(fecha, fecha_inicio):
    url = construir_url(fecha, fecha_inicio)

    print("URL:", url)

    for intento in range(4):
        try:
            respuesta = SESION.get(url, timeout=40)

            if respuesta.status_code == 404:
                print("Fecha no disponible:", fecha)
                return None

            respuesta.raise_for_status()

            if not respuesta.text.strip():
                raise RuntimeError("Respuesta vacía de Mi.tv.")

            return respuesta.text

        except Exception as error:
            print(
                f"Error de conexión ({intento + 1}/4):",
                error
            )

            if intento < 3:
                time.sleep(3)

    return None


# =====================================================
# VALIDAR FECHA DEL ENCABEZADO
# =====================================================

def obtener_fecha_encabezado(html, fecha_solicitada):
    soup = BeautifulSoup(html, "html.parser")
    encabezado = soup.select_one("h1")

    if encabezado is None:
        raise RuntimeError("No se encontró el encabezado h1.")

    texto = normalizar(
        encabezado.get_text(" ", strip=True)
    )

    patron = re.search(
        r"\b(\d{1,2})\s+de\s+([a-z]+)",
        texto
    )

    if not patron:
        raise RuntimeError(
            "No se pudo leer la fecha del encabezado: " + texto
        )

    dia = int(patron.group(1))
    mes_nombre = patron.group(2)

    if mes_nombre not in MESES:
        raise RuntimeError("Mes desconocido: " + mes_nombre)

    mes = MESES[mes_nombre]

    try:
        fecha_real = datetime(
            fecha_solicitada.year,
            mes,
            dia
        ).date()
    except ValueError:
        raise RuntimeError("Fecha inválida en el encabezado: " + texto)

    # Comprobar el día de la semana cuando aparece.
    dia_encabezado = None

    for nombre_dia in DIAS_SEMANA:
        if re.search(rf"\b{nombre_dia}\b", texto):
            dia_encabezado = nombre_dia
            break

    if dia_encabezado:
        dia_calculado = DIAS_SEMANA[fecha_real.weekday()]

        if dia_encabezado != dia_calculado:
            raise RuntimeError(
                "El día y la fecha del encabezado no coinciden: "
                + texto
            )

    if fecha_real != fecha_solicitada:
        raise RuntimeError(
            f"Fecha incorrecta. Solicitada: {fecha_solicitada}. "
            f"Recibida: {fecha_real}."
        )

    print("Fecha confirmada:", fecha_real)

    return fecha_real


# =====================================================
# CONVERSIÓN AM / PM
# =====================================================

def convertir_hora(texto):
    texto = normalizar(texto)
    texto = texto.replace(".", "").replace(" ", "")

    coincidencia = re.search(
        r"\b?(\d{1,2}):(\d{2})(am|pm)\b",
        texto,
        flags=re.IGNORECASE
    )

    if not coincidencia:
        coincidencia = re.search(
            r"(\d{1,2}):(\d{2})(am|pm)",
            texto,
            flags=re.IGNORECASE
        )

    if not coincidencia:
        return None

    hora = int(coincidencia.group(1))
    minuto = int(coincidencia.group(2))
    periodo = coincidencia.group(3).lower()

    if not 1 <= hora <= 12 or not 0 <= minuto <= 59:
        return None

    if periodo == "am":
        if hora == 12:
            hora = 0
    else:
        if hora != 12:
            hora += 12

    return hora, minuto


# =====================================================
# EXTRAER PROGRAMACIÓN
# =====================================================

def extraer_programas(html, fecha):
    soup = BeautifulSoup(html, "html.parser")
    lista = soup.select_one("ul.broadcasts")

    if lista is None:
        raise RuntimeError("No se encontró ul.broadcasts.")

    elementos = lista.find_all("li", recursive=False)

    programas = []
    ultimo_minuto = None
    dia_actual = fecha

    for item in elementos:
        clases = item.get("class", [])

        if "native" in clases:
            continue

        hora_elemento = item.select_one(".time")
        titulo_elemento = item.select_one("h2")

        if hora_elemento is None or titulo_elemento is None:
            continue

        hora_texto = limpiar(
            hora_elemento.get_text(" ", strip=True)
        )

        hora_convertida = convertir_hora(hora_texto)

        if hora_convertida is None:
            print("Hora no reconocida:", hora_texto)
            continue

        hora, minuto = hora_convertida
        minutos_del_dia = hora * 60 + minuto

        # Si la hora retrocede, se ha cruzado la medianoche.
        if ultimo_minuto is not None:
            if minutos_del_dia < ultimo_minuto:
                dia_actual += timedelta(days=1)
                print(
                    "Cambio de día detectado:",
                    dia_actual,
                    hora_texto
                )

        inicio = datetime.combine(
            dia_actual,
            dt_time(hour=hora, minute=minuto),
            tzinfo=ZONA
        )

        # Ignorar duplicados y horarios desordenados.
        if programas and inicio <= programas[-1]["inicio"]:
            print("Horario repetido ignorado:", hora_texto)
            continue

        ultimo_minuto = minutos_del_dia

        titulo = limpiar(
            titulo_elemento.get_text(" ", strip=True)
        )

        subtitulo_elemento = item.select_one(".sub-title")
        sinopsis_elemento = item.select_one(".synopsis")
        enlace = item.select_one("a[href]")

        subtitulo = (
            limpiar(subtitulo_elemento.get_text(" ", strip=True))
            if subtitulo_elemento else ""
        )

        sinopsis = (
            limpiar(sinopsis_elemento.get_text(" ", strip=True))
            if sinopsis_elemento else ""
        )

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
            titulo_episodio = limpiar(patron.group(3) or "")

        programas.append({
            "inicio": inicio,
            "titulo": titulo,
            "subtitulo": subtitulo,
            "titulo_episodio": titulo_episodio,
            "sinopsis": sinopsis,
            "temporada": temporada,
            "episodio": episodio,
            "url": url_programa,
            "fecha_consulta": fecha,
        })

    return programas


# =====================================================
# XMLTV
# =====================================================

def fecha_xml(instante):
    return instante.strftime("%Y%m%d%H%M%S %z")


def agregar_texto(padre, etiqueta, valor, idioma="es"):
    valor = limpiar(valor)

    if not valor:
        return None

    elemento = ET.SubElement(padre, etiqueta)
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
            f"Temporada {temporada} Episodio {episodio}"
        )
    elif temporada:
        identificacion = f"Temporada {temporada}"
    elif episodio:
        identificacion = f"Episodio {episodio}"
    else:
        identificacion = ""

    if identificacion and titulo_episodio:
        partes.append(
            f"{identificacion} — {titulo_episodio}"
        )
    elif identificacion:
        partes.append(identificacion)
    elif titulo_episodio:
        partes.append(titulo_episodio)

    if sinopsis:
        partes.append(sinopsis)

    if partes:
        descripcion = ET.SubElement(nodo, "desc")
        descripcion.set("lang", "es")
        descripcion.text = "\n".join(partes)


def crear_nodo_programa(datos, final):
    inicio = datos["inicio"]

    if final <= inicio:
        return None

    nodo = ET.Element("programme", {
        "start": fecha_xml(inicio),
        "stop": fecha_xml(final),
        "channel": CANAL,
    })

    agregar_texto(nodo, "title", datos["titulo"])
    agregar_descripcion_episodio(nodo, datos)

    temporada = datos["temporada"]
    episodio = datos["episodio"]

    if temporada or episodio:
        partes = []

        if temporada:
            partes.append(f"Temporada {temporada}")

        if episodio:
            partes.append(f"Episodio {episodio}")

        elemento = ET.SubElement(nodo, "episode-num")
        elemento.text = " ".join(partes)

    return nodo


# =====================================================
# CARGAR Y ACTUALIZAR XML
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
        canal = ET.SubElement(root, "channel", {"id": CANAL})

    nombres = canal.findall("display-name")

    if nombres:
        nombres[0].text = NOMBRE

        for extra in nombres[1:]:
            canal.remove(extra)
    else:
        agregar_texto(canal, "display-name", NOMBRE, None)

    iconos = canal.findall("icon")

    if iconos:
        iconos[0].set("src", LOGO)

        for extra in iconos[1:]:
            canal.remove(extra)
    else:
        ET.SubElement(canal, "icon", {"src": LOGO})


def cargar_xml():
    if ARCHIVO.exists():
        try:
            root = ET.parse(ARCHIVO).getroot()

            if root.tag == "tv":
                actualizar_canal(root)
                return root

        except ET.ParseError:
            print("XML anterior dañado. Se creará uno nuevo.")

    root = ET.Element("tv", {
        "generator-info-name": "EPG Disney Multicountry mi.tv"
    })

    actualizar_canal(root)

    return root


def obtener_inicio_xml(nodo):
    try:
        inicio = datetime.strptime(
            nodo.get("start", ""),
            "%Y%m%d%H%M%S %z"
        )

        return inicio.astimezone(ZONA)

    except (ValueError, TypeError):
        return None


# =====================================================
# PROCESO PRINCIPAL
# =====================================================

def main():
    ahora = datetime.now(ZONA)
    fecha_inicio = ahora.date()

    medianoche = datetime.combine(
        fecha_inicio,
        dt_time.min,
        tzinfo=ZONA
    )

    limite = medianoche + timedelta(days=MAX_DIAS + 1)

    fechas_objetivo = [
        fecha_inicio + timedelta(days=i)
        for i in range(MAX_DIAS + 1)
    ]

    print("=" * 60)
    print("GENERADOR EPG DISNEY MULTICOUNTRY")
    print("=" * 60)
    print("Fecha local:", ahora.isoformat())
    print("Zona horaria: Ecuador UTC-05:00")
    print("Desde:", medianoche.isoformat())
    print("Hasta:", limite.isoformat())

    todos = []
    fechas_actualizables = set()
    fechas_vacias = []
    fechas_error = []

    # Consultar los siete días.
    for fecha in fechas_objetivo:
        fecha_texto = fecha.strftime("%Y-%m-%d")

        print("\n" + "-" * 60)
        print("Consultando:", fecha_texto)

        try:
            html = obtener_html(fecha, fecha_inicio)

            if html is None:
                fechas_error.append(fecha_texto)
                continue

            fecha_real = obtener_fecha_encabezado(
                html,
                fecha
            )

            registros = extraer_programas(
                html,
                fecha_real
            )

            print("Programas encontrados:", len(registros))

            if registros:
                todos.extend(registros)
                fechas_actualizables.add(fecha)
            else:
                fechas_vacias.append(fecha_texto)
                print("No hay programas válidos para esta fecha.")

        except Exception as error:
            fechas_error.append(fecha_texto)
            print("ERROR:", error)

        time.sleep(0.5)

    if not fechas_actualizables:
        print("\nACTUALIZACIÓN CANCELADA")
        print("No se recibieron fechas válidas.")
        print("El XML anterior permanece intacto.")
        return

    # =================================================
    # DEDUPLICAR SIN PERDER LOS PROGRAMAS DE MADRUGADA
    # =================================================

    # Se prefiere el registro obtenido al consultar su propio día.
    unicos = {}

    for programa in todos:
        clave = programa["inicio"]

        anterior = unicos.get(clave)

        if anterior is None:
            unicos[clave] = programa
            continue

        if programa["fecha_consulta"] == programa["inicio"].date():
            unicos[clave] = programa

    todos_calculo = sorted(
        unicos.values(),
        key=lambda p: p["inicio"]
    )

    # No se filtran aquí los programas de madrugada.
    # Se necesitan para calcular los finales de los programas
    # del día anterior.

    programas_nuevos = [
        p for p in todos_calculo
        if p["inicio"].date() in fechas_actualizables
        and medianoche <= p["inicio"] < limite
    ]

    print("\nProgramas disponibles para calcular:", len(todos_calculo))
    print("Programas dentro del período:", len(programas_nuevos))

    root = cargar_xml()

    # =================================================
    # CONSERVAR LOS DÍAS QUE NO SE ACTUALIZARON
    # =================================================

    inicios_conservados = []

    for nodo in root.findall("programme"):
        if nodo.get("channel") != CANAL:
            continue

        inicio = obtener_inicio_xml(nodo)

        if inicio is None:
            continue

        if inicio.date() not in fechas_actualizables:
            inicios_conservados.append(inicio)

    inicios_calculo = [
        p["inicio"] for p in todos_calculo
    ]

    # =================================================
    # CREAR PROGRAMAS Y CALCULAR SU FINAL
    # =================================================

    nuevos_nodos = []
    sin_final = 0

    for programa in programas_nuevos:
        inicio = programa["inicio"]

        siguientes_nuevos = [
            valor for valor in inicios_calculo
            if valor > inicio
        ]

        final_nuevo = (
            min(siguientes_nuevos)
            if siguientes_nuevos else None
        )

        siguientes_conservados = [
            valor for valor in inicios_conservados
            if valor > inicio
        ]

        final_conservado = (
            min(siguientes_conservados)
            if siguientes_conservados else None
        )

        candidatos = [
            valor for valor in (
                final_nuevo,
                final_conservado
            )
            if valor is not None
        ]

        if not candidatos:
            sin_final += 1
            continue

        final = min(candidatos)

        nodo = crear_nodo_programa(programa, final)

        if nodo is not None:
            nuevos_nodos.append(nodo)

    if not nuevos_nodos:
        print("\nNo se generaron programas completos.")
        print("El XML anterior permanece intacto.")
        return

    # =================================================
    # REEMPLAZAR SOLAMENTE LOS DÍAS ACTUALIZADOS
    # =================================================

    eliminados = 0

    for nodo in list(root.findall("programme")):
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
    # ORDENAR Y GUARDAR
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

    ET.indent(root, space="    ")

    temporal = ARCHIVO.with_suffix(
        ARCHIVO.suffix + ".tmp"
    )

    ET.ElementTree(root).write(
        temporal,
        encoding="utf-8",
        xml_declaration=True
    )

    temporal.replace(ARCHIVO)

    # =================================================
    # RESUMEN
    # =================================================

    print("\n" + "=" * 60)
    print("EXTRACCIÓN TERMINADA")
    print("=" * 60)

    print("Fechas actualizadas:", len(fechas_actualizables))

    for fecha in sorted(fechas_actualizables):
        print("Actualizada:", fecha)

    print("Fechas vacías:", len(fechas_vacias))

    for fecha in fechas_vacias:
        print("Sin datos:", fecha)

    print("Fechas con errores:", len(fechas_error))

    for fecha in fechas_error:
        print("Error:", fecha)

    print("Programas nuevos:", len(nuevos_nodos))
    print("Registros antiguos reemplazados:", eliminados)
    print("Programas sin hora final:", sin_final)
    print("Programas acumulados:", len(root.findall("programme")))
    print("Archivo:", ARCHIVO)
    print("Canal:", CANAL)
    print("Zona horaria: -0500")

    print("=" * 60)


if __name__ == "__main__":
    main()
