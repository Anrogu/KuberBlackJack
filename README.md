# Blackjack distribuido: hilos, semáforos, Kubernetes y pruebas de carga

Este repositorio contiene una simulación de Blackjack en Java 17 que sirve para estudiar concurrencia, sincronización, contenedores y comportamiento de un servicio bajo carga. Hay dos mundos claramente separados:

- **`src/`**: demostración local, en modo consola, con hilos y un `Semaphore` que protege la baraja.
- **`docker/`**: versión distribuida. El componente principal es una API HTTP replicable (`docker/procesador`) que persiste cada partida en PostgreSQL. Opcionalmente, un cliente interactivo (`docker/jugadores`) habla con un servidor TCP de baraja (`docker/crupier`).

La API no usa FastAPI: la guía sugería Python + FastAPI, pero se implementó con **Java 17 y `com.sun.net.httpserver.HttpServer`** del JDK. La decisión evita dependencias de framework y mantiene la misma semántica REST; la lógica concurrente y la persistencia son las que se estudian en el curso.

Este manual y el informe también se entregan en PDF: `documentacion_proyecto.pdf`. Se regenera con `python scripts/generar_pdf.py` (usa `reportlab`; las fuentes DejaVu de `matplotlib` si están disponibles). El PDF se construye directamente desde `README.md` e `informe.md`, así que nunca queda desincronizado de la documentación fuente.

Repositorio remoto: <https://github.com/Anrogu/KuberBlackJack.git>.

## Arquitectura

```text
                         PRUEBAS / EXPERIMENTOS
                    ┌──────────────────────────────┐
                    │  k6 (10 VUs, POST /partidas) │
                    └───────────────┬──────────────┘
                                    │ HTTP
                                    v
                    ┌──────────────────────────────┐
                    │ Service procesador :8080      │
                    │ (NodePort 30080 + port-forward│
                    │  a 127.0.0.1:8080)            │
                    └───────────────┬──────────────┘
                                    │ selector app=procesador
                                    v
                    ┌──────────────────────────────┐
                    │ Deployment procesador        │
                    │ 1..N réplicas, HILOS=16      │
                    │ /salud, /partidas,            │
                    │ /estadisticas                │
                    └───────────────┬──────────────┘
                                    │ JDBC (DB_URL/DB_USER/DB_PASS)
                                    v
                    ┌──────────────────────────────┐
                    │ PostgreSQL 16 + PVC 1Gi      │
                    │ schema.sql + 3 vistas        │
                    │ de verificación de integridad│
                    └──────────────────────────────┘

        FLUJO OPCIONAL (modo demostrativo, no usado por k6)

        ┌──────────────────┐   TCP :5000   ┌──────────────────┐
        │ docker/jugadores │ ────────────> │ docker/crupier   │
        │ hilos jugador    │ <──────────── │ baraja + crupier │
        └────────┬─────────┘               └──────────────────┘
                 │ JDBC
                 v
        PostgreSQL (mismo esquema)
```

El servidor TCP del crupier atiende **una conexión por partida** y no forma parte del camino de las pruebas E1–E5; estas se hacen directamente contra la API HTTP.

## Requisitos

Instalados y accesibles desde la raíz del proyecto:

- Docker (con Docker Engine en funcionamiento). **Único requisito obligatorio de `demo.sh`.**
- Minikube, `kubectl` y k6: `demo.sh` los descarga automáticamente en `~/.local/bin` si faltan. Para el flujo manual deben estar instalados.
- Python 3.11 o superior (opcional para `demo.sh`; necesario para los experimentos).
- Git.
- Recursos recomendados: **4 CPU y 8 GB de RAM** para Minikube. `demo.sh` detecta los recursos del equipo y ajusta Minikube automáticamente.
- En Windows: **WSL2** habilitado (backend recomendado para Docker Desktop y Minikube). Ejecuta `demo.sh` dentro de WSL.

Java 17 no hace falta en el host si todo se compila dentro de las imágenes Docker; sí es necesario si se quiere ejecutar la demo de `src/` fuera de contenedores.

## Demo rápida (Linux, macOS o WSL)

`demo.sh` automatiza todo el recorrido: descarga `minikube`, `kubectl` y `k6` si faltan, arranca Minikube con los recursos del equipo, construye y carga la imagen, despliega, prueba la API, simula la caída de un pod y ejecuta una carga corta con k6.

```bash
./demo.sh --check   # solo valida y prepara las herramientas
./demo.sh           # demo completa (~2-3 minutos)
```

Solo necesita Docker en ejecución. Variables opcionales:

```bash
BIN_DIR=~/.local/bin ./demo.sh      # dónde guardar las herramientas descargadas
MINIKUBE_CPUS=3 MINIKUBE_MEMORY=6144 ./demo.sh
PORT=8080 ./demo.sh                 # fuerza el puerto local
./demo.sh --no-install              # no descargar nada
```

## Arranque desde cero

Todos los comandos se ejecutan desde la raíz del repositorio. En PowerShell, si `curl` está aliasado a `Invoke-WebRequest`, usa `curl.exe` en los ejemplos.

### 1. Construir las imágenes

```powershell
docker build -t blackjack-procesador:latest docker/procesador
```

Si vas a usar el flujo opcional jugadores/crupier:

```powershell
docker build -t blackjack-crupier:latest docker/crupier
docker build -t blackjack-jugadores:latest docker/jugadores
```

### 2. Iniciar Minikube y cargar la imagen

```powershell
minikube start --driver=docker
minikube image load blackjack-procesador:latest
```

`imagePullPolicy: Never` en `docker/k8s/app-deployment.yaml` indica que la imagen debe venir de `minikube image load`, no de un registro remoto.

### 3. Aplicar manifiestos

```powershell
kubectl apply -f docker/k8s/postgres-secret.yaml -f docker/k8s/postgres-pvc.yaml -f docker/k8s/postgres-schema-configmap.yaml -f docker/k8s/postgres-deployment.yaml -f docker/k8s/postgres-service.yaml -f docker/k8s/app-deployment.yaml -f docker/k8s/app-service.yaml
```

`postgres-schema-configmap.yaml` contiene el SQL de `docker/db/schema.sql` y se monta en `/docker-entrypoint-initdb.d`. El PVC es `ReadWriteOnce`, por eso PostgreSQL usa estrategia `Recreate` y una sola réplica. El script de inicialización solo se ejecuta la primera vez que el volumen está vacío: si cambias el SQL, elimina el PVC (`kubectl delete pvc postgres-pvc`, **borra los datos**) o aplica el cambio a mano con `kubectl exec`.

### 4. Esperar a los despliegues

```powershell
kubectl rollout status deployment/postgres --timeout=180s
kubectl rollout status deployment/procesador --timeout=180s
```

### 5. Exponer la API localmente

```powershell
kubectl port-forward svc/procesador 8080:8080
```

Deja esa terminal abierta mientras ejecutas las pruebas.

### 6. Comprobar el servicio

En otra terminal:

```powershell
curl http://127.0.0.1:8080/salud
```

Ejemplo de partida. La cabecera `X-Id-Solicitud` es un UUID: si se repite, la API responde `200` con `"duplicada":true` y no inserta otra fila.

```powershell
curl -X POST "http://127.0.0.1:8080/partidas?jugadores=3" -H "X-Id-Solicitud: 11111111-1111-4111-8111-111111111111"
```

También se acepta un cuerpo JSON con `{"jugadores": 3}`. Para ver el estado de integridad:

```powershell
curl http://127.0.0.1:8080/estadisticas
```

## Ejecución de experimentos

El orquestador `scripts/experimentos.py` está disponible en la entrega. Se ejecuta desde la raíz y usa el puerto en proxy local por defecto.

### Verificación y barrido completo

```powershell
python scripts/experimentos.py verificar
python scripts/experimentos.py all --repeticiones 5
```

La segunda orden ejecuta E1, E2, E3, E4 y E5 con cinco repeticiones y analiza los resultados al terminar.

### Escenarios individuales

```powershell
python scripts/experimentos.py E1 --repeticiones 5 --duracion 60s
python scripts/experimentos.py E2 --repeticiones 5 --duracion 60s
python scripts/experimentos.py E3 --repeticiones 5 --duracion 60s
python scripts/experimentos.py E4 --repeticiones 5 --duracion 60s
python scripts/experimentos.py E5 --repeticiones 5 --duracion 60s
```

Ejemplo de simulación sin ejecutar nada (útil para revisar comandos y rutas):

```powershell
python scripts/experimentos.py all --repeticiones 5 --dry-run
```

Otras opciones habituales:

```powershell
# Sin crear el port-forward: el servicio ya está accesible en otra URL
python scripts/experimentos.py E1 --sin-port-forward --url http://127.0.0.1:30080

# Guardar en otra carpeta y dejar el análisis para después
python scripts/experimentos.py E3 --repeticiones 5 --duracion 60s --resultados docker/resultados --no-analizar
```

Las opciones disponibles son `--repeticiones`, `--duracion`, `--url`, `--k6-cmd`, `--resultados`, `--sin-port-forward`, `--no-analizar`, `--dry-run` y `--solo`. Con `--solo` se repiten corridas concretas sin volver a ejecutar un escenario completo, por ejemplo:

```powershell
python scripts/experimentos.py E3 --repeticiones 5 --solo E3_vus100_rep5 --k6-cmd $k6
python scripts/experimentos.py E5 --repeticiones 5 --solo E5_rep3,E5_rep5 --k6-cmd $k6
```

### Herramientas sin instalador (Windows)

Si `minikube` y `k6` se descargaron como ejecutables portables, no hace falta instalarlos: basta con anteponer sus carpetas al `PATH` de la sesión y pasar la ruta de k6 con barras `/` (PowerShell elimina las `\` al construir la línea de comandos):

```powershell
$tools = 'C:/Users/<usuario>/AppData/Local/Temp/opencode/tools'
$env:Path = "$tools;$tools/k6/k6-v2.4.0-windows-amd64;$env:Path"
$k6 = "$tools/k6/k6-v2.4.0-windows-amd64/k6.exe"
python scripts/experimentos.py all --repeticiones 5 --k6-cmd $k6
```

Durante E4 y E5 el orquestador **reabre el `kubectl port-forward`** después de eliminar el pod o hacer `rollout restart`. Sin esto, el túnel local seguiría apuntando al pod eliminado y k6 mediría errores de conexión del cliente en vez del comportamiento del Service. Las sondas de `/salud` sí registran la caída real; esa es la señal usada para calcular la recuperación.

Además, un hilo vigilante comprueba TCP y el estado del proceso `kubectl` y reabre el túnel si muere. No usa `GET /salud` como disparador: bajo mucha carga esa sonda consulta PostgreSQL y puede tardar más de 1 s, lo que antes reiniciaba el túnel cada pocos segundos y llenaba k6 de errores artificiales. El `livenessProbe` tiene `timeoutSeconds: 5` y `failureThreshold: 6` para que una consulta lenta no mate al pod durante una corrida de 60 s; `readinessProbe` sigue siendo estricto.

### k6 dentro de Docker

Si k6 no está instalado en el host, se puede indicar un prefijo de ejecución. El orquestador añade los parámetros concretos de cada escenario:

```powershell
$dir = (Get-Location).Path.Replace('\','/')
python scripts/experimentos.py E1 --repeticiones 5 --duracion 60s `
  --k6-cmd "docker run --rm -i -v `"$dir`":/work -w /work grafana/k6"
```

En WSL/bash, el equivalente es:

```bash
python scripts/experimentos.py E1 --repeticiones 5 --duracion 60s \
  --k6-cmd "docker run --rm -i -v \"$PWD\":/work -w /work grafana/k6"
```

### Análisis

```powershell
python docker/analisis/analizar.py docker/resultados
```

El analizador lee los `--summary-export` en JSON y genera/actualiza:

- `resumen_corridas.csv`: una fila por repetición.
- `resumen_escenarios.csv`: promedio y desviación por escenario, con la columna `mejora_pct`.
- `resumen_recursos.csv`, `resumen_recuperacion.csv` y `resumen_integridad.csv` cuando existen los CSV de E4/E5 y de muestreo de recursos.
- `graficas/rendimiento.png`, `graficas/latencia.png`, `graficas/errores.png`, `graficas/cpu_memoria.png`, `graficas/recuperacion.png` e `graficas/integridad.png` si `matplotlib` está instalado (`pip install -r requirements.txt`).

Cuando una corrida tiene errores (E4), el analizador recalcula mediana, p95 y máximo usando solo las filas del CSV con `status >= 200`. Los intentos fallidos por `connection refused` tienen duración casi cero y, si se incluyen, hunden la latencia reportada durante la ventana del fallo inyectado. La tasa de errores sigue siendo la original de k6.

Si se quiere ejecutar k6 directamente sin el orquestador (con el `port-forward` ya activo):

```powershell
k6 run -e URL=http://127.0.0.1:8080 -e VUS=10 -e DURACION=60s `
  --summary-trend-stats="avg,min,med,p(95),max" `
  --summary-export=docker/resultados/E1_rep1.json `
  --out csv=docker/resultados/E1_rep1.csv docker/k6/prueba.js
```

### Archivos que genera cada escenario

Cada repetición produce dos archivos originales en `docker/resultados/`: `csv` de k6 y `json` de `--summary-export`. El analizador consume los JSON; los CSV son la traza original.

| Escenario | Convención de archivos por repetición | Estado real en `docker/resultados/` |
| --- | --- | --- |
| E1, línea base, 1 réplica | `E1_rep<N>.csv`, `E1_rep<N>.json` | Disponibles: `E1_rep1` a `E1_rep5` |
| E2, 1, 2 y 3 réplicas | `E2_1r_rep<N>.*`, `E2_2r_rep<N>.*`, `E2_3r_rep<N>.*` | Disponibles: 15 corridas |
| E3, concurrencia creciente | `E3_vus<N>_rep<N>.*` (por ejemplo, `E3_vus25_rep1.json`) | Disponibles: 20 corridas (10/25/50/100 VUs) |
| E4, eliminación de pod | `E4_rep<N>.*`, `sondas_E4_rep<N>.csv`, `recuperacion_E4_rep<N>.csv` | Disponibles: 5 corridas |
| E5, persistencia y reinicio | `E5_rep<N>.*`, `persistencia_E5_rep<N>.csv` | Disponibles: 5 corridas, todas `OK` |

Además se generan los agregados `resumen_corridas.csv`, `resumen_escenarios.csv`, `resumen_recursos.csv`, `resumen_recuperacion.csv`, `resumen_integridad.csv` y las gráficas. Las corridas originales anteriores a la tanda final se conservan localmente en `originales_E1/`, `anomalias_originales/` y `anomalias_rerun2/`. Los dos últimos directorios no se versionan en GitHub porque algunos CSV de respaldo superan el límite de 100 MB; el repositorio incluye únicamente la versión final de cada corrida.

**No se inventan datos.** Todas las cifras del informe y del PDF proceden de los 100 archivos originales generados por k6 y de los CSV de sondas/recursos/persistencia. Los agregados son derivados y se regeneran con el analizador.

## Resultados finales (5 repeticiones por configuración)

Fuente: `docker/resultados/resumen_escenarios.csv`, `resumen_recuperacion.csv` y `resumen_integridad.csv`. El detalle y el análisis están en `informe.md` y en `documentacion_proyecto.pdf`.

| Escenario | req/s prom ± desv | Mediana prom ± desv | p95 prom ± desv | Errores % | Mejora % |
| --- | --- | --- | --- | --- | --- |
| E1 | 33,26 ± 5,48 | 276,85 ± 47,62 ms | 499,16 ± 72,96 ms | 0,0 | — |
| E2, 1 réplica | 30,06 ± 14,70 | 316,46 ± 162,27 ms | 1637,28 ± 2577,13 ms | 0,0 | −9,63 |
| E2, 2 réplicas | 31,08 ± 9,40 | 300,65 ± 94,37 ms | 562,37 ± 191,51 ms | 0,0 | −6,55 |
| E2, 3 réplicas | 23,82 ± 8,05 | 347,93 ± 101,44 ms | 875,45 ± 394,37 ms | 0,0 | −28,39 |
| E3, 10 VUs | 33,15 ± 6,87 | 293,28 ± 62,05 ms | 440,72 ± 114,23 ms | 0,0 | — |
| E3, 25 VUs | 30,36 ± 2,65 | 763,10 ± 73,00 ms | 1111,41 ± 125,39 ms | 0,0 | — |
| E3, 50 VUs | 32,62 ± 2,20 | 1377,16 ± 107,62 ms | 1768,07 ± 200,49 ms | 0,0 | — |
| E3, 100 VUs | 30,32 ± 3,14 | 2978,03 ± 249,90 ms | 3869,13 ± 669,82 ms | 0,0 | — |
| E4, eliminación de pod | 106,24 ± 122,66 | 285,42 ± 40,52 ms | 507,83 ± 130,85 ms | 52,18 | — |
| E5, persistencia | 34,09 ± 5,21 | 263,61 ± 40,94 ms | 411,25 ± 45,19 ms | 0,0 | — |

- E4: recuperación promedio **7,817 s** (máximo 22,169 s), interrupción promedio 1,808 s. El req/s elevado se debe a los reintentos fallidos durante la ventana del pod eliminado; la latencia de la tabla usa solo respuestas correctas.
- E5: **5 corridas `OK`**, 0 `REVISAR`; 0 partidas perdidas, 0 duplicadas y 0 violaciones de integridad.
- CPU/memoria promedio por escenario y gráficas: `resumen_recursos.csv` y `graficas/*.png`.

## Troubleshooting breve

### `metrics-server` y CPU/memoria

Prometheus es opcional y **no está desplegado**. Para ver CPU/memoria de los pods:

```powershell
minikube addons enable metrics-server
kubectl top pod
kubectl top node
```

Si `kubectl top` responde que la API de métricas no está disponible, habilita el addon y espera unos segundos.

### Imagen no encontrada

Si un pod queda en `ErrImagePull` o `ImagePullBackOff`, recuerda que el manifiesto usa `imagePullPolicy: Never`. Reconstruye y carga la imagen en Minikube:

```powershell
docker build -t blackjack-procesador:latest docker/procesador
minikube image load blackjack-procesador:latest
kubectl rollout restart deployment/procesador
```

### Límites de CPU

`app-deployment.yaml` pide `100m` y limita a `500m` de CPU por contenedor. Bajo mucha concurrencia puede haber estrangulamiento (`throttling`); compara `kubectl top pod` con la latencia p95 antes de atribuir una subida de latencia al código.

### `/estadisticas` lento con la base grande

`GET /estadisticas` cuenta tres vistas de integridad. Con más de 100 000 partidas, la consulta completa tardaba unos 4,9 s y podía agotar el timeout de las consultas previas/posteriores de E5. Se añadió el índice compuesto `idx_carta_partida_nombre (partida_id, nombre)`, se cambió `COUNT(j.id)` por `COUNT(j.partida_id)` en `v_violacion_jugadores` para permitir un *index-only scan* y se elevó el timeout del orquestador a 10 s. Para una base ya creada, aplica una sola vez:

```powershell
Get-Content docker/db/migrar_indices.sql | kubectl exec -i deploy/postgres -- env PGPASSWORD=blackjack psql -U blackjack -d blackjack
```

En clústeres nuevos, los cambios ya están en `docker/db/schema.sql` y en `docker/k8s/postgres-schema-configmap.yaml`.

### Umbrales de k6

En `--summary-export`, un valor como:

```json
"thresholds": { "rate<0.01": false, "p(95)<1000": false }
```

significa que los umbrales **NO se superaron**, es decir, **sí pasaron**. `true` indicaría que el umbral se incumplió. Los umbrales definidos en `docker/k6/prueba.js` son `http_req_failed < 1 %` y `p(95) < 1000 ms`.

Cuando se supera un umbral, k6 termina con **código de salida 99**. El orquestador lo acepta como resultado válido (los JSON/CSV ya están escritos) y lo distingue de un fallo real de ejecución. En E3 con muchas cargas concurrentes es esperable que el p95 supere 1000 ms: eso es precisamente lo que se quiere medir, no un error del script.

### `curl` en PowerShell

Si `curl -X POST ...` muestra un error de parámetros, el comando está siendo aliasado. Usa `curl.exe -X POST ...`.

## Estructura de directorios

```text
.
├── README.md                       este manual
├── informe.md                      informe académico
├── documentacion_proyecto.pdf      manual + informe en PDF (generado)
├── requirements.txt                matplotlib y reportlab (opcionales)
├── analizar.py                     atajo que delega en docker/analisis/analizar.py
├── scripts/experimentos.py         orquestador de E1..E5 (verificar, all, --dry-run)
├── scripts/generar_pdf.py          genera documentacion_proyecto.pdf desde los .md
├── analisis/                        salida de la demo de jugadores
├── src/                             demo local Java con hilos y Semáforo
├── bin/                            clases compiladas de la demo local (ignoradas por Git)
└── docker/
    ├── procesador/                  API HTTP Java 17 + Dockerfile
    ├── crupier/                     servidor TCP de baraja + Dockerfile
    ├── jugadores/                   cliente interactivo + Dockerfile
    ├── db/schema.sql                tablas, CHECKs, índices y 3 vistas de integridad
    ├── db/migrar_indices.sql        migración para una base ya creada
    ├── k8s/                         Secret, PVC, ConfigMap del SQL, Deployments y Services (manifiestos canónicos)
    ├── k6/prueba.js                 carga k6: POST /partidas con UUID y verificación de integridad
    ├── analisis/analizar.py         resúmenes, gráficas y métricas ampliadas
    ├── resultados/                  50 corridas originales, respaldos, resúmenes y gráficas
    └── docker-compose.yml           entorno local alternativo
```

Los dos manifiestos `postgres-*.yaml` dentro de `docker/procesador/` son copias antiguas: **aplica siempre los de `docker/k8s/`**.

## Notas de reproducibilidad

- Las barajas usan `java.util.Random` / `Math.random()` **sin semilla fija**. Las cartas y los resultados de cada partida variarán entre ejecuciones; eso es esperado y no invalida las métricas agregadas.
- La tanda final tiene 50 corridas de 60 s: E1, E2 (1/2/3 réplicas), E3 (10/25/50/100 VUs), E4 y E5, cinco repeticiones cada una contra el servicio en Minikube vía `port-forward`.
- Las corridas anómalas recuperadas se repitieron con `--solo` y sus versiones anteriores se conservan solo en local, en `anomalias_originales/` y `anomalias_rerun2/` (excluidas de Git por tamaño).
- Si la base ya existía, aplica `docker/db/migrar_indices.sql` antes de repetir E5; sin el índice compuesto, `/estadisticas` puede superar el timeout con más de 100 000 partidas.
- Los archivos `resumen_corridas.csv`, `resumen_escenarios.csv` y `graficas/*.png` son derivados. Conserva siempre los CSV/JSON originales antes de volver a analizar.
- Registra la versión de k6, Java, Minikube y `kubectl` usada en cada tanda de experimentos.
- La mejora porcentual se calcula como `((Rn - R1) / R1) * 100`, donde `R1` es el promedio de req/s de E1 y `Rn` el de cada configuración E2.
