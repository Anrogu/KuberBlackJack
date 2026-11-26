# Informe de sistemas operativos: concurrencia, contenedores y pruebas de carga en Blackjack

## Objetivo general

Analizar el comportamiento de una aplicación distribuida de Blackjack implementada en Java 17, desplegada en Minikube y sometida a pruebas de carga con k6, para estudiar concurrencia, sincronización, persistencia, escalabilidad y recuperación ante fallos.

## Objetivos específicos

1. Comprender el uso de hilos y semáforos en la versión local de `src/` y su traslación a un servicio HTTP concurrente.
2. Desplegar la API `procesador` y PostgreSQL en Kubernetes mediante manifiestos reproducibles.
3. Validar la integridad de los datos mediante restricciones, unicidad de solicitudes y vistas SQL.
4. Ejecutar la línea base E1 y reportar req/s, mediana, p95 y tasa de errores con cinco repeticiones.
5. Ejecutar los escenarios E2–E5 (réplicas, concurrencia creciente, eliminación de pod y persistencia/reinicio) con cinco repeticiones y conservar los CSV/JSON originales.
6. Documentar decisiones de diseño, limitaciones y reproducibilidad para la defensa individual.

## Arquitectura y decisiones de diseño

El sistema se divide en:

- **Demo local (`src/`)**: consola interactiva con un hilo de inicialización, un hilo por jugador, un hilo de crupier y un `Semaphore(1)` en `Baraja` que serializa la extracción de cartas.
- **API HTTP (`docker/procesador/`)**: `com.sun.net.httpserver.HttpServer` con un pool fijo de 16 hilos (`HILOS=16`). Endpoints:
  - `GET /salud`: sondeo usado por `readinessProbe` y `livenessProbe`; comprueba también que PostgreSQL responde (`SELECT 1`) y devuelve `503` si la BD no está disponible.
  - `POST /partidas?jugadores=N`: simulación y guardado de una partida; admite `X-Id-Solicitud` con UUID. Devuelve `201` si inserta y `200` con `"duplicada":true` si el UUID ya existe.
  - `GET /estadisticas`: total de partidas y número de violaciones de integridad.
- **PostgreSQL 16**: almacenamiento persistente en un PVC de 1 Gi, con el esquema inicializado desde un ConfigMap montado en `/docker-entrypoint-initdb.d`.
- **Flujo opcional (`docker/crupier`, `docker/jugadores`)**: cliente interactivo que conecta por TCP al puerto 5000 y guarda sus partidas en la misma base. No participa en las pruebas de carga.

```text
k6 -> Service procesador (8080 / NodePort 30080) -> Deployment procesador (1..N pods) -> PostgreSQL (PVC)
jugadores -> crupier (TCP 5000) -> PostgreSQL   [flujo opcional]
```

### ¿Java + HttpServer en lugar de Python + FastAPI?

El PDF sugería Python + FastAPI. Se eligió **Java 17 + `HttpServer` del JDK** como decisión de diseño:

- El servidor HTTP forma parte del JDK, por lo que la imagen no necesita un framework web externo.
- La semántica REST es equivalente para este experimento: rutas, códigos de estado, JSON y cabeceras.
- Mantiene una sola tecnología con la demo concurrente original, facilitando comparar hilos, semáforos y ejecución concurrente de solicitudes.
- La dependencia externa se reduce al driver JDBC de PostgreSQL, descargado en el `Dockerfile`.

### Observabilidad

Prometheus es opcional en la consigna y **no se ha desplegado**. La CPU y memoria se miden con `kubectl top pod` cuando `metrics-server` está habilitado (`minikube addons enable metrics-server`). Los archivos `recursos_*_rep<N>.csv` contienen esas muestras cada 5 s.

## Modelo de datos e integridad

`docker/db/schema.sql` define tres tablas:

| Tabla | Contenido | Restricciones principales |
| --- | --- | --- |
| `partida` | Una fila por solicitud procesada | `id_solicitud UUID NOT NULL UNIQUE`, `num_jugadores BETWEEN 1 AND 6`, `puntos_crupier BETWEEN 0 AND 31`, `fecha TIMESTAMPTZ DEFAULT now()`, `procesador TEXT` |
| `jugador_partida` | Resultado por jugador | FK a `partida` con `ON DELETE CASCADE`, `numero BETWEEN 1 AND 6`, `puntos BETWEEN 0 AND 31`, `UNIQUE (partida_id, numero)` |
| `carta_repartida` | Una fila por carta repartida | FK a `partida`, `propietario BETWEEN 0 AND 6` (0 = crupier), `nombre` restringido a `2..10, J, Q, K, A`, `UNIQUE (partida_id, propietario, orden)` |

Restricciones de negocio adicionales:

- `CHECK ((gana::int + pierde::int + empata::int) = 1)`: exactamente un resultado por jugador.
- `CHECK (NOT blackjack OR gana)`: un blackjack siempre implica victoria.
- Índices por `partida_id` en las tablas hijas y el índice compuesto `idx_carta_partida_nombre (partida_id, nombre)` para acelerar las vistas de integridad.

Vistas de verificación; **cada una debe devolver cero filas**:

| Vista | Detecta |
| --- | --- |
| `v_violacion_cartas` | Más de cuatro cartas del mismo valor en una partida. |
| `v_violacion_jugadores` | Número de jugadores guardados distinto del declarado. |
| `v_violacion_total_cartas` | Más de 52 cartas repartidas en una partida. |

### Idempotencia

`RepositorioPartidas.guardarPartida()` ejecuta una única transacción:

```sql
INSERT INTO partida (id_solicitud, ...)
VALUES (?, ...)
ON CONFLICT (id_solicitud) DO NOTHING RETURNING id
```

Si el UUID ya existe, se hace `rollback` y la API responde `200` con `"duplicada":true`; si es nuevo, se insertan la partida, sus jugadores y sus cartas, y se hace `commit`. Ante cualquier `SQLException`, se hace `rollback`. Así, un reintento del cliente o un reinicio a mitad de operación no crea filas duplicadas. `GET /estadisticas` suma el contenido de las tres vistas para exponer `violacionesIntegridad`, que debe ser `0`.

Con más de 100 000 partidas, recorrer esas vistas sin el índice compuesto tardaba unos 4,9 s y provocaba timeouts en las consultas previas/posteriores de E5. Se aplicó `docker/db/migrar_indices.sql` a la base existente y se incorporaron los cambios a `schema.sql` y al ConfigMap para despliegues nuevos. El orquestador además usa un timeout de 10 s para `/estadisticas`, porque esa comprobación es intencionalmente completa.

## Diseño experimental

| Escenario | Objetivo | Configuración | Duración | Carga | Métrica principal | Criterio de éxito |
| --- | --- | --- | --- | --- | --- | --- |
| E1 | Línea base de una réplica | `replicas=1`, `HILOS=16`, `port-forward` a `:8080` | 60 s × 5 repeticiones | 10 VUs, `jugadores=3`, UUID por solicitud | req/s, mediana, p95, errores | p95 < 1000 ms, errores < 1 %, integridad 0 |
| E2 | Escalado horizontal | 1, 2 y 3 réplicas del Deployment `procesador` | 60 s × 5 repeticiones por configuración | 10 VUs, misma carga que E1 | req/s y mejora porcentual; latencia y errores | Aumento de req/s sin empeorar p95 ni errores; integridad 0 |
| E3 | Concurrencia creciente | 1 réplica; 10, 25, 50 y 100 VUs | 60 s × 5 repeticiones por nivel | `VUS` creciente sobre `POST /partidas` | p95, req/s, errores y CPU/memoria | Identificar el punto de saturación; mantener p95 < 1000 ms y errores < 1 % mientras se sostenga |
| E4 | Eliminación de un pod | `kubectl delete pod` de `procesador` durante la carga | 60 s × 5 repeticiones | 10 VUs continuos | Tiempo hasta pod `Ready` y primera respuesta `201`; errores en la ventana | Recuperación del servicio, sin violaciones de integridad |
| E5 | Persistencia y reintento | `kubectl rollout restart deployment/procesador` tras la carga; conteo antes/después | 60 s × 5 repeticiones | Secuencia de `POST` y consulta de `/estadisticas` | Partidas antes/después, duplicadas, perdidas y violaciones | El conteo no disminuye; UUID repetido no inserta; vistas en 0 |

E1 sirve además como configuración de **1 réplica** dentro del análisis E2. La mejora se calcula respecto al promedio de E1.

## Definición de métricas y fórmula

| Métrica | Origen | Definición |
| --- | --- | --- |
| Req/s | k6 `http_reqs.rate` | Solicitudes completadas por segundo durante la prueba. |
| Mediana | k6 `http_req_duration.med` | Latencia de respuesta típica, en milisegundos. |
| p95 | k6 `http_req_duration.p(95)` | Latencia por debajo de la cual cae el 95 % de las respuestas. |
| Errores | k6 `http_req_failed.value` | Porcentaje de solicitudes fallidas. El `check "estado 201"` es complementario. |
| CPU / memoria | `kubectl top pod` | Consumo en mCPU y MiB; requiere `metrics-server`. |
| Tiempo de recuperación | sondas `GET /salud` en E4 | Intervalo entre el `kubectl delete pod` y la primera respuesta `200` de `/salud`; también se registra la interrupción acumulada. |
| Integridad | `GET /estadisticas` y vistas SQL | Suma de filas anómalas; debe ser `0`. |

Fórmula de mejora implementada en `docker/analisis/analizar.py`:

```text
Mejora (%) = ((Rn - R1) / R1) * 100
```

donde `R1` es el promedio de req/s de E1 y `Rn` el promedio de req/s de la configuración `E2_<n>r`. Solo se aplica a escenarios E2. Una mejora positiva **no implica** mejor experiencia de usuario si aumentan la latencia o los errores.

En E4, los intentos fallidos por `connection refused` entran en `http_req_duration` con duración casi cero. Para que la latencia represente al servicio y no a la ventana de fallo, el analizador recalcula mediana/p95/max usando solo filas del CSV con `status >= 200` cuando la tasa de errores es mayor que cero. La tasa de errores reportada es la original de k6.

## Resultados reales de E1

Fuente: `docker/resultados/resumen_corridas.csv` y `docker/resultados/resumen_escenarios.csv`. Condiciones: 10 VUs, 60 s, 5 repeticiones, 1 réplica, tres jugadores por partida. Estas son las corridas E1 de la tanda final; las corridas originales anteriores se conservan en `docker/resultados/originales_E1/`.

| Repetición | Solicitudes | req/s | Mediana (ms) | p95 (ms) | Media (ms) | Máximo (ms) | Errores |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1660 | 27,20 | 327,66 | 575,14 | 362,23 | 1886,94 | 0,0 % |
| 2 | 1834 | 30,28 | 299,41 | 545,74 | 327,92 | 2100,82 | 0,0 % |
| 3 | 1925 | 31,86 | 298,74 | 495,60 | 311,96 | 1217,43 | 0,0 % |
| 4 | 2162 | 35,45 | 251,15 | 495,55 | 277,74 | 902,96 | 0,0 % |
| 5 | 2518 | 41,50 | 207,28 | 383,74 | 238,64 | 1239,27 | 0,0 % |

Resumen de las cinco corridas:

| Métrica | Media ± desviación entre repeticiones |
| --- | --- |
| req/s | 33,26 ± 5,48 |
| Mediana | 276,85 ± 47,62 ms |
| p95 | 499,16 ± 72,96 ms |
| Media del valor máximo por repetición | 1469,49 ms |
| Errores | 0,0 % |
| CPU / memoria | 233,48 mCPU / 78,65 MiB (promedio) |

### Análisis de E1

- El rendimiento medio es 33,26 req/s con una desviación relativa del 16,5 %; las repeticiones 4 y 5 son más rápidas que las dos primeras, probablemente por calentamiento de JVM y menor contenido en la base al inicio de la tanda.
- La mediana baja de 327,66 ms a 207,28 ms entre la primera y la última repetición; el p95 se mantiene por debajo de 600 ms en todas.
- El p95 promedio (499,16 ms) cumple el umbral de 1000 ms; la tasa de errores es 0,0 % en las cinco repeticiones.
- En `--summary-export`, `"p(95)<1000": false` y `"rate<0.01": false` significan que **los umbrales no se superaron**, es decir, **sí se cumplieron**. Un `true` sería la señal de incumplimiento. Cuando se supera un umbral, k6 termina con código 99; el orquestador lo acepta como dato válido porque los JSON/CSV ya están escritos.

## Resultados de E2–E5

Fuente: `docker/resultados/resumen_escenarios.csv`, `resumen_corridas.csv`, `resumen_recursos.csv`, `resumen_recuperacion.csv` y `resumen_integridad.csv`. Cada fila agrega cinco repeticiones de 60 s.

| Escenario | Reps | req/s prom ± desv | Mediana prom ± desv | p95 prom ± desv | Errores % | CPU prom / mem prom | Mejora % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| E1 | 5 | 33,26 ± 5,48 | 276,85 ± 47,62 ms | 499,16 ± 72,96 ms | 0,0 | 233 mCPU / 79 MiB | — |
| E2, 1 réplica | 5 | 30,06 ± 14,70 | 316,46 ± 162,27 ms | 1637,28 ± 2577,13 ms | 0,0 | 156 mCPU / 90 MiB | −9,63 |
| E2, 2 réplicas | 5 | 31,08 ± 9,40 | 300,65 ± 94,37 ms | 562,37 ± 191,51 ms | 0,0 | 143 mCPU / 82 MiB | −6,55 |
| E2, 3 réplicas | 5 | 23,82 ± 8,05 | 347,93 ± 101,44 ms | 875,45 ± 394,37 ms | 0,0 | 97 mCPU / 69 MiB | −28,39 |
| E3, 10 VUs | 5 | 33,15 ± 6,87 | 293,28 ± 62,05 ms | 440,72 ± 114,23 ms | 0,0 | 165 mCPU / 97 MiB | — |
| E3, 25 VUs | 5 | 30,36 ± 2,65 | 763,10 ± 73,00 ms | 1111,41 ± 125,39 ms | 0,0 | 169 mCPU / 97 MiB | — |
| E3, 50 VUs | 5 | 32,62 ± 2,20 | 1377,16 ± 107,62 ms | 1768,07 ± 200,49 ms | 0,0 | 174 mCPU / 97 MiB | — |
| E3, 100 VUs | 5 | 30,32 ± 3,14 | 2978,03 ± 249,90 ms | 3869,13 ± 669,82 ms | 0,0 | 151 mCPU / 96 MiB | — |
| E4, eliminación de pod | 5 | 106,24 ± 122,66 | 285,42 ± 40,52 ms | 507,83 ± 130,85 ms | 52,18 | 148 mCPU / 70 MiB | — |
| E5, persistencia | 5 | 34,09 ± 5,21 | 263,61 ± 40,94 ms | 411,25 ± 45,19 ms | 0,0 | 144 mCPU / 73 MiB | — |

Notas sobre la tabla:

- El req/s de E4 está inflado por los reintentos fallidos durante la ventana en la que el pod eliminado no atiende: k6 genera miles de intentos rechazados en pocos segundos. La mediana y el p95 de E4 corresponden solo a respuestas HTTP correctas, calculadas desde los CSV originales.
- E2 con 1 réplica tiene un p95 muy disperso porque la repetición 5 registró 6244,59 ms mientras la base ya superaba las 100 000 partidas. Por eso E2_1r no es comparable directamente con E1 ejecutado al inicio de la tanda, aunque ambas usen una réplica.
- Ninguna configuración superó el límite de 500 mCPU por contenedor; el consumo de memoria se mantuvo por debajo de 100 MiB.

### E2: escalabilidad horizontal

Añadir réplicas **no mejoró** el rendimiento medido: frente a 33,26 req/s de E1, las variantes con 1, 2 y 3 réplicas quedaron en 30,06, 31,08 y 23,82 req/s (mejoras de −9,63 %, −6,55 % y −28,39 %). La latencia tampoco mejora de forma consistente: la mediana pasa de 276,85 ms a 316,46, 300,65 y 347,93 ms. El cuello está en el recurso compartido —la única instancia de PostgreSQL en el mismo nodo y el PVC `ReadWriteOnce`— y en el límite de 500 mCPU por pod;Tres réplicas compiten por el mismo disco y CPU sin aumentar la tasa de inserción.

### E3: concurrencia creciente

La tasa de solicitudes se mantiene aproximadamente plana (entre 30,32 y 33,15 req/s) mientras la latencia crece de forma marcada: la mediana sube de 293,28 ms con 10 VUs a 763,10 ms con 25, 1377,16 ms con 50 y 2978,03 ms con 100. El p95 sigue la misma tendencia (440,72 → 1111,41 → 1768,07 → 3869,13 ms). El sistema **satura en latencia antes que en errores**: la tasa de errores es 0,0 % en los 20 archivos originales, pero el criterio `p(95) < 1000 ms` deja de cumplirse a partir de 25 VUs. Las repeticiones afectadas terminaron con código 99 de k6, que el orquestador registra como umbral superado, no como fallo de ejecución.

La corrida `E3_vus100_rep5` se repitió porque una versión inicial del vigilante de `port-forward` usaba `GET /salud` como sonda y reiniciaba el túnel cuando la sonda tardaba más de 1 s bajo carga; eso generaba errores artificiales de conexión. El vigilante actual comprueba TCP y el estado del proceso `kubectl`, por lo que la corrida final tiene 1750 solicitudes, 0,0 % de errores, mediana 3402,32 ms y p95 4851,28 ms. Las versiones afectadas se conservan solo en local, en `docker/resultados/anomalias_originales/` y `anomalias_rerun2/` (excluidas de Git por tamaño).

### E4: eliminación de un pod

Con 2 réplicas y 10 VUs, se eliminó uno de los pods a los 15 s de iniciada cada corrida. Las sondas de `/salud` registran:

| Métrica de recuperación | Valor |
| --- | --- |
| Tiempo de recuperación promedio | 7,817 s |
| Tiempo de recuperación máximo | 22,169 s |
| Interrupción promedio observada | 1,808 s |
| Errores HTTP promedio | 52,175 % |

La diferencia entre interrupción y tiempo de recuperación se explica porque otra réplica sigue atendiendo sondas durante parte del evento y porque `kubectl port-forward` debe reabrirse hacia un pod sustituido. El error HTTP promedio es alto porque, durante los segundos en que el túnel local no atiende, k6 genera muchos intentos fallidos que no representan una pérdida proporcional de tiempo de servicio. En la repetición 1, 92,96 % de las solicitudes fallaron en una ventana de aproximadamente 4 s; las repeticiones 2 a 5 quedaron entre 38,16 % y 44,65 %. La latencia de respuestas correctas se mantuvo en 285,42 ms de mediana y 507,83 ms de p95 promedio.

Durante E4 y E5 el orquestador cierra y reabre el `kubectl port-forward`. El `livenessProbe` se ajustó a `timeoutSeconds: 5` y `failureThreshold: 6` para que una consulta lenta de `/salud` con la base grande no mate al pod en medio de una corrida de 60 s; `readinessProbe` sigue siendo estricto.

### E5: persistencia y reinicio

Después de cada carga se ejecutó `kubectl rollout restart deployment/procesador` y se compararon los totales de `/estadisticas`:

| Métrica de integridad | Valor |
| --- | --- |
| Repeticiones | 5 |
| Partidas guardadas por repetición (promedio) | 2208,4 |
| Partidas perdidas | 0 |
| Partidas duplicadas | 0 |
| Violaciones de integridad máximas | 0 |
| Corridas `OK` | 5 |
| Corridas `REVISAR` | 0 |

Las cinco repeticiones conservan los CSV `persistencia_E5_rep<N>.csv`. Las repeticiones 3 y 5 se repitieron tras optimizar las vistas de integridad: antes del cambio, `/estadisticas` agotaba el timeout de 3 s con más de 100 000 partidas. Los datos anteriores quedan en las carpetas de anomalías; los archivos actuales son los usados en este informe. El conteo nunca disminuyó y el UUID único impidió duplicados, incluso con el reinicio del Deployment.

## Cumplimiento de la propuesta

| Requisito del PDF | Evidencia en el repositorio | Estado final |
| --- | --- | --- |
| E1 línea base (1 réplica, 10 VUs) | `E1_rep1..5.{csv,json}` y `resumen_corridas.csv` | Completado con 5 repeticiones reales |
| E2 escalabilidad (1, 2 y 3 réplicas) | `E2_1r/2r/3r_rep<N>.{csv,json}` | Completado con 15 corridas reales |
| E3 concurrencia 10/25/50/100 VUs | `E3_vus<N>_rep<N>.{csv,json}` | Completado con 20 corridas reales |
| E4 eliminación de pod y recuperación | `sondas_E4_rep<N>.csv`, `recuperacion_E4_rep<N>.csv` | Completado con 5 corridas reales |
| E5 persistencia y reinicio | `persistencia_E5_rep<N>.csv` | Completado con 5 corridas reales; 5 `OK` |
| Mediana, p95, req/s y errores | `docker/analisis/analizar.py`, `resumen_escenarios.csv` | Cifras reales de E1–E5 |
| CPU y memoria | `recursos_*_rep<N>.csv`, `resumen_recursos.csv` | 50 archivos muestreados con `metrics-server` |
| Tiempo de recuperación e integridad | `resumen_recuperacion.csv`, `resumen_integridad.csv` | Completos |
| 5 repeticiones y CSV originales | `docker/resultados/` (JSON de k6 y CSV de traza) | 50 repeticiones, 100 archivos originales |
| Gráficas | `graficas/*.png` | 6 gráficas generadas con `matplotlib` |
| Manual e informe | `README.md`, `informe.md`, `documentacion_proyecto.pdf` | PDF regenerado desde los `.md` |
| Repositorio Git | `https://github.com/Anrogu/KuberBlackJack.git` | Commit y push realizados |

## Conclusiones

1. La línea base cumple los umbrales: p95 promedio de 499,16 ms y 0,0 % de errores, con baja latencia típica.
2. El escalado horizontal no aumentó el rendimiento en este entorno de un solo nodo: las tres configuraciones E2 quedaron por debajo de E1 y empeoraron la latencia. La base compartida y el límite de CPU por pod explican el resultado mejor que el número de réplicas.
3. E3 muestra saturación por latencia: a 100 VUs la mediana es casi 3 s y el p95 supera 3,8 s, aunque no haya errores de conexión. El punto de ruptura del criterio de 1000 ms está entre 10 y 25 VUs.
4. Tras la eliminación de un pod, el servicio se recupera en 7,8 s promedio (máximo 22,2 s) gracias a la segunda réplica, el reenvío del Service y la reapertura del `port-forward`. Los errores de k6 durante la ventana de fallo no deben confundirse con el tiempo de interrupción medido por sondas.
5. La persistencia es correcta: 0 perdidas, 0 duplicadas y 0 violaciones en cinco repeticiones con reinicio del Deployment. La idempotencia por UUID y las restricciones SQL cumplen su función.
6. Cualquier incremento de req/s debe evaluarse junto con p95, errores, recuperación e integridad; la fórmula de mejora por sí sola es insuficiente.

## Limitaciones

- **Minikube ejecuta todo en el mismo equipo físico.** Eliminar un pod demuestra recuperación de una instancia de aplicación, **no tolerancia a la pérdida de un servidor físico**.
- **k6 mide desde el cliente.** La latencia incluye red, `port-forward` y el propio generador de carga; no es tiempo puro de ejecución dentro del servidor.
- **Sin Prometheus.** Solo se dispone de CPU/memoria puntual con `kubectl top` si `metrics-server` está activo; no hay históricos ni correlación temporal con picos de latencia.
- **El crupier es mono-cliente:** acepta y atiende una conexión por vez. No está en el camino de E1–E5, por lo que sus límites no explican los resultados de la API.
- **Umbrales de k6:** `false` en `thresholds` significa éxito (umbral no superado), no fracaso; el código 99 significa umbral superado.
- **Aleatoriedad no fijada:** las barajas usan semillas del sistema; las partidas difieren entre repeticiones. Se reportan agregados, no partidas idénticas.
- **Despliegue de un solo nodo:** el PVC es `ReadWriteOnce` y PostgreSQL tiene una réplica; no se evalúa failover de base de datos.
- **E4 mide una interrupción parcial:** otra réplica sigue respondiendo sondas; los errores de conexión del túnel local se separan del tiempo de recuperación observado.
- **`/estadisticas` es una comprobación completa:** con más de 100 000 partidas recorre las tres vistas y tarda varios segundos. Es deliberadamente lenta para no perder violaciones de integridad.

## Reproducibilidad

1. Seguir el arranque descrito en `README.md`: builds, `minikube start --driver=docker`, `minikube image load`, `kubectl apply`, `rollout status` y `port-forward`.
2. Si la base ya existía antes de este trabajo, aplicar `docker/db/migrar_indices.sql` una vez; en clústeres nuevos el índice y la vista optimizada vienen en `schema.sql` y en el ConfigMap.
3. Verificar entorno con `python scripts/experimentos.py verificar`.
4. Ejecutar cada escenario con `--repeticiones 5` y la misma `--duracion`, conservando `*_rep<N>.csv` y `*_rep<N>.json`. Para repetir solo una corrida anómala: `python scripts/experimentos.py E3 --repeticiones 5 --solo E3_vus100_rep5`.
5. Regenerar agregados con `python docker/analisis/analizar.py docker/resultados` y el PDF con `python scripts/generar_pdf.py`.
6. Versiones usadas en esta ejecución: k6 v2.4.0, Minikube v1.39.0 (driver Docker, 2 CPU y 3072 MiB), kubectl v1.36.1, Docker Engine v29.9.3, Python 3.11.9 y Java 17 en el contenedor (`eclipse-temurin:17-jdk`). El addon `metrics-server` está habilitado.
7. No fijar semillas aleatorias: la reproducibilidad se entiende a nivel de configuración y procedimiento, no de cartas concretas.
8. Toda cifra de este informe procede de los archivos generados en `docker/resultados/`; no se han estimado datos para escenarios no ejecutados.

## Contribución individual

Los cuatro integrantes revisaron el código del proyecto —API HTTP, repositorio JDBC, esquema SQL, manifiestos de Kubernetes, script de carga y analizador— y participaron en la preparación del entorno y en la ejecución y revisión de las pruebas. El texto siguiente es genérico y puede personalizarse con nombres y aportes concretos antes de la defensa.

| Integrante | Revisión de código | Participación en pruebas | Detalle a personalizar |
| --- | --- | --- | --- |
| Integrante 1 | Revisión general del código y del flujo de solicitudes | Preparación de Minikube y ejecución de E1 | Nombre y aporte concreto |
| Integrante 2 | Revisión general del código y de la persistencia | Ejecución de E1 y comprobación de `/estadisticas` | Nombre y aporte concreto |
| Integrante 3 | Revisión general de manifiestos y del esquema SQL | Verificación de integridad y lectura de resultados | Nombre y aporte concreto |
| Integrante 4 | Revisión general de k6 y del analizador | Revisión de CSV/JSON y preparación del informe | Nombre y aporte concreto |
