#!/usr/bin/env python3
"""
Resume las corridas de k6 (archivos --summary-export en JSON) en tablas y gráficas.

Uso (desde la raíz del repositorio):
    python docker/analisis/analizar.py docker/resultados
    python analizar.py                      # atajo en la raíz

También lo invoca automáticamente:
    python scripts/experimentos.py all --repeticiones 5

Los JSON se generan con k6, por ejemplo:
    k6 run --summary-export=E1_rep1.json --out csv=E1_rep1.csv k6/prueba.js

Escenarios esperados (nombre del JSON <escenario>_rep<N>.json):
    E1           línea base (1 réplica)
    E2_1r        E2 con 1 réplica
    E2_2r        E2 con 2 réplicas
    E2_3r        E2 con 3 réplicas
    E3_vus*      E3 variando clientes virtuales (E3_vus25, E3_vus50, ...)
    E4           fallo de instancia y recuperación
    E5           persistencia e integridad de datos

Nota sobre --summary-export de k6:
    en "thresholds", false significa que el umbral NO fue superado
    (es decir, SÍ pasó); no debe interpretarse como un fallo.

Genera en la misma carpeta:
    resumen_corridas.csv         una fila por corrida
    resumen_escenarios.csv       una fila por escenario (promedio y desviación)
    resumen_recursos.csv         CPU/memoria por escenario (si hay datos)
    resumen_recuperacion.csv     recuperación de E4 (si hay datos)
    resumen_integridad.csv       persistencia de E5 (si hay datos)
    graficas\\*.png              si matplotlib está instalado y hay datos
"""

import csv
import glob
import json
import math
import os
import re
import statistics
import sys

CARPETA = sys.argv[1] if len(sys.argv) > 1 else "resultados"


def valores(metrica):
    """k6 nuevo guarda los valores directo; k6 antiguo los anida en 'values'."""
    return metrica.get("values", metrica)


def percentil(ordenados, fraccion):
    """Percentil con interpolación lineal sobre una lista ya ordenada."""
    if not ordenados:
        return 0.0
    if len(ordenados) == 1:
        return ordenados[0]
    pos = (len(ordenados) - 1) * fraccion
    bajo = math.floor(pos)
    alto = math.ceil(pos)
    if bajo == alto:
        return ordenados[bajo]
    return ordenados[bajo] + (ordenados[alto] - ordenados[bajo]) * (pos - bajo)


def latencias_respuestas_correctas(ruta_json):
    """Recalcula latencia usando solo respuestas HTTP reales del CSV.

    k6 incluye los intentos fallidos (connection refused) en
    ``http_req_duration`` con duration ~0. En E4 eso hunde la mediana y el p95
    del resumen hasta 0 aunque el servicio estuviera respondiendo bien antes y
    después del pod eliminado. Para medir latencia de servicio se filtran las
    filas con status HTTP >= 200.
    """
    ruta_csv = os.path.splitext(ruta_json)[0] + ".csv"
    if not os.path.exists(ruta_csv):
        return None
    duraciones = []
    try:
        with open(ruta_csv, encoding="utf-8-sig", newline="") as f:
            for fila in csv.DictReader(f):
                if fila.get("metric_name") != "http_req_duration":
                    continue
                estado = (fila.get("status") or "").strip()
                if not estado.isdigit() or int(estado) < 200:
                    continue
                try:
                    duraciones.append(float(fila["metric_value"]))
                except (KeyError, TypeError, ValueError):
                    continue
    except (OSError, UnicodeDecodeError, csv.Error):
        return None
    if not duraciones:
        return None
    ordenados = sorted(duraciones)
    return {
        "avg": statistics.mean(duraciones),
        "med": percentil(ordenados, 0.5),
        "p(95)": percentil(ordenados, 0.95),
        "max": ordenados[-1],
    }


def leer_corrida(ruta):
    with open(ruta, encoding="utf-8") as f:
        datos = json.load(f)

    m = datos["metrics"]
    dur = valores(m["http_req_duration"])
    reqs = valores(m["http_reqs"])
    fallo = valores(m["http_req_failed"])

    tasa = fallo.get("value", fallo.get("rate"))
    if tasa is None:
        p, f = fallo.get("passes", 0), fallo.get("fails", 0)
        tasa = p / (p + f) if (p + f) else 0.0

    error_pct = float(tasa) * 100.0
    # Solo E4 tiene errores de conexión masivos por el fallo inyectado; en ese
    # caso la mediana del JSON es engañosa. Preferimos latencias de respuestas
    # correctas calculadas desde el CSV original.
    if error_pct > 0:
        correctas = latencias_respuestas_correctas(ruta)
        if correctas is not None:
            dur = correctas

    return {
        "total": int(reqs["count"]),
        "rps": float(reqs["rate"]),
        "avg_ms": float(dur["avg"]),
        "med_ms": float(dur["med"]),
        "p95_ms": float(dur["p(95)"]),
        "max_ms": float(dur["max"]),
        "error_pct": error_pct,
    }


def clave_natural(texto):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", texto)]


def media(lista):
    return statistics.mean(lista) if lista else 0.0


def desviacion(lista):
    return statistics.stdev(lista) if len(lista) > 1 else 0.0


def importar_pyplot():
    """Devuelve pyplot en modo Agg, o None si matplotlib no está instalado."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        return plt
    except ImportError:
        return None


def numero(valor):
    """Float a partir de una celda; None si está vacía o es NO_DISPONIBLE."""
    if valor is None:
        return None
    texto = str(valor).strip().replace(",", ".")
    if not texto or texto.upper() in ("NO_DISPONIBLE", "N/A", "NA", "-"):
        return None
    try:
        resultado = float(texto)
    except ValueError:
        return None
    return resultado if math.isfinite(resultado) else None


def valor_numerico(fila, columna, alternativa=None):
    """Lee una columna numérica; usa alternativa solo si la columna no existe."""
    if columna in fila:
        return numero(fila[columna])
    if alternativa and alternativa in fila:
        return numero(fila[alternativa])
    return None


def leer_filas_csv(ruta):
    """Filas de un CSV con BOM opcional; lista vacía si no se puede leer."""
    try:
        with open(ruta, newline="", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        print(f"[AVISO] No se pudo leer {os.path.basename(ruta)}: {e}")
        return []


def repeticion_de(fila, rep_archivo):
    """Repetición de la fila, con la del nombre de archivo como respaldo."""
    valor = numero(fila.get("repeticion"))
    return int(valor) if valor is not None and valor.is_integer() else rep_archivo


def leer_recursos(carpeta):
    """Resume CPU/memoria de recursos_*_rep*.csv por escenario."""
    archivos = sorted(glob.glob(os.path.join(carpeta, "recursos_*_rep*.csv")))
    if not archivos:
        print(f"No encontré archivos recursos_*_rep*.csv en '{carpeta}'; omito el resumen de recursos.")
        return

    escenarios = {}
    procesados = 0
    for ruta in archivos:
        nombre = os.path.basename(ruta)
        m = re.match(r"^recursos_(.+)_rep(\d+)\.csv$", nombre)
        if not m:
            print(f"[AVISO] Nombre de recursos inesperado: {nombre}")
            continue
        procesados += 1
        escenario, rep_archivo = m.group(1), int(m.group(2))
        datos = escenarios.setdefault(
            escenario, {"reps": set(), "muestras": 0, "cpu": [], "mem": []})

        for fila in leer_filas_csv(ruta):
            datos["reps"].add(repeticion_de(fila, rep_archivo))
            cpu = valor_numerico(fila, "cpu_milicores", "cpu")
            mem = valor_numerico(fila, "memoria_MiB", "memoria")
            if cpu is None and mem is None:  # filas NO_DISPONIBLE
                continue
            datos["muestras"] += 1
            if cpu is not None:
                datos["cpu"].append(cpu)
            if mem is not None:
                datos["mem"].append(mem)

    if not escenarios:
        print("No pude leer archivos de recursos; omito el resumen de recursos.")
        return

    filas = []
    for nombre in sorted(escenarios, key=clave_natural):
        datos = escenarios[nombre]
        disponible = datos["muestras"] > 0
        filas.append({
            "escenario": nombre,
            "repeticiones": len(datos["reps"]),
            "muestras": datos["muestras"],
            "cpu_prom": media(datos["cpu"]) if datos["cpu"] else None,
            "cpu_max": max(datos["cpu"]) if datos["cpu"] else None,
            "mem_prom": media(datos["mem"]) if datos["mem"] else None,
            "mem_max": max(datos["mem"]) if datos["mem"] else None,
            "disponible": "SI" if disponible else "NO",
        })

    ruta_csv = os.path.join(carpeta, "resumen_recursos.csv")
    with open(ruta_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["escenario", "repeticiones", "muestras", "cpu_milicores_prom",
                    "cpu_milicores_max", "memoria_MiB_prom", "memoria_MiB_max",
                    "disponible"])
        for x in filas:
            w.writerow([
                x["escenario"], x["repeticiones"], x["muestras"],
                round(x["cpu_prom"], 2) if x["cpu_prom"] is not None else "",
                round(x["cpu_max"], 2) if x["cpu_max"] is not None else "",
                round(x["mem_prom"], 2) if x["mem_prom"] is not None else "",
                round(x["mem_max"], 2) if x["mem_max"] is not None else "",
                x["disponible"],
            ])
    print(f"Procesé {procesados} archivo(s) de recursos; guardé: {ruta_csv}")

    con_datos = [x for x in filas if x["cpu_prom"] is not None or x["mem_prom"] is not None]
    if not con_datos:
        print("Sin datos numéricos de recursos; omito graficas\\cpu_memoria.png.")
        return
    plt = importar_pyplot()
    if plt is None:
        print("matplotlib no instalado; omito graficas\\cpu_memoria.png.")
        return

    carpeta_graf = os.path.join(carpeta, "graficas")
    os.makedirs(carpeta_graf, exist_ok=True)
    etiquetas = [x["escenario"] for x in con_datos]
    pos = list(range(len(con_datos)))
    fig, ejes = plt.subplots(1, 2, figsize=(11, 4.5))
    ejes[0].bar(pos, [x["cpu_prom"] if x["cpu_prom"] is not None else 0 for x in con_datos],
                color="#4C72B0")
    ejes[0].set_xticks(pos)
    ejes[0].set_xticklabels(etiquetas, rotation=30, ha="right")
    ejes[0].set_ylabel("milicores de CPU (promedio)")
    ejes[0].set_title("CPU promedio por escenario")
    ejes[1].bar(pos, [x["mem_prom"] if x["mem_prom"] is not None else 0 for x in con_datos],
                color="#55A868")
    ejes[1].set_xticks(pos)
    ejes[1].set_xticklabels(etiquetas, rotation=30, ha="right")
    ejes[1].set_ylabel("MiB de memoria (promedio)")
    ejes[1].set_title("Memoria promedio por escenario")
    fig.tight_layout()
    ruta_png = os.path.join(carpeta_graf, "cpu_memoria.png")
    fig.savefig(ruta_png, dpi=150)
    plt.close(fig)
    print(f"Guardé: {ruta_png}")


def leer_recuperacion(carpeta):
    """Resume los CSV de recuperación de E4 (recuperacion_E4_rep*.csv)."""
    archivos = sorted(glob.glob(os.path.join(carpeta, "recuperacion_E4_rep*.csv")))
    if not archivos:
        print(f"No encontré archivos recuperacion_E4_rep*.csv en '{carpeta}'; omito el resumen de recuperación.")
        return

    reps = {}
    procesados = 0
    tiempos, interrupciones, errores = [], [], []
    for ruta in archivos:
        nombre = os.path.basename(ruta)
        m = re.match(r"^recuperacion_E4_rep(\d+)\.csv$", nombre)
        if not m:
            print(f"[AVISO] Nombre de recuperación inesperado: {nombre}")
            continue
        procesados += 1
        rep_archivo = int(m.group(1))
        for fila in leer_filas_csv(ruta):
            rep = repeticion_de(fila, rep_archivo)
            datos = reps.setdefault(rep, {"tiempo": [], "interrupcion": [], "errores": []})
            for clave, destino in (("tiempo_recuperacion_s", "tiempo"),
                                   ("interrupcion_s", "interrupcion"),
                                   ("errores_http_pct", "errores")):
                valor = numero(fila.get(clave))
                if valor is not None:
                    datos[destino].append(valor)

    if not reps:
        print("No pude leer archivos de recuperación; omito el resumen de recuperación.")
        return

    for datos in reps.values():
        tiempos.extend(datos["tiempo"])
        interrupciones.extend(datos["interrupcion"])
        errores.extend(datos["errores"])

    ruta_csv = os.path.join(carpeta, "resumen_recuperacion.csv")
    with open(ruta_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["repeticiones", "tiempo_recuperacion_prom_s",
                    "tiempo_recuperacion_max_s", "interrupcion_prom_s",
                    "errores_http_prom_pct"])
        w.writerow([
            len(reps),
            round(media(tiempos), 3) if tiempos else "",
            round(max(tiempos), 3) if tiempos else "",
            round(media(interrupciones), 3) if interrupciones else "",
            round(media(errores), 3) if errores else "",
        ])
    print(f"Procesé {procesados} archivo(s) de recuperación "
          f"({len(reps)} repeticiones); guardé: {ruta_csv}")

    if not tiempos and not interrupciones:
        print("Sin datos numéricos de recuperación; omito graficas\\recuperacion.png.")
        return
    plt = importar_pyplot()
    if plt is None:
        print("matplotlib no instalado; omito graficas\\recuperacion.png.")
        return

    claves = sorted(reps)
    etiquetas = [f"rep{r}" for r in claves]
    pos = list(range(len(claves)))
    ancho = 0.38
    plt.figure(figsize=(8, 4.5))
    plt.bar([i - ancho / 2 for i in pos],
            [media(reps[r]["tiempo"]) if reps[r]["tiempo"] else 0 for r in claves],
            ancho, label="Recuperación (s)", color="#4C72B0")
    plt.bar([i + ancho / 2 for i in pos],
            [media(reps[r]["interrupcion"]) if reps[r]["interrupcion"] else 0 for r in claves],
            ancho, label="Interrupción (s)", color="#DD8452")
    plt.xticks(pos, etiquetas)
    plt.ylabel("Segundos")
    plt.title("Recuperación E4 por repetición")
    plt.legend()
    plt.tight_layout()
    os.makedirs(os.path.join(carpeta, "graficas"), exist_ok=True)
    ruta_png = os.path.join(carpeta, "graficas", "recuperacion.png")
    plt.savefig(ruta_png, dpi=150)
    plt.close()
    print(f"Guardé: {ruta_png}")


def leer_persistencia(carpeta):
    """Resume los CSV de persistencia de E5 (persistencia_E5_rep*.csv)."""
    archivos = sorted(glob.glob(os.path.join(carpeta, "persistencia_E5_rep*.csv")))
    if not archivos:
        print(f"No encontré archivos persistencia_E5_rep*.csv en '{carpeta}'; omito el resumen de integridad.")
        return

    reps = {}
    procesados = 0
    guardadas, perdidas, duplicadas, violaciones = [], [], [], []
    ok = revisar = 0
    for ruta in archivos:
        nombre = os.path.basename(ruta)
        m = re.match(r"^persistencia_E5_rep(\d+)\.csv$", nombre)
        if not m:
            print(f"[AVISO] Nombre de persistencia inesperado: {nombre}")
            continue
        procesados += 1
        rep_archivo = int(m.group(1))
        for fila in leer_filas_csv(ruta):
            rep = repeticion_de(fila, rep_archivo)
            datos = reps.setdefault(
                rep, {"guardadas": [], "perdidas": [], "duplicadas": []})

            g = numero(fila.get("guardadas"))
            p = numero(fila.get("perdidas"))
            d = numero(fila.get("duplicadas"))
            if g is not None:
                datos["guardadas"].append(g)
                guardadas.append(g)
            if p is not None:
                datos["perdidas"].append(p)
                perdidas.append(p)
            if d is not None:
                datos["duplicadas"].append(d)
                duplicadas.append(d)

            v_antes = numero(fila.get("violaciones_antes"))
            v_despues = numero(fila.get("violaciones_despues"))
            for v in (v_antes, v_despues):
                if v is not None:
                    violaciones.append(v)

            estado = str(fila.get("resultado", "") or "").strip().upper()
            if estado.startswith("OK"):
                ok += 1
            elif estado.startswith("REVIS") or estado in ("FALLO", "FAIL", "ERROR"):
                revisar += 1
            elif not estado:
                # Sin resultado explícito: se considera OK solo si no hay pérdidas,
                # duplicados ni violaciones.
                fallo = any((x or 0) > 0 for x in (p, d, v_antes, v_despues))
                if fallo:
                    revisar += 1
                else:
                    ok += 1
            else:
                revisar += 1

    if not reps:
        print("No pude leer archivos de persistencia; omito el resumen de integridad.")
        return

    ruta_csv = os.path.join(carpeta, "resumen_integridad.csv")
    with open(ruta_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["repeticiones", "guardadas_prom", "perdidas_total",
                    "duplicadas_total", "violaciones_max", "corridas_OK",
                    "corridas_REVISAR"])
        w.writerow([
            len(reps),
            round(media(guardadas), 2) if guardadas else "",
            round(sum(perdidas), 2) if perdidas else "",
            round(sum(duplicadas), 2) if duplicadas else "",
            round(max(violaciones), 2) if violaciones else "",
            ok, revisar,
        ])
    print(f"Procesé {procesados} archivo(s) de persistencia; guardé: {ruta_csv}")

    if not guardadas and not perdidas and not duplicadas:
        print("Sin datos numéricos de integridad; omito graficas\\integridad.png.")
        return
    plt = importar_pyplot()
    if plt is None:
        print("matplotlib no instalado; omito graficas\\integridad.png.")
        return

    claves = sorted(reps)
    etiquetas = [f"rep{r}" for r in claves]
    pos = list(range(len(claves)))
    ancho = 0.26
    plt.figure(figsize=(8, 4.5))
    plt.bar([i - ancho for i in pos],
            [media(reps[r]["guardadas"]) if reps[r]["guardadas"] else 0 for r in claves],
            ancho, label="Guardadas", color="#55A868")
    plt.bar(pos,
            [media(reps[r]["perdidas"]) if reps[r]["perdidas"] else 0 for r in claves],
            ancho, label="Perdidas", color="#C44E52")
    plt.bar([i + ancho for i in pos],
            [media(reps[r]["duplicadas"]) if reps[r]["duplicadas"] else 0 for r in claves],
            ancho, label="Duplicadas", color="#DD8452")
    plt.xticks(pos, etiquetas)
    plt.ylabel("Partidas")
    plt.title("Integridad de persistencia E5 por repetición")
    plt.legend()
    max_violaciones = max(violaciones) if violaciones else 0
    plt.text(0.02, 0.96, f"Violaciones máx: {max_violaciones:g}",
             transform=plt.gca().transAxes, va="top", fontsize=9,
             bbox=dict(facecolor="white", alpha=0.8, edgecolor="none"))
    plt.tight_layout()
    os.makedirs(os.path.join(carpeta, "graficas"), exist_ok=True)
    ruta_png = os.path.join(carpeta, "graficas", "integridad.png")
    plt.savefig(ruta_png, dpi=150)
    plt.close()
    print(f"Guardé: {ruta_png}")


def main():
    archivos = sorted(glob.glob(os.path.join(CARPETA, "*.json")))
    escenarios = {}
    corridas = []

    for ruta in archivos:
        nombre = os.path.basename(ruta)
        m = re.match(r"^(.+)_rep(\d+)\.json$", nombre)
        if not m:
            continue

        escenario, rep = m.group(1), int(m.group(2))

        try:
            datos = leer_corrida(ruta)
        except (KeyError, ValueError, json.JSONDecodeError) as e:
            print(f"[AVISO] No se pudo leer {nombre}: {e}")
            continue

        datos["escenario"] = escenario
        datos["rep"] = rep
        corridas.append(datos)
        escenarios.setdefault(escenario, []).append(datos)

    if not corridas:
        print(f"No encontré archivos *_rep<N>.json en '{CARPETA}'.")
        print("Corre k6 con --summary-export=resultados\\E1_rep1.json")
        sys.exit(1)

    nombres = sorted(escenarios, key=clave_natural)

    # Referencia para la mejora porcentual: promedio de solicitudes/s de E1
    r1 = media([c["rps"] for c in escenarios.get("E1", [])])

    # ---------- Resumen por escenario ----------
    filas = []
    for nombre in nombres:
        lista = escenarios[nombre]
        fila = {
            "escenario": nombre,
            "repeticiones": len(lista),
            "rps_prom": media([c["rps"] for c in lista]),
            "rps_desv": desviacion([c["rps"] for c in lista]),
            "med_prom_ms": media([c["med_ms"] for c in lista]),
            "med_desv_ms": desviacion([c["med_ms"] for c in lista]),
            "p95_prom_ms": media([c["p95_ms"] for c in lista]),
            "p95_desv_ms": desviacion([c["p95_ms"] for c in lista]),
            "max_prom_ms": media([c["max_ms"] for c in lista]),
            "error_prom_pct": media([c["error_pct"] for c in lista]),
            "mejora_pct": "",
        }

        # Mejora (%) = ((Rn - R1) / R1) * 100, solo para E2_<n>r y si R1 > 0
        if re.match(r"^E2_\d+r$", nombre) and r1 > 0:
            fila["mejora_pct"] = (fila["rps_prom"] - r1) / r1 * 100.0

        filas.append(fila)

    # ---------- Salida por pantalla ----------
    print()
    print(f"{'Escenario':<14}{'Reps':>5}{'Req/s':>10}{'±':>7}"
          f"{'Mediana':>10}{'p95':>9}{'Errores':>9}{'Mejora':>9}")
    print("-" * 73)

    for f in filas:
        mejora = f"{f['mejora_pct']:+.1f}%" if f["mejora_pct"] != "" else "-"
        print(f"{f['escenario']:<14}{f['repeticiones']:>5}"
              f"{f['rps_prom']:>10.1f}{f['rps_desv']:>7.1f}"
              f"{f['med_prom_ms']:>9.0f}ms{f['p95_prom_ms']:>7.0f}ms"
              f"{f['error_prom_pct']:>8.2f}%{mejora:>9}")

    print()
    print("Req/s = solicitudes completadas por segundo (promedio ± desviación entre repeticiones).")
    print("Mejora = ((Rn - R1) / R1) x 100 contra el promedio de E1. "
          "Una mejora positiva no implica mejor experiencia si empeoran latencia o errores.")

    # ---------- CSV ----------
    ruta_corridas = os.path.join(CARPETA, "resumen_corridas.csv")
    with open(ruta_corridas, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["escenario", "repeticion", "solicitudes", "req_por_s",
                    "mediana_ms", "p95_ms", "promedio_ms", "maximo_ms",
                    "errores_pct"])
        for c in sorted(corridas, key=lambda c: (clave_natural(c["escenario"]), c["rep"])):
            w.writerow([c["escenario"], c["rep"], c["total"],
                        round(c["rps"], 2), round(c["med_ms"], 2),
                        round(c["p95_ms"], 2), round(c["avg_ms"], 2),
                        round(c["max_ms"], 2), round(c["error_pct"], 3)])

    ruta_esc = os.path.join(CARPETA, "resumen_escenarios.csv")
    with open(ruta_esc, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["escenario", "repeticiones", "req_por_s_prom", "req_por_s_desv",
                    "mediana_prom_ms", "mediana_desv_ms", "p95_prom_ms",
                    "p95_desv_ms", "maximo_prom_ms", "errores_prom_pct",
                    "mejora_pct"])
        for x in filas:
            w.writerow([x["escenario"], x["repeticiones"],
                        round(x["rps_prom"], 2), round(x["rps_desv"], 2),
                        round(x["med_prom_ms"], 2), round(x["med_desv_ms"], 2),
                        round(x["p95_prom_ms"], 2), round(x["p95_desv_ms"], 2),
                        round(x["max_prom_ms"], 2), round(x["error_prom_pct"], 3),
                        round(x["mejora_pct"], 2) if x["mejora_pct"] != "" else ""])

    print(f"\nGuardé: {ruta_corridas}")
    print(f"Guardé: {ruta_esc}")

    # ---------- Gráficas (opcional) ----------
    plt = importar_pyplot()
    if plt is None:
        print("\nPara generar gráficas instala matplotlib:  pip install matplotlib")
        print("(o abre los CSV en Excel y grafica desde ahí).")
    else:
        carpeta_graf = os.path.join(CARPETA, "graficas")
        os.makedirs(carpeta_graf, exist_ok=True)

        etiquetas = [f["escenario"] for f in filas]
        x = list(range(len(filas)))

        # 1) Rendimiento
        plt.figure(figsize=(8, 4.5))
        plt.bar(x, [f["rps_prom"] for f in filas],
                yerr=[f["rps_desv"] for f in filas], capsize=4, color="#4C72B0")
        plt.xticks(x, etiquetas, rotation=30, ha="right")
        plt.ylabel("Solicitudes completadas por segundo")
        plt.title("Rendimiento por escenario (promedio ± desviación)")
        plt.tight_layout()
        plt.savefig(os.path.join(carpeta_graf, "rendimiento.png"), dpi=150)
        plt.close()

        # 2) Latencia (mediana y p95)
        ancho = 0.38
        plt.figure(figsize=(8, 4.5))
        plt.bar([i - ancho / 2 for i in x], [f["med_prom_ms"] for f in filas],
                ancho, yerr=[f["med_desv_ms"] for f in filas], capsize=3,
                label="Mediana", color="#55A868")
        plt.bar([i + ancho / 2 for i in x], [f["p95_prom_ms"] for f in filas],
                ancho, yerr=[f["p95_desv_ms"] for f in filas], capsize=3,
                label="p95", color="#C44E52")
        plt.xticks(x, etiquetas, rotation=30, ha="right")
        plt.ylabel("Latencia (ms)")
        plt.title("Latencia por escenario (promedio ± desviación)")
        plt.legend()
        plt.tight_layout()
        plt.savefig(os.path.join(carpeta_graf, "latencia.png"), dpi=150)
        plt.close()

        # 3) Errores
        plt.figure(figsize=(8, 4.5))
        plt.bar(x, [f["error_prom_pct"] for f in filas], color="#DD8452")
        plt.xticks(x, etiquetas, rotation=30, ha="right")
        plt.ylabel("Solicitudes fallidas (%)")
        plt.title("Tasa de error por escenario")
        plt.tight_layout()
        plt.savefig(os.path.join(carpeta_graf, "errores.png"), dpi=150)
        plt.close()

        print(f"Guardé las gráficas en: {carpeta_graf}")

    # ---------- Fuentes adicionales (opcionales) ----------
    leer_recursos(CARPETA)
    leer_recuperacion(CARPETA)
    leer_persistencia(CARPETA)


if __name__ == "__main__":
    main()
