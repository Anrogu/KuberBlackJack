#!/usr/bin/env python3
"""Genera un PDF con el manual y el informe del proyecto.

Uso (desde la raíz del repositorio):
    python scripts/generar_pdf.py

El PDF se construye a partir de README.md e informe.md, por lo que siempre
refleja el estado actual de la documentación. Para regenerarlo después de
actualizar los resultados, vuelve a ejecutar este script.

Dependencia opcional: reportlab (pip install reportlab). Si matplotlib está
instalado se usan sus fuentes DejaVu, que cubren acentos y caracteres de
dibujo de caja de los diagramas ASCII.
"""

from __future__ import annotations

import html
import re
import textwrap
from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

RAIZ = Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "documentacion_proyecto.pdf"
ANCHO_UTIL = A4[0] - 36 * mm


def registrar_fuentes() -> tuple[str, str]:
    """Registra DejaVu (si está disponible) y devuelve (normal, monoespacio)."""
    normal, mono = "Helvetica", "Courier"
    try:
        import matplotlib

        base = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
        candidatos = [("DejaVuSans", base / "DejaVuSans.ttf"),
                      ("DejaVuSansMono", base / "DejaVuSansMono.ttf")]
        if all(ruta.exists() for _, ruta in candidatos):
            for nombre, ruta in candidatos:
                pdfmetrics.registerFont(TTFont(nombre, str(ruta)))
            normal, mono = "DejaVuSans", "DejaVuSansMono"
    except Exception:
        pass
    return normal, mono


FUENTE, FUENTE_MONO = registrar_fuentes()
ESTILOS = getSampleStyleSheet()


def estilo(nombre: str, **kwargs: object) -> ParagraphStyle:
    """Crea un estilo basado en Normal con la fuente elegida."""
    kwargs.setdefault("fontName", FUENTE)
    return ParagraphStyle(nombre, parent=ESTILOS["Normal"], **kwargs)


S_TITULO = estilo("Titulo", fontSize=22, leading=27, alignment=TA_CENTER,
                  spaceAfter=8, textColor=colors.HexColor("#17324d"))
S_SUBTITULO = estilo("Subtitulo", fontSize=12, leading=16, alignment=TA_CENTER,
                     textColor=colors.HexColor("#4a6076"))
S_H1 = estilo("H1", fontSize=15, leading=19, spaceBefore=14, spaceAfter=7,
              textColor=colors.HexColor("#17324d"))
S_H2 = estilo("H2", fontSize=12, leading=16, spaceBefore=11, spaceAfter=5,
              textColor=colors.HexColor("#24577f"))
S_H3 = estilo("H3", fontSize=10.5, leading=14, spaceBefore=8, spaceAfter=4,
              textColor=colors.HexColor("#24577f"))
S_CUERPO = estilo("Cuerpo", fontSize=9, leading=12.5, spaceAfter=5,
                  alignment=TA_LEFT)
S_LISTA = estilo("Lista", fontSize=9, leading=12.5, spaceAfter=2, leftIndent=12)
S_CODIGO = estilo("Codigo", fontName=FUENTE_MONO, fontSize=7.2, leading=9.2,
                  backColor=colors.HexColor("#f2f4f7"), borderPadding=5,
                  spaceBefore=3, spaceAfter=6)
S_CELDA = estilo("Celda", fontSize=7, leading=9)
S_CELDA_CAB = estilo("CeldaCab", fontSize=7, leading=9,
                     textColor=colors.white)
S_CELDA_PEQ = estilo("CeldaPeq", fontSize=6, leading=7.5)
S_CELDA_CAB_PEQ = estilo("CeldaCabPeq", fontSize=6, leading=7.5,
                         textColor=colors.white)


def en_linea(texto: str) -> str:
    """Convierte un poco de Markdown en línea a XML para reportlab."""
    seguro = html.escape(texto, quote=False)
    seguro = re.sub(r"`([^`]+)`",
                    r'<font face="%s" size="8">\1</font>' % FUENTE_MONO, seguro)
    seguro = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", seguro)
    return seguro


def es_separador(linea: str) -> bool:
    return bool(re.fullmatch(r"\s*\|?[\s:\-|]+\|?\s*", linea)) and "-" in linea


def celdas(linea: str) -> list[str]:
    return [c.strip() for c in linea.strip().strip("|").split("|")]


def convertible(texto: str, estilo_parrafo: ParagraphStyle = S_CUERPO,
                bala: str | None = None) -> Paragraph:
    return Paragraph(en_linea(texto), estilo_parrafo, bulletText=bala)


def convertir_markdown(ruta: Path) -> list:
    """Convierte un subconjunto acotado de Markdown a flowables de reportlab."""
    lineas = ruta.read_text(encoding="utf-8").splitlines()
    elementos: list = []
    i = 0
    while i < len(lineas):
        linea = lineas[i]
        sin_esp = linea.strip()

        if not sin_esp:
            i += 1
            continue

        if sin_esp.startswith("```"):
            i += 1
            bloque: list[str] = []
            while i < len(lineas) and not lineas[i].strip().startswith("```"):
                bloque.append(lineas[i])
                i += 1
            i += 1
            envueltas: list[str] = []
            for fila in bloque:
                envueltas.extend(textwrap.wrap(fila, width=104,
                                               replace_whitespace=False,
                                               drop_whitespace=False) or [""])
            elementos.append(Preformatted("\n".join(envueltas), S_CODIGO))
            continue

        encabezado = re.match(r"^(#{1,4})\s+(.*)$", sin_esp)
        if encabezado:
            nivel = len(encabezado.group(1))
            estilo = {1: S_H1, 2: S_H2, 3: S_H3}.get(nivel, S_H3)
            elementos.append(convertible(encabezado.group(2), estilo))
            if nivel == 1:
                elementos.append(HRFlowable(width="100%", thickness=0.6,
                                            color=colors.HexColor("#b8c7d4"),
                                            spaceAfter=4))
            i += 1
            continue

        if sin_esp.startswith("|") and i + 1 < len(lineas) and es_separador(lineas[i + 1]):
            cabecera = celdas(sin_esp)
            i += 2
            filas: list[list[str]] = []
            while i < len(lineas) and lineas[i].strip().startswith("|"):
                filas.append(celdas(lineas[i]))
                i += 1
            estrecha = len(cabecera) >= 6
            estilo_cab = S_CELDA_CAB_PEQ if estrecha else S_CELDA_CAB
            estilo_celda = S_CELDA_PEQ if estrecha else S_CELDA
            datos = [[Paragraph(en_linea(c), estilo_cab) for c in cabecera]]
            datos += [[Paragraph(en_linea(c), estilo_celda) for c in fila]
                      for fila in filas]
            # Reparte el ancho según la palabra más larga de cada columna:
            # las tablas de 7 columnas del diseño experimental necesitan más
            # espacio para "Configuración" y "Criterio de éxito".
            pesos = []
            for columna in range(len(cabecera)):
                valores = [cabecera[columna]] + [fila[columna] for fila in filas]
                largo = max((len(max(v.split(), key=len)) if v.split() else 1)
                            for v in valores)
                pesos.append(min(max(largo, 6), 26))
            total_pesos = sum(pesos)
            anchos = [ANCHO_UTIL * p / total_pesos for p in pesos]
            tabla = Table(datos, colWidths=anchos, repeatRows=1, hAlign="LEFT")
            tabla.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#24577f")),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#9fb2c2")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1),
                 [colors.white, colors.HexColor("#f3f6f8")]),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]))
            elementos.append(tabla)
            elementos.append(Spacer(1, 6))
            continue

        if re.fullmatch(r"-{3,}", sin_esp):
            elementos.append(HRFlowable(width="100%", thickness=0.6,
                                        color=colors.HexColor("#b8c7d4")))
            i += 1
            continue

        bala = None
        if sin_esp.startswith("- "):
            bala, texto = "•", sin_esp[2:]
        elif sin_esp.startswith("> "):
            bala, texto = "", sin_esp[2:]
        else:
            numerado = re.match(r"^(\d+)\.\s+(.*)$", sin_esp)
            if numerado:
                bala, texto = numerado.group(1) + ".", numerado.group(2)
            else:
                texto = sin_esp
        elementos.append(convertible(texto, S_LISTA if bala is not None else S_CUERPO,
                                     bala))
        i += 1
    return elementos


def pie(canvas, doc) -> None:
    """Número de página y pie discreto."""
    canvas.saveState()
    canvas.setFont(FUENTE, 7.5)
    canvas.setFillColor(colors.HexColor("#5a6b7b"))
    canvas.drawString(18 * mm, 11 * mm,
                      "Blackjack distribuido - manual e informe")
    canvas.drawRightString(A4[0] - 18 * mm, 11 * mm, "Página " + str(doc.page))
    canvas.restoreState()


def main() -> None:
    elementos: list = [
        Spacer(1, 28 * mm),
        Paragraph("Blackjack distribuido", S_TITULO),
        Paragraph("Hilos, semáforos, Kubernetes y pruebas de carga", S_SUBTITULO),
        Spacer(1, 12 * mm),
        Paragraph("Manual de uso e informe de experimentos", S_SUBTITULO),
        Spacer(1, 10 * mm),
        Paragraph(
            "Documento generado automáticamente desde <b>README.md</b> e "
            "<b>informe.md</b> con <b>scripts/generar_pdf.py</b>.",
            S_CUERPO,
        ),
        Paragraph("Fecha: " + datetime.now().strftime("%d/%m/%Y %H:%M"), S_CUERPO),
        PageBreak(),
    ]
    for nombre in ("README.md", "informe.md"):
        print("Convirtiendo", nombre, flush=True)
        elementos += convertir_markdown(RAIZ / nombre)
        elementos.append(PageBreak())

    print("Construyendo el PDF...", flush=True)
    documento = SimpleDocTemplate(
        str(SALIDA), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=17 * mm, bottomMargin=17 * mm,
        title="Blackjack distribuido - manual e informe",
        author="Proyecto de Sistemas Operativos",
    )
    documento.build(elementos, onFirstPage=pie, onLaterPages=pie)
    print("PDF generado:", SALIDA, "(", SALIDA.stat().st_size, "bytes )")


if __name__ == "__main__":
    main()
