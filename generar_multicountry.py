
def cargar_xml():

    tv = None

    if ARCHIVO_XML.exists():

        contenido = ARCHIVO_XML.read_text(
            encoding="utf-8"
        ).strip()

        if not contenido:
            print("XML vacío. Se creará uno nuevo.")

        else:
            try:
                tv = ET.fromstring(contenido)

                if tv.tag != "tv":
                    raise ValueError("Raíz XML incorrecta.")

                print("XML anterior cargado correctamente.")

            except ET.ParseError:
                print(
                    "XML incompleto o dañado. "
                    "Se creará uno nuevo desde cero."
                )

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

    for programa in tv.findall("programme"):

        if programa.get("channel") == CANAL_ID_ANTERIOR:
            programa.set("channel", CANAL_ID)

    return tv
