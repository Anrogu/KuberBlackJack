#!/usr/bin/env python3
"""Orquestador multiplataforma de los experimentos E1..E5 del servicio procesador.

Usa unicamente la biblioteca estandar de Python 3.11. Lanza k6 contra el
servicio desplegado en Kubernetes, sondea /salud durante el experimento de
fallo, comprueba la persistencia tras reiniciar el Deployment y muestrea
CPU/memoria de los pods con kubectl top.

Uso:
    python scripts/experimentos.py verificar
    python scripts/experimentos.py all --repeticiones 5 --duracion 60s
    python scripts/experimentos.py E4 --dry-run
    python scripts/experimentos.py E2 --sin-port-forward

Sobre --k6-cmd:
    El valor se interpreta con shlex.split y se le anteponen los argumentos
    de k6. Con un k6 nativo basta --k6-cmd "k6". Con contenedores, por ejemplo
    --k6-cmd "docker run --rm -i --network host grafana/k6", el comando
    resultante es "docker run ... grafana/k6 run ...". En ese caso hay que
    anadir un -v al comando para que docker/k6/prueba.js (se pasa siempre como
    ruta absoluta) sea visible dentro del contenedor; si no se monta, usa un
    k6 nativo.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import pathlib
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

RAIZ: pathlib.Path = pathlib.Path(__file__).resolve().parent.parent
RESULTADOS_POR_DEFECTO: pathlib.Path = RAIZ / "docker" / "resultados"
SCRIPT_K6: pathlib.Path = RAIZ / "docker" / "k6" / "prueba.js"
ANALISIS_PY: pathlib.Path = RAIZ / "docker" / "analisis" / "analizar.py"

DEPLOYMENT = "deployment/procesador"
SERVICIO = "svc/procesador"
ETIQUETA = "app=procesador"
TIMEOUT_K8S = "180s"
INTERVALO_SONDAS = 0.2
INTERVALO_RECURSOS = 5.0
ESPERA_URL = 30.0
RETARDO_FALLO_E4 = 15.0

# k6 termina con 99 cuando se supera un threshold. No es un fallo de la
# corrida: los JSON/CSV ya se escribieron y el resultado es una medición válida
# (por ejemplo, p95 > 1000 ms en E3 con muchos VUs).
K6_CODIGO_UMBRAL = 99
TREND_STATS = "avg,min,med,p(95),max"

CABECERA_RECURSOS = [
    "timestamp_iso", "escenario", "repeticion", "pod", "contenedor",
    "cpu", "cpu_milicores", "memoria", "memoria_MiB",
]
CABECERA_SONDAS = ["timestamp_iso", "tiempo_s", "estado", "codigo"]
CABECERA_RECUPERACION = [
    "repeticion", "pod_eliminado", "inicio_prueba_iso", "fallo_inyectado_iso",
    "primera_caida_iso", "primera_recuperacion_iso", "fin_prueba_iso",
    "tiempo_recuperacion_s", "interrupcion_s", "errores_http_pct", "notas",
]
CABECERA_PERSISTENCIA = [
    "repeticion", "partidas_antes", "partidas_despues", "partidas_esperadas",
    "guardadas", "perdidas", "duplicadas", "violaciones_antes",
    "violaciones_despues", "resultado", "notas",
]

ESCENARIOS_ORDEN = ["E1", "E2", "E3", "E4", "E5"]


class ExperimentError(RuntimeError):
    """Error de ejecucion que debe mostrarse al usuario con un mensaje claro."""


# ---------------------------------------------------------------------------
# Utilidades generales
# ---------------------------------------------------------------------------

def utc_iso(instante: float | None = None) -> str:
    """Devuelve un instante (o el actual) como ISO-8601 en UTC."""
    if instante is None:
        instante = time.time()
    return dt.datetime.fromtimestamp(instante, dt.timezone.utc).isoformat(
        timespec="milliseconds"
    )


def ventana_sin_consola() -> dict[str, Any]:
    """Opciones de subprocess para no abrir consola en Windows."""
    if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        return {"creationflags": int(subprocess.CREATE_NO_WINDOW)}
    return {}


def imprimir_comando(cmd: list[str], nota: str = "") -> None:
    """Muestra un comando de forma legible y reproducible."""
    sufijo = "   " + nota if nota else ""
    print("[CMD] " + shlex.join(cmd) + sufijo, flush=True)


def anadir_comando(reg: "RegistroEscenario", cmd: list[str]) -> None:
    """Anade un comando al registro del informe, evitando duplicados."""
    texto = shlex.join(cmd)
    if texto not in reg.comandos:
        reg.comandos.append(texto)


def anadir_archivos(reg: "RegistroEscenario", nombres: list[str]) -> None:
    """Anade nombres de archivo al registro del informe."""
    for nombre in nombres:
        if nombre not in reg.archivos:
            reg.archivos.append(nombre)


def ejecutar(
    cmd: list[str],
    cfg: "Config",
    *,
    capturar: bool = False,
    check: bool = True,
    timeout: float | None = None,
    codigos_aceptados: tuple[int, ...] = (),
) -> subprocess.CompletedProcess[str]:
    """Ejecuta una lista de argumentos sin shell; en dry-run solo la imprime.

    Lanza ExperimentError si el ejecutable no existe o si el codigo de salida
    es distinto de cero y check es True, salvo que esté en codigos_aceptados.
    """
    if cfg.dry_run:
        imprimir_comando(cmd, "(dry-run: no se ejecuta)")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    imprimir_comando(cmd)
    opciones: dict[str, Any] = {
        "check": False,
        "stdout": subprocess.PIPE if capturar else None,
        "stderr": subprocess.PIPE if capturar else None,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
        **ventana_sin_consola(),
    }
    try:
        resultado = subprocess.run(cmd, **opciones)
    except FileNotFoundError as exc:
        raise ExperimentError(
            "No se encontro el ejecutable '" + cmd[0]
            + "'. Instalalo o ajusta el PATH / --k6-cmd."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ExperimentError(
            "Tiempo de espera agotado al ejecutar: " + shlex.join(cmd)
        ) from exc
    except OSError as exc:
        raise ExperimentError(
            "No se pudo ejecutar " + shlex.join(cmd) + ": " + str(exc)
        ) from exc

    if check and resultado.returncode != 0:
        if resultado.returncode in codigos_aceptados:
            print(
                "[INFO] Codigo de salida " + str(resultado.returncode)
                + " aceptado (k6 signalizo un umbral superado; los datos se conservan).",
                flush=True,
            )
        else:
            detalle = ((resultado.stderr or "") + "\n" + (resultado.stdout or "")).strip()
            raise ExperimentError(
                "Falló " + shlex.join(cmd) + " (codigo "
                + str(resultado.returncode) + "). " + detalle[:800]
            )
    return resultado


def detener_proceso(proceso: subprocess.Popen[Any]) -> None:
    """Termina un proceso hijo de forma cooperativa y, si hace falta, lo mata."""
    if proceso.poll() is not None:
        return
    try:
        if os.name == "nt":
            proceso.terminate()
        else:
            proceso.send_signal(signal.SIGTERM)
    except (ProcessLookupError, OSError):
        return
    try:
        proceso.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            proceso.kill()
        except OSError:
            return
        try:
            proceso.wait(timeout=5)
        except subprocess.TimeoutExpired:
            print("[AVISO] El proceso hijo no respondio tras kill().", flush=True)


def http_get(url: str, timeout: float = 1.0) -> tuple[int, str]:
    """GET simple con urllib; devuelve (codigo, cuerpo). URLError se propaga."""
    peticion = urllib.request.Request(
        url, headers={"User-Agent": "experimentos.py/1.0"}
    )
    try:
        with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
            cuerpo = respuesta.read().decode("utf-8", "replace")
            return int(respuesta.status), cuerpo
    except urllib.error.HTTPError as exc:
        cuerpo = exc.read().decode("utf-8", "replace")
        return int(exc.code), cuerpo


def puerto_abierto(url: str, timeout: float = 0.5) -> bool:
    """Comprueba solo TCP, sin esperar una respuesta HTTP.

    Bajo carga extrema ``/salud`` consulta PostgreSQL y puede tardar más de
    1 s. Usarlo como sonda del port-forward hacía que el vigilante reiniciara
    el túnel mientras k6 estaba midiendo, generando miles de errores
    artificiales de conexión. TCP distingue "túnel caído" de "servidor lento".
    """
    destino = urlparse(url)
    host = destino.hostname or "127.0.0.1"
    puerto = destino.port or (443 if destino.scheme == "https" else 80)
    try:
        with socket.create_connection((host, puerto), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def esperar_url(url: str, segundos: float = ESPERA_URL) -> bool:
    """Espera hasta que la URL responda por HTTP (cualquier codigo)."""
    url_salud = url.rstrip("/") + "/salud"
    inicio = time.time()
    while time.time() - inicio < segundos:
        try:
            http_get(url_salud, timeout=1.0)
            return True
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            time.sleep(0.5)
    return False


def parsear_duracion(texto: str) -> float:
    """Convierte 60s, 2m o 1h a segundos; valida el formato."""
    valor = texto.strip()
    if not valor or valor[-1] not in ("s", "m", "h"):
        raise ExperimentError(
            "Duracion '" + texto + "' no valida; usa por ejemplo 60s, 2m o 1h."
        )
    numero = valor[:-1].replace(",", ".")
    try:
        cantidad = float(numero)
    except ValueError as exc:
        raise ExperimentError(
            "Duracion '" + texto + "' no valida; usa por ejemplo 60s, 2m o 1h."
        ) from exc
    if cantidad <= 0:
        raise ExperimentError("La duracion debe ser mayor que cero.")
    return cantidad * {"s": 1.0, "m": 60.0, "h": 3600.0}[valor[-1]]


# ---------------------------------------------------------------------------
# Configuracion, planificacion y comandos
# ---------------------------------------------------------------------------

@dataclass
class Config:
    """Opciones globales de una ejecucion."""

    escenario: str
    resultados: pathlib.Path
    url: str
    duracion: str
    k6_prefix: list[str]
    repeticiones: int
    sin_port_forward: bool
    no_analizar: bool
    dry_run: bool
    # Opcional: repetir solo corridas concretas, p. ej.
    # ("E3_vus100_rep5", "E4_rep1"). Útil para recuperar corridas anómalas
    # sin repetir todo un escenario.
    solo: tuple[str, ...] = ()


@dataclass(frozen=True)
class Corrida:
    """Una repeticion de un escenario."""

    nombre: str
    repeticion: int
    vus: int
    replicas: int
    tipo: str = "normal"


@dataclass
class RegistroEscenario:
    """Datos del escenario para el informe estado_experimentos.md."""

    escenario: str
    fecha_hora: str
    repeticiones: int
    archivos: list[str] = field(default_factory=list)
    comandos: list[str] = field(default_factory=list)


def construir_config(args: argparse.Namespace) -> Config:
    """Valida los argumentos de la CLI y construye la configuracion."""
    if args.repeticiones < 1:
        raise ExperimentError("--repeticiones debe ser al menos 1.")
    url = args.url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise ExperimentError("--url debe comenzar por http:// o https://")
    parsear_duracion(args.duracion)
    try:
        prefijo = shlex.split(args.k6_cmd)
    except ValueError as exc:
        raise ExperimentError("--k6-cmd no esta bien citado: " + str(exc)) from exc
    if not prefijo:
        raise ExperimentError("--k6-cmd no puede estar vacio.")
    resultados = (
        RESULTADOS_POR_DEFECTO
        if args.resultados is None
        else pathlib.Path(args.resultados).expanduser().resolve()
    )
    return Config(
        escenario=args.escenario,
        resultados=resultados,
        url=url,
        duracion=args.duracion,
        k6_prefix=prefijo,
        repeticiones=args.repeticiones,
        sin_port_forward=args.sin_port_forward,
        no_analizar=args.no_analizar,
        dry_run=args.dry_run,
        solo=tuple(x.strip() for x in args.solo.split(",") if x.strip()),
    )


def planificar(escenario: str, repeticiones: int) -> list[Corrida]:
    """Devuelve la lista ordenada de corridas de un escenario."""
    corridas: list[Corrida] = []
    for rep in range(1, repeticiones + 1):
        if escenario == "E1":
            corridas.append(Corrida("E1", rep, 10, 1))
        elif escenario == "E2":
            for replicas in (1, 2, 3):
                corridas.append(Corrida("E2_" + str(replicas) + "r", rep, 10, replicas))
        elif escenario == "E3":
            for vus in (10, 25, 50, 100):
                corridas.append(Corrida("E3_vus" + str(vus), rep, vus, 1))
        elif escenario == "E4":
            corridas.append(Corrida("E4", rep, 10, 2, "fallo"))
        elif escenario == "E5":
            corridas.append(Corrida("E5", rep, 10, 1, "persistencia"))
        else:
            raise ExperimentError("Escenario desconocido: " + escenario)
    return corridas


def cmd_escalar(replicas: int) -> list[str]:
    return ["kubectl", "scale", DEPLOYMENT, "--replicas=" + str(replicas)]


def cmd_rollout() -> list[str]:
    return ["kubectl", "rollout", "status", DEPLOYMENT, "--timeout=" + TIMEOUT_K8S]


def cmd_restart() -> list[str]:
    return ["kubectl", "rollout", "restart", DEPLOYMENT]


def cmd_pods_wide() -> list[str]:
    return ["kubectl", "get", "pods", "-l", ETIQUETA, "-o", "wide"]


def cmd_pods_name() -> list[str]:
    return ["kubectl", "get", "pods", "-l", ETIQUETA, "-o", "name"]


def cmd_pods_ready() -> list[str]:
    return ["kubectl", "get", "pods", "-l", ETIQUETA, "--no-headers"]


def cmd_wait_ready() -> list[str]:
    return [
        "kubectl", "wait", "--for=condition=Ready", "pod", "-l", ETIQUETA,
        "--timeout=" + TIMEOUT_K8S,
    ]


def cmd_top(contenedores: bool = True) -> list[str]:
    cmd = ["kubectl", "top", "pods", "-l", ETIQUETA]
    if contenedores:
        cmd.append("--containers")
    return cmd


def cmd_port_forward() -> list[str]:
    return ["kubectl", "port-forward", SERVICIO, "8080:8080"]


def cmd_analizar(cfg: Config) -> list[str]:
    return [sys.executable, ANALISIS_PY.as_posix(), cfg.resultados.as_posix()]


def cmd_k6(
    cfg: Config, corrida: Corrida, json_path: pathlib.Path, csv_path: pathlib.Path
) -> list[str]:
    """Construye la linea de k6 con rutas absolutas en formato POSIX."""
    return [
        *cfg.k6_prefix,
        "run",
        "-e", "URL=" + cfg.url,
        "-e", "VUS=" + str(corrida.vus),
        "-e", "DURACION=" + cfg.duracion,
        "-e", "JUGADORES=3",
        "-e", "ESCENARIO=" + corrida.nombre,
        "--summary-trend-stats=" + TREND_STATS,
        "--summary-export=" + json_path.as_posix(),
        "--out", "csv=" + csv_path.as_posix(),
        SCRIPT_K6.as_posix(),
    ]


def rutas(cfg: Config, corrida: Corrida) -> tuple[pathlib.Path, pathlib.Path]:
    """Rutas del resumen JSON y del CSV de k6 para una corrida."""
    base = cfg.resultados / (corrida.nombre + "_rep" + str(corrida.repeticion))
    return base.with_suffix(".json"), base.with_suffix(".csv")


# ---------------------------------------------------------------------------
# Lectura de metricas y del estado del servicio
# ---------------------------------------------------------------------------

def leer_json_k6(ruta: pathlib.Path) -> dict[str, Any] | None:
    """Lee el --summary-export de k6; avisa y devuelve None si no es util."""
    try:
        with ruta.open(encoding="utf-8") as archivo:
            datos = json.load(archivo)
    except (OSError, json.JSONDecodeError) as exc:
        print("[AVISO] No se pudo leer " + ruta.name + ": " + str(exc), flush=True)
        return None
    metricas = datos.get("metrics") if isinstance(datos, dict) else None
    if not isinstance(metricas, dict):
        return None
    # k6 guarda el detalle de cada check en root_group, no en metrics.
    # Lo copiamos con una clave interna para poder contar las respuestas 201.
    grupo = datos.get("root_group")
    if isinstance(grupo, dict) and isinstance(grupo.get("checks"), dict):
        for nombre, detalle in grupo["checks"].items():
            if "201" in str(nombre) and isinstance(detalle, dict):
                metricas = dict(metricas)
                metricas["_check_201"] = detalle
                break
    return metricas


def valor_metrica(metricas: dict[str, Any], nombre: str, clave: str) -> Any:
    """Obtiene un valor de una metrica de k6 (formatos nuevo y antiguo)."""
    metrica = metricas.get(nombre)
    if not isinstance(metrica, dict):
        return None
    valores = metrica.get("values", metrica)
    if not isinstance(valores, dict):
        return None
    return valores.get(clave)


def pct_errores(metricas: dict[str, Any]) -> float:
    """Porcentaje de solicitudes fallidas segun http_req_failed."""
    tasa = valor_metrica(metricas, "http_req_failed", "value")
    if tasa is None:
        tasa = valor_metrica(metricas, "http_req_failed", "rate")
    if tasa is None:
        pasa = valor_metrica(metricas, "http_req_failed", "passes") or 0
        falla = valor_metrica(metricas, "http_req_failed", "fails") or 0
        total = float(pasa) + float(falla)
        tasa = float(pasa) / total if total else 0.0
    try:
        return float(tasa) * 100.0
    except (TypeError, ValueError):
        return 0.0


def contar_201(metricas: dict[str, Any]) -> tuple[int | None, str]:
    """Cuenta respuestas 201 usando el check de k6 o una estimacion.

    El script docker/k6/prueba.js no etiqueta el codigo de respuesta, asi que
    si el resumen no trae el check se estima con http_reqs.count menos fallos.
    """
    detalle = metricas.get("_check_201")
    if isinstance(detalle, dict) and isinstance(detalle.get("passes"), (int, float)):
        return int(detalle["passes"]), "check 'estado 201' de k6 (root_group)"
    total = valor_metrica(metricas, "http_reqs", "count")
    if total is None:
        return None, "no hay metricas http_reqs.count"
    estimado = max(0, round(float(total) * (1.0 - pct_errores(metricas) / 100.0)))
    return estimado, (
        "estimado desde http_reqs.count=" + str(total) + " menos fallos"
    )


def consultar_estadisticas(url: str) -> tuple[int, int]:
    """GET /estadisticas -> (partidas, violacionesIntegridad)."""
    # /estadisticas cuenta tres vistas sobre ~100k partidas; la comprobación
    # completa tarda varios segundos y no debe confundirse con un timeout.
    codigo, cuerpo = http_get(url + "/estadisticas", timeout=10.0)
    if codigo >= 400:
        raise ExperimentError(
            "GET /estadisticas devolvio el codigo HTTP " + str(codigo)
        )
    try:
        datos = json.loads(cuerpo)
        return int(datos["partidas"]), int(datos["violacionesIntegridad"])
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ExperimentError(
            "Respuesta /estadisticas inesperada: " + str(exc)
        ) from exc


def convertir_cpu(texto: str) -> tuple[str, float | str]:
    """12m -> ('12m', 12.0); '1' -> ('1', 1000.0)."""
    limpio = texto.strip()
    try:
        if limpio.endswith("m"):
            valor = float(limpio[:-1])
            return limpio, round(valor, 3)
        return limpio, round(float(limpio) * 1000.0, 3)
    except ValueError:
        return limpio, ""


def convertir_memoria(texto: str) -> tuple[str, float | str]:
    """Convierte unidades de kubectl top a MiB (256Mi -> 256.0, 1Gi -> 1024.0)."""
    limpio = texto.strip()
    factores = [
        ("Ki", 1.0 / 1024.0), ("Mi", 1.0), ("Gi", 1024.0), ("Ti", 1048576.0),
        ("K", 1.0 / 1024.0), ("M", 1.0), ("G", 1024.0), ("T", 1048576.0),
    ]
    try:
        for sufijo, factor in factores:
            if limpio.endswith(sufijo):
                return limpio, round(float(limpio[:-len(sufijo)]) * factor, 3)
        return limpio, round(float(limpio) / 1048576.0, 3)
    except ValueError:
        return limpio, ""


def parsear_top(texto: str) -> list[tuple[str, str, str, float | str, str, float | str]]:
    """Parsea la salida de kubectl top pods --containers.

    Ignora cabeceras que contienen CPU(cores)/MEMORY(bytes) o empiezan por POD.
    Solo acepta filas con al menos tres columnas.
    """
    filas: list[tuple[str, str, str, float | str, str, float | str]] = []
    for linea in texto.splitlines():
        if not linea.strip():
            continue
        if "CPU(" in linea or "MEMORY(" in linea:
            continue
        partes = linea.split()
        if len(partes) < 3 or partes[0].upper() == "POD":
            continue
        pod = partes[0]
        contenedor = partes[1] if len(partes) >= 4 else "-"
        cpu, milicores = convertir_cpu(partes[-2])
        memoria, mib = convertir_memoria(partes[-1])
        filas.append((pod, contenedor, cpu, milicores, memoria, mib))
    return filas


# ---------------------------------------------------------------------------
# Hilos daemon de muestreo
# ---------------------------------------------------------------------------

class MuestreadorRecursos(threading.Thread):
    """Escribe recursos_<escenario>_repN.csv cada 5 segundos."""

    def __init__(self, cfg: Config, corrida: Corrida, ruta: pathlib.Path) -> None:
        super().__init__(daemon=True, name="recursos-" + corrida.nombre)
        self.cfg = cfg
        self.corrida = corrida
        self.ruta = ruta
        self._parar = threading.Event()

    def detener(self) -> None:
        self._parar.set()
        self.join(timeout=INTERVALO_RECURSOS + 5.0)

    def run(self) -> None:
        with self.ruta.open("w", newline="", encoding="utf-8-sig") as archivo:
            escritor = csv.writer(archivo)
            escritor.writerow(CABECERA_RECURSOS)
            archivo.flush()
            aviso_escrito = False
            while not self._parar.wait(INTERVALO_RECURSOS):
                resultado = ejecutar(cmd_top(), self.cfg, capturar=True, check=False)
                texto = resultado.stdout or ""
                if resultado.returncode != 0 or not texto.strip():
                    if not aviso_escrito:
                        detalle = (resultado.stderr or texto or "").strip()
                        nota = "metrics-server no disponible"
                        if detalle:
                            nota += ": " + detalle.replace("\n", " ")[:180]
                        escritor.writerow([
                            utc_iso(), self.corrida.nombre, self.corrida.repeticion,
                            "-", "-", "NO_DISPONIBLE", "", "NO_DISPONIBLE", nota,
                        ])
                        archivo.flush()
                        aviso_escrito = True
                    continue
                instante = utc_iso()
                for pod, contenedor, cpu, milicores, memoria, mib in parsear_top(texto):
                    escritor.writerow([
                        instante, self.corrida.nombre, self.corrida.repeticion,
                        pod, contenedor, cpu, milicores, memoria, mib,
                    ])
                archivo.flush()


class SondasSalud(threading.Thread):
    """Sonda GET /salud cada 0.2 s y escribe sondas_E4_repN.csv."""

    def __init__(self, url: str, ruta: pathlib.Path, inicio_epoch: float) -> None:
        super().__init__(daemon=True, name="sondas-salud")
        self.url = url
        self.ruta = ruta
        self.inicio_epoch = inicio_epoch
        self._parar = threading.Event()

    def detener(self) -> None:
        self._parar.set()
        self.join(timeout=3.0)

    def run(self) -> None:
        with self.ruta.open("w", newline="", encoding="utf-8-sig") as archivo:
            escritor = csv.writer(archivo)
            escritor.writerow(CABECERA_SONDAS)
            archivo.flush()
            while not self._parar.wait(INTERVALO_SONDAS):
                instante = time.time()
                try:
                    codigo, _ = http_get(self.url + "/salud", timeout=1.0)
                    estado = "OK" if codigo < 400 else "FALLO"
                except Exception:
                    # Cualquier error de red cuenta como caida de la sonda.
                    codigo, estado = 0, "FALLO"
                escritor.writerow([
                    utc_iso(instante), round(instante - self.inicio_epoch, 3),
                    estado, codigo,
                ])
                archivo.flush()


def calcular_recuperacion(
    ruta_sondas: pathlib.Path, inicio_epoch: float, fallo_epoch: float
) -> dict[str, Any]:
    """Calcula caida, recuperacion y ventanas de interrupcion desde las sondas."""
    resultado: dict[str, Any] = {
        "primera_caida": "", "primera_recuperacion": "",
        "tiempo_recuperacion_s": "", "interrupcion_s": 0.0, "observado": False,
    }
    try:
        with ruta_sondas.open(newline="", encoding="utf-8-sig") as archivo:
            filas = list(csv.DictReader(archivo))
    except (OSError, csv.Error):
        return resultado

    fallo_rel = fallo_epoch - inicio_epoch
    posteriores: list[tuple[float, str, str]] = []
    for fila in filas:
        try:
            rel = float(fila["tiempo_s"])
        except (KeyError, TypeError, ValueError):
            continue
        if rel < fallo_rel - 0.05:
            continue
        estado = str(fila.get("estado", "")).strip().upper()
        posteriores.append((rel, estado, str(fila.get("timestamp_iso", ""))))

    interrupcion = 0.0
    inicio_ventana: float | None = None
    ultimo = fallo_rel
    for rel, estado, marca in posteriores:
        ultimo = rel
        if estado != "OK":
            if not resultado["observado"]:
                resultado["observado"] = True
                resultado["primera_caida"] = marca
            if inicio_ventana is None:
                inicio_ventana = rel
        elif inicio_ventana is not None:
            interrupcion += max(0.0, rel - inicio_ventana)
            inicio_ventana = None
            if not resultado["primera_recuperacion"] and resultado["observado"]:
                resultado["primera_recuperacion"] = marca
                resultado["tiempo_recuperacion_s"] = round(rel - fallo_rel, 3)
    if inicio_ventana is not None:
        interrupcion += max(0.0, ultimo + INTERVALO_SONDAS - inicio_ventana)

    resultado["interrupcion_s"] = round(interrupcion, 3)
    return resultado


# ---------------------------------------------------------------------------
# Operaciones de Kubernetes
# ---------------------------------------------------------------------------

def escalar(cfg: Config, replicas: int, reg: "RegistroEscenario") -> None:
    """Escala el Deployment y espera a que el rollout termine."""
    cmd_escala = cmd_escalar(replicas)
    cmd_estado = cmd_rollout()
    anadir_comando(reg, cmd_escala)
    anadir_comando(reg, cmd_estado)
    ejecutar(cmd_escala, cfg)
    ejecutar(cmd_estado, cfg)


def obtener_pod(cfg: Config, reg: "RegistroEscenario") -> str:
    """Devuelve el nombre de un pod del Deployment, sin el prefijo 'pod/'.

    ``kubectl get pods -o name`` imprime ``pod/<nombre>``. Ese prefijo no se
    puede pasar como argumento a ``kubectl delete pod`` (kubectl exige
    ``kubectl delete pod <nombre>`` o ``kubectl delete pod/<nombre>``, pero no
    ambas formas a la vez), por eso se elimina aquí.
    """
    cmd = cmd_pods_name()
    anadir_comando(reg, cmd)
    resultado = ejecutar(cmd, cfg, capturar=True)
    if cfg.dry_run:
        return "procesador-ejemplo"
    nombres = [
        linea.strip().removeprefix("pod/")
        for linea in (resultado.stdout or "").splitlines()
        if linea.strip().startswith("pod/")
    ]
    if not nombres:
        raise ExperimentError("No se encontro ningun pod con " + ETIQUETA)
    return nombres[0]


def pod_listo(estado: str) -> bool:
    """True si una columna READY es 1/1, 2/2, etc."""
    try:
        listo, total = estado.split("/", 1)
        return int(listo) >= 1 and int(listo) == int(total)
    except (ValueError, TypeError):
        return False


def esperar_pods_ready(
    cfg: Config, esperados: int, reg: "RegistroEscenario"
) -> None:
    """Espera a que haya de nuevo `esperados` pods Ready."""
    cmd_espera = cmd_wait_ready()
    cmd_sondeo = cmd_pods_ready()
    anadir_comando(reg, cmd_espera)
    anadir_comando(reg, cmd_sondeo)
    ejecutar(cmd_espera, cfg, check=False)
    if cfg.dry_run:
        return
    inicio = time.time()
    while time.time() - inicio < parsear_duracion(TIMEOUT_K8S):
        resultado = ejecutar(cmd_sondeo, cfg, capturar=True, check=False)
        ready = 0
        for linea in (resultado.stdout or "").splitlines():
            partes = linea.split()
            if len(partes) > 1 and pod_listo(partes[1]):
                ready += 1
        if ready >= esperados:
            print("[INFO] Hay " + str(ready) + " pod(s) Ready.", flush=True)
            return
        time.sleep(2.0)
    raise ExperimentError(
        "No se alcanzaron " + str(esperados) + " pods Ready antes del timeout."
    )


#: Proceso de ``kubectl port-forward`` vigente. Se guarda a nivel de módulo
#: porque E4 necesita reabrirlo cuando el pod al que apuntaba se elimina.
_PORT_FORWARD: subprocess.Popen[Any] | None = None


def iniciar_port_forward(cfg: Config) -> subprocess.Popen[Any] | None:
    """Lanza kubectl port-forward y espera a que la URL responda."""
    global _PORT_FORWARD
    cmd = cmd_port_forward()
    if cfg.sin_port_forward:
        print("[INFO] --sin-port-forward: no se lanza kubectl port-forward.", flush=True)
        if not cfg.dry_run and not esperar_url(cfg.url, segundos=5.0):
            print("[AVISO] La URL " + cfg.url + " no responde.", flush=True)
        return None
    if cfg.dry_run:
        imprimir_comando(cmd, "(se mantendria abierto durante toda la ejecucion)")
        return None
    print("[INFO] Iniciando port-forward hacia " + SERVICIO + "...", flush=True)
    proceso = subprocess.Popen(
        cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        **ventana_sin_consola()
    )
    if not esperar_url(cfg.url):
        detener_proceso(proceso)
        raise ExperimentError(
            "La URL " + cfg.url + " no respondio tras "
            + str(int(ESPERA_URL)) + " s de port-forward."
        )
    print("[INFO] Servicio accesible en " + cfg.url, flush=True)
    _PORT_FORWARD = proceso
    return proceso


def detener_port_forward() -> None:
    """Cierra el port-forward vigente, si hay uno."""
    global _PORT_FORWARD
    if _PORT_FORWARD is not None:
        print("[INFO] Deteniendo port-forward...", flush=True)
        detener_proceso(_PORT_FORWARD)
        _PORT_FORWARD = None


def reiniciar_port_forward(cfg: Config) -> None:
    """Reabre el túnel tras un cambio de pods (necesario en E4).

    ``kubectl port-forward svc/...`` elige un pod y no conmuta automáticamente
    si ese pod desaparece. Sin reiniciarlo, k6 mediría errores de conexión
    locales en lugar del comportamiento real del Service de Kubernetes.
    """
    if cfg.sin_port_forward or cfg.dry_run:
        return
    detener_port_forward()
    print("[INFO] Reabriendo port-forward tras la recuperacion de los pods...", flush=True)
    iniciar_port_forward(cfg)


class VigilantePortForward(threading.Thread):
    """Reabre el túnel local solo si ``kubectl port-forward`` ha muerto.

    Se comprueba TCP y el estado del proceso, no ``GET /salud``: bajo carga
    alta esa sonda consulta PostgreSQL y puede tardar más de 1 s, lo que hacía
    que el vigilante reiniciara el túnel cada pocos segundos y llenara k6 de
    errores de conexión artificiales.
    """

    def __init__(self, cfg: Config) -> None:
        super().__init__(daemon=True, name="vigilante-port-forward")
        self.cfg = cfg
        self.alto = threading.Event()
        self.fallos = 0

    def detener(self) -> None:
        self.alto.set()

    def run(self) -> None:
        while not self.alto.wait(1.5):
            if self.cfg.dry_run or self.cfg.sin_port_forward:
                continue
            caido = (
                _PORT_FORWARD is not None
                and _PORT_FORWARD.poll() is not None
            )
            if caido or not puerto_abierto(self.cfg.url):
                self.fallos += 1
            else:
                self.fallos = 0
                continue
            if self.fallos >= 2:
                print(
                    "[INFO] Port-forward caido; reabriendo (vigilante).",
                    flush=True,
                )
                self.fallos = 0
                try:
                    reiniciar_port_forward(self.cfg)
                except ExperimentError as exc:
                    print("[AVISO] No se pudo reabrir: " + str(exc), flush=True)


# ---------------------------------------------------------------------------
# Ejecucion de corridas
# ---------------------------------------------------------------------------

def nombre_recursos(corrida: Corrida) -> str:
    return "recursos_" + corrida.nombre + "_rep" + str(corrida.repeticion) + ".csv"


def corrida_normal(
    cfg: Config, corrida: Corrida, reg: "RegistroEscenario"
) -> None:
    """Ejecuta una corrida estandar (E1, E2, E3) con muestreo de recursos."""
    json_path, csv_path = rutas(cfg, corrida)
    cmd = cmd_k6(cfg, corrida, json_path, csv_path)
    anadir_comando(reg, cmd)
    anadir_archivos(reg, [
        json_path.name, csv_path.name, nombre_recursos(corrida),
    ])
    if cfg.dry_run:
        ejecutar(cmd, cfg)
        anadir_comando(reg, cmd_top())
        imprimir_comando(cmd_top(), "(hilo daemon, cada 5 s)")
        return

    cfg.resultados.mkdir(parents=True, exist_ok=True)
    muestreador = MuestreadorRecursos(
        cfg, corrida, cfg.resultados / nombre_recursos(corrida)
    )
    muestreador.start()
    try:
        ejecutar(cmd, cfg, codigos_aceptados=(K6_CODIGO_UMBRAL,))
    finally:
        muestreador.detener()


def corrida_fallo(
    cfg: Config, corrida: Corrida, reg: "RegistroEscenario"
) -> None:
    """E4: k6 en segundo plano, eliminacion de un pod y sondas de /salud."""
    json_path, csv_path = rutas(cfg, corrida)
    sondas_path = cfg.resultados / (
        "sondas_" + corrida.nombre + "_rep" + str(corrida.repeticion) + ".csv"
    )
    recuperacion_path = cfg.resultados / (
        "recuperacion_" + corrida.nombre + "_rep" + str(corrida.repeticion) + ".csv"
    )
    cmd = cmd_k6(cfg, corrida, json_path, csv_path)
    anadir_comando(reg, cmd)
    anadir_archivos(reg, [
        json_path.name, csv_path.name, nombre_recursos(corrida),
        sondas_path.name, recuperacion_path.name,
    ])

    if cfg.dry_run:
        ejecutar(cmd, cfg)
        imprimir_comando(cmd_pods_name(), "(selecciona el pod a eliminar)")
        borrar = ["kubectl", "delete", "pod", "procesador-ejemplo"]
        anadir_comando(reg, borrar)
        ejecutar(borrar, cfg)
        anadir_comando(reg, cmd_wait_ready())
        ejecutar(cmd_wait_ready(), cfg)
        anadir_comando(reg, cmd_pods_ready())
        ejecutar(cmd_pods_ready(), cfg, capturar=True)
        anadir_comando(reg, cmd_top())
        imprimir_comando(cmd_top(), "(hilo daemon, cada 5 s)")
        print(
            "[INFO] Se sondearia GET " + cfg.url + "/salud cada 0.2 s "
            "(dry-run: no se ejecuta).",
            flush=True,
        )
        return

    cfg.resultados.mkdir(parents=True, exist_ok=True)
    inicio_epoch = time.time()
    inicio_iso = utc_iso(inicio_epoch)
    sonda = SondasSalud(cfg.url, sondas_path, inicio_epoch)
    muestreador = MuestreadorRecursos(
        cfg, corrida, cfg.resultados / nombre_recursos(corrida)
    )
    sonda.start()
    muestreador.start()

    proceso: subprocess.Popen[Any] | None = None
    pod_eliminado = ""
    fallo_epoch: float | None = None
    fallo_iso = ""
    fin_epoch: float | None = None
    fin_iso = ""
    try:
        proceso = subprocess.Popen(cmd)
        print(
            "[INFO] k6 iniciado en segundo plano (PID " + str(proceso.pid)
            + "); el fallo se inyectara en "
            + str(int(RETARDO_FALLO_E4)) + " s.",
            flush=True,
        )
        time.sleep(RETARDO_FALLO_E4)
        pod_eliminado = obtener_pod(cfg, reg)
        fallo_epoch = time.time()
        fallo_iso = utc_iso(fallo_epoch)
        borrar = ["kubectl", "delete", "pod", pod_eliminado]
        anadir_comando(reg, borrar)
        print("[INFO] Eliminando " + pod_eliminado + " a las " + fallo_iso, flush=True)
        ejecutar(borrar, cfg)
        esperar_pods_ready(cfg, corrida.replicas, reg)
        # El port-forward apuntaba al pod eliminado: reabrirlo para que k6
        # vuelva a hablar con el Service y no con un socket local huérfano.
        reiniciar_port_forward(cfg)
        limite = parsear_duracion(cfg.duracion) + 180.0
        try:
            proceso.wait(timeout=limite)
        except subprocess.TimeoutExpired:
            print("[AVISO] k6 no termino a tiempo; se detiene el proceso.", flush=True)
            detener_proceso(proceso)
        fin_epoch = time.time()
        fin_iso = utc_iso(fin_epoch)
    finally:
        if proceso is not None and proceso.poll() is None:
            print("[AVISO] Terminando el proceso k6.", flush=True)
            detener_proceso(proceso)
        sonda.detener()
        muestreador.detener()
        if fin_epoch is None:
            fin_epoch = time.time()
            fin_iso = utc_iso(fin_epoch)

    metricas = leer_json_k6(json_path)
    errores = round(pct_errores(metricas), 3) if metricas is not None else ""
    notas: list[str] = []
    if fallo_epoch is None:
        caida = ""
        recuperacion = ""
        tiempo_recuperacion: float | str = 0.0
        interrupcion: float | str = 0.0
        notas.append("No se pudo inyectar el fallo (sin pod o fallo kubectl delete).")
    else:
        datos = calcular_recuperacion(sondas_path, inicio_epoch, fallo_epoch)
        caida = str(datos["primera_caida"] or "")
        recuperacion = str(datos["primera_recuperacion"] or "")
        tiempo_recuperacion = datos["tiempo_recuperacion_s"]
        interrupcion = datos["interrupcion_s"]
        if not datos["observado"]:
            tiempo_recuperacion = 0.0
            interrupcion = 0.0
            notas.append(
                "No se observo caida en /salud tras eliminar el pod "
                "(otra replica atendio las sondas o la caida fue menor a 0.2 s)."
            )
        elif not recuperacion:
            notas.append("No se observo recuperacion de /salud antes de finalizar k6.")

    with recuperacion_path.open("w", newline="", encoding="utf-8-sig") as archivo:
        escritor = csv.writer(archivo)
        escritor.writerow(CABECERA_RECUPERACION)
        escritor.writerow([
            corrida.repeticion, pod_eliminado, inicio_iso, fallo_iso, caida,
            recuperacion, fin_iso, tiempo_recuperacion, interrupcion, errores,
            "; ".join(notas),
        ])
    print("[INFO] Guarde " + recuperacion_path.name, flush=True)


def corrida_persistencia(
    cfg: Config, corrida: Corrida, reg: "RegistroEscenario"
) -> None:
    """E5: cuenta antes/despues de reiniciar el Deployment."""
    json_path, csv_path = rutas(cfg, corrida)
    persistencia_path = cfg.resultados / (
        "persistencia_E5_rep" + str(corrida.repeticion) + ".csv"
    )
    cmd = cmd_k6(cfg, corrida, json_path, csv_path)
    anadir_comando(reg, cmd)
    anadir_comando(reg, cmd_restart())
    anadir_comando(reg, cmd_rollout())
    anadir_archivos(reg, [
        json_path.name, csv_path.name, nombre_recursos(corrida),
        persistencia_path.name,
    ])

    if cfg.dry_run:
        print("[INFO] Se consultaria GET " + cfg.url + "/estadisticas antes/despues.", flush=True)
        ejecutar(cmd, cfg)
        ejecutar(cmd_restart(), cfg)
        ejecutar(cmd_rollout(), cfg)
        anadir_comando(reg, cmd_top())
        imprimir_comando(cmd_top(), "(hilo daemon, cada 5 s)")
        return

    cfg.resultados.mkdir(parents=True, exist_ok=True)
    notas: list[str] = []
    antes: int | None = None
    violaciones_antes: int | None = None
    try:
        antes, violaciones_antes = consultar_estadisticas(cfg.url)
    except (ExperimentError, urllib.error.URLError, OSError) as exc:
        notas.append("No se pudo consultar /estadisticas antes: " + str(exc))

    muestreador = MuestreadorRecursos(
        cfg, corrida, cfg.resultados / nombre_recursos(corrida)
    )
    muestreador.start()
    try:
        ejecutar(cmd, cfg, codigos_aceptados=(K6_CODIGO_UMBRAL,))
    finally:
        muestreador.detener()

    ejecutar(cmd_restart(), cfg)
    ejecutar(cmd_rollout(), cfg)
    # El restart sustituye el pod al que apuntaba el port-forward.
    reiniciar_port_forward(cfg)
    if not esperar_url(cfg.url, segundos=30.0):
        notas.append("El servicio no respondio tras el restart.")
        print("[AVISO] El servicio no respondio tras el restart.", flush=True)

    despues: int | None = None
    violaciones_despues: int | None = None
    try:
        despues, violaciones_despues = consultar_estadisticas(cfg.url)
    except (ExperimentError, urllib.error.URLError, OSError) as exc:
        notas.append("No se pudo consultar /estadisticas despues: " + str(exc))

    metricas = leer_json_k6(json_path)
    solicitudes, origen = (None, "sin metricas") if metricas is None else contar_201(metricas)
    notas.append(
        "partidas_esperadas usa " + origen
        + ". El script k6 actual no distingue respuestas 201 de 200 duplicadas; "
        "esas duplicadas no se pueden detectar con esta medición."
    )

    # 'esperadas' y 'despues' son totales acumulados; 'guardadas' es el
    # incremento. Perdidas y duplicadas se comparan entre totales, no contra
    # el incremento (comparar esperadas-guardadas contaría las partidas previas).
    esperadas = antes + solicitudes if antes is not None and solicitudes is not None else None
    guardadas = despues - antes if antes is not None and despues is not None else None
    perdidas = (
        max(0, esperadas - despues)
        if esperadas is not None and despues is not None else None
    )
    duplicadas = (
        max(0, despues - esperadas)
        if esperadas is not None and despues is not None else None
    )
    resultado = (
        "OK"
        if violaciones_despues == 0 and perdidas == 0 and duplicadas == 0
        else "REVISAR"
    )
    if violaciones_despues is None:
        notas.append("Falta el contador de violaciones de integridad.")

    with persistencia_path.open("w", newline="", encoding="utf-8-sig") as archivo:
        escritor = csv.writer(archivo)
        escritor.writerow(CABECERA_PERSISTENCIA)
        escritor.writerow([
            corrida.repeticion,
            "" if antes is None else antes,
            "" if despues is None else despues,
            "" if esperadas is None else esperadas,
            "" if guardadas is None else guardadas,
            "" if perdidas is None else perdidas,
            "" if duplicadas is None else duplicadas,
            "" if violaciones_antes is None else violaciones_antes,
            "" if violaciones_despues is None else violaciones_despues,
            resultado,
            "; ".join(notas),
        ])
    print("[INFO] Guarde " + persistencia_path.name + " (" + resultado + ")", flush=True)


def ejecutar_escenario(
    cfg: Config, escenario: str, registros: list[RegistroEscenario]
) -> int:
    """Ejecuta todas las repeticiones de un escenario; devuelve el numero de fallos."""
    corridas = planificar(escenario, cfg.repeticiones)
    if cfg.solo:
        corridas = [
            c for c in corridas
            if c.nombre + "_rep" + str(c.repeticion) in cfg.solo
        ]
        if not corridas:
            raise ExperimentError(
                "--solo no seleccionó ninguna corrida de " + escenario
                + ". Revisa los nombres (p. ej. E3_vus100_rep5)."
            )
        print(
            "[INFO] --solo: " + str(len(corridas)) + " corrida(s) seleccionada(s).",
            flush=True,
        )
    reg = RegistroEscenario(escenario, utc_iso(), len(corridas))
    fallos = 0
    try:
        if escenario in ("E1", "E3", "E5"):
            escalar(cfg, 1, reg)
        elif escenario == "E4":
            escalar(cfg, 2, reg)
        for corrida in corridas:
            print(
                "\n=== " + escenario + " repeticion " + str(corrida.repeticion)
                + " (" + str(corrida.vus) + " VUS, "
                + str(corrida.replicas) + " replica(s)) ===",
                flush=True,
            )
            try:
                if escenario == "E2":
                    escalar(cfg, corrida.replicas, reg)
                if corrida.tipo == "fallo":
                    corrida_fallo(cfg, corrida, reg)
                elif corrida.tipo == "persistencia":
                    corrida_persistencia(cfg, corrida, reg)
                else:
                    corrida_normal(cfg, corrida, reg)
            except ExperimentError as exc:
                fallos += 1
                print(
                    "[ERROR] Fallo " + corrida.nombre + "_rep"
                    + str(corrida.repeticion) + ": " + str(exc),
                    flush=True,
                )
    except ExperimentError as exc:
        fallos += 1
        print("[ERROR] No se pudo preparar " + escenario + ": " + str(exc), flush=True)
    finally:
        if escenario == "E5":
            try:
                escalar(cfg, 1, reg)
            except ExperimentError as exc:
                fallos += 1
                print("[ERROR] No se pudo restaurar 1 replica: " + str(exc), flush=True)
        registros.append(reg)
    return fallos


# ---------------------------------------------------------------------------
# Verificacion e informe
# ---------------------------------------------------------------------------

def verificar(cfg: Config) -> int:
    """Comprueba herramientas, pods y disponibilidad de metrics-server."""
    ruta_kubectl = shutil.which("kubectl")
    if ruta_kubectl:
        print("[OK] kubectl encontrado: " + ruta_kubectl, flush=True)
    else:
        print("[ERROR] No se encontro kubectl en el PATH.", flush=True)

    ejecutable = cfg.k6_prefix[0]
    ruta_k6 = shutil.which(ejecutable)
    if ruta_k6:
        print("[OK] k6 encontrado: " + ruta_k6, flush=True)
    else:
        print(
            "[ERROR] No se encontro '" + ejecutable
            + "' en el PATH. Ajusta --k6-cmd.",
            flush=True,
        )

    print("\n[INFO] Estado de los pods:", flush=True)
    resultado = ejecutar(cmd_pods_wide(), cfg, capturar=True, check=False)
    if not cfg.dry_run:
        if (resultado.stdout or "").strip():
            print(resultado.stdout.strip(), flush=True)
        if (resultado.stderr or "").strip():
            print(resultado.stderr.strip(), flush=True)

    print("\n[INFO] Comprobando metrics-server:", flush=True)
    resultado_top = ejecutar(cmd_top(contenedores=False), cfg, capturar=True, check=False)
    if cfg.dry_run:
        print("[INFO] (dry-run: no se comprueba metrics-server)", flush=True)
    elif resultado_top.returncode == 0:
        print("[OK] kubectl top pods funciona.", flush=True)
        if (resultado_top.stdout or "").strip():
            print(resultado_top.stdout.strip(), flush=True)
    else:
        print(
            "[AVISO] kubectl top pods no funciona: probablemente falta "
            "metrics-server. CPU/memoria se registraran como NO_DISPONIBLE.",
            flush=True,
        )
        if (resultado_top.stderr or "").strip():
            print(resultado_top.stderr.strip()[:500], flush=True)

    return 0 if ruta_kubectl and ruta_k6 else 1


def escribir_estado(cfg: Config, registros: list[RegistroEscenario]) -> None:
    """Escribe (o muestra en dry-run) estado_experimentos.md."""
    lineas = [
        "# Estado de los experimentos",
        "",
        "Generado: " + utc_iso() + " (UTC).",
        "Resultados: " + cfg.resultados.as_posix(),
        "",
        "| Escenario | Fecha/hora | Repeticiones | Archivos generados | Comandos usados |",
        "|---|---|---:|---|---|",
    ]
    for reg in registros:
        archivos = ", ".join("`" + nombre + "`" for nombre in reg.archivos) or "-"
        comandos = "<br>".join("`" + cmd + "`" for cmd in reg.comandos) or "-"
        lineas.append(
            "| " + reg.escenario + " | " + reg.fecha_hora + " | "
            + str(reg.repeticiones) + " | " + archivos + " | " + comandos + " |"
        )
    modo = "simulado (--dry-run)" if cfg.dry_run else "real"
    lineas.extend([
        "",
        "- Modo de esta ejecucion: **" + modo + "**.",
        "- **Nota:** los datos son reales solo si se ejecuto sin `--dry-run`. "
        "En modo simulado no se ejecuta ningun comando ni se crean archivos.",
        "- `--no-analizar` omite el resumen de analizar.py, pero no afecta a "
        "los CSV/JSON generados por k6.",
        "- `NO_DISPONIBLE` en recursos indica que kubectl top no funciono "
        "(normalmente por falta de metrics-server).",
        "",
    ])
    contenido = "\n".join(lineas)
    if cfg.dry_run:
        print("\n--- estado_experimentos.md (dry-run: no se crea el archivo) ---")
        print(contenido, flush=True)
        return
    cfg.resultados.mkdir(parents=True, exist_ok=True)
    ruta = cfg.resultados / "estado_experimentos.md"
    ruta.write_text(contenido, encoding="utf-8")
    print("[INFO] Guarde " + ruta.as_posix(), flush=True)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    """Punto de entrada de la herramienta."""
    parser = argparse.ArgumentParser(
        prog="experimentos.py",
        description="Orquesta los experimentos E1..E5 del procesador de Blackjack.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Ejemplos:\n"
            "  python scripts/experimentos.py verificar\n"
            "  python scripts/experimentos.py all --repeticiones 5\n"
            "  python scripts/experimentos.py E4 --dry-run\n"
        ),
    )
    parser.add_argument(
        "escenario",
        choices=["verificar", *ESCENARIOS_ORDEN, "all"],
        help="experimento a ejecutar o 'verificar'/'all'",
    )
    parser.add_argument("--repeticiones", type=int, default=5, help="repeticiones (5)")
    parser.add_argument("--duracion", default="60s", help="duracion de k6 (60s)")
    parser.add_argument(
        "--url", default="http://127.0.0.1:8080", help="URL base del servicio"
    )
    parser.add_argument(
        "--k6-cmd", default="k6",
        help="comando k6 (se interpreta con shlex.split); por defecto 'k6'",
    )
    parser.add_argument(
        "--resultados", default=None,
        help="carpeta de resultados (por defecto docker/resultados)",
    )
    parser.add_argument(
        "--sin-port-forward", action="store_true",
        help="no lanzar kubectl port-forward",
    )
    parser.add_argument(
        "--no-analizar", action="store_true",
        help="no ejecutar docker/analisis/analizar.py al final",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="imprimir todos los comandos sin ejecutarlos ni crear archivos",
    )
    parser.add_argument(
        "--solo", default="",
        help="repetir solo corridas concretas, separadas por comas "
             "(p. ej. E3_vus100_rep5,E4_rep1)",
    )
    args = parser.parse_args(argv)

    try:
        cfg = construir_config(args)
        if args.escenario == "verificar":
            return verificar(cfg)

        if cfg.dry_run:
            print("[DRY-RUN] No se ejecutara ningun comando ni se crearan archivos.\n")
        else:
            if shutil.which("kubectl") is None:
                raise ExperimentError(
                    "No se encontro kubectl en el PATH; configuralo o usa --dry-run."
                )
            if shutil.which(cfg.k6_prefix[0]) is None:
                raise ExperimentError(
                    "No se encontro '" + cfg.k6_prefix[0]
                    + "' en el PATH; ajusta --k6-cmd."
                )
            cfg.resultados.mkdir(parents=True, exist_ok=True)

        escenarios = (
            list(ESCENARIOS_ORDEN) if args.escenario == "all" else [args.escenario]
        )
        registros: list[RegistroEscenario] = []
        fallos = 0
        vigilante: VigilantePortForward | None = None
        try:
            iniciar_port_forward(cfg)
            if not cfg.dry_run and not cfg.sin_port_forward:
                vigilante = VigilantePortForward(cfg)
                vigilante.start()
            for escenario in escenarios:
                fallos += ejecutar_escenario(cfg, escenario, registros)

            cmd_analisis = cmd_analizar(cfg)
            if cfg.dry_run:
                imprimir_comando(cmd_analisis, "(dry-run: se omitiria)")
                print("[INFO] Se omite el analisis por --dry-run.", flush=True)
            elif cfg.no_analizar:
                print("[INFO] Se omite el analisis por --no-analizar.", flush=True)
            else:
                print("\n[INFO] Analizando resultados...", flush=True)
                analisis = ejecutar(cmd_analisis, cfg, check=False)
                if analisis.returncode != 0:
                    print(
                        "[AVISO] analizar.py termino con codigo "
                        + str(analisis.returncode) + ". Revise los archivos JSON.",
                        flush=True,
                    )
            escribir_estado(cfg, registros)
        finally:
            if vigilante is not None:
                vigilante.detener()
            detener_port_forward()

        if fallos:
            print(
                "[FIN] Hubo " + str(fallos) + " incidencia(s); revise los mensajes.",
                file=sys.stderr,
                flush=True,
            )
            return 1
        print(
            "[FIN] Experimentos completados. Resultados en "
            + cfg.resultados.as_posix(),
            flush=True,
        )
        return 0
    except ExperimentError as exc:
        print("[ERROR] " + str(exc), file=sys.stderr, flush=True)
        return 1
    except KeyboardInterrupt:
        print("\n[INTERRUMPIDO] Ejecucion cancelada por el usuario.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())

