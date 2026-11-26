# Estado de los experimentos

Generado: 2026-11-26T07:05:09.572+00:00.
Resultados: C:/Users/gelos/Downloads/Blackjack_Hilos_Semaforos/docker/resultados

Este archivo se reconstruyo a partir de los CSV/JSON presentes en el directorio de resultados. Enlista unicamente archivos que existen; no reproduce comandos historicos ni numeros calculados en otro momento.

Dataset final: **50 corridas reales** (5 repeticiones por cada una de las 15 configuraciones E1-E5), ejecutadas sin `--dry-run`. El log de la tanda principal se conservo fuera del repositorio en `C:/Users/gelos/AppData/Local/Temp/opencode/corrida_completa.txt`; las repeticiones recuperadas se relanzaron con `--solo` del orquestador.

| Escenario | Repeticiones | Rango de fechas (UTC) | CSV/JSON de k6 | Archivos auxiliares |
|---|---:|---|---|---|
| E1 | 5 | 2026-11-26T05:04:52+00:00 a 2026-11-26T05:08:56+00:00 | `E1_rep1.json`, `E1_rep1.csv`, `E1_rep2.json`, `E1_rep2.csv`, `E1_rep3.json`, `E1_rep3.csv`, `E1_rep4.json`, `E1_rep4.csv`, `E1_rep5.json`, `E1_rep5.csv` | `recursos_E1_rep1.csv`, `recursos_E1_rep2.csv`, `recursos_E1_rep3.csv`, `recursos_E1_rep4.csv`, `recursos_E1_rep5.csv` |
| E2_1r | 5 | 2026-11-26T05:09:57+00:00 a 2026-11-26T05:24:39+00:00 | `E2_1r_rep1.json`, `E2_1r_rep1.csv`, `E2_1r_rep2.json`, `E2_1r_rep2.csv`, `E2_1r_rep3.json`, `E2_1r_rep3.csv`, `E2_1r_rep4.json`, `E2_1r_rep4.csv`, `E2_1r_rep5.json`, `E2_1r_rep5.csv` | `recursos_E2_1r_rep1.csv`, `recursos_E2_1r_rep2.csv`, `recursos_E2_1r_rep3.csv`, `recursos_E2_1r_rep4.csv`, `recursos_E2_1r_rep5.csv` |
| E2_2r | 5 | 2026-11-26T05:11:09+00:00 a 2026-11-26T05:25:54+00:00 | `E2_2r_rep1.json`, `E2_2r_rep1.csv`, `E2_2r_rep2.json`, `E2_2r_rep2.csv`, `E2_2r_rep3.json`, `E2_2r_rep3.csv`, `E2_2r_rep4.json`, `E2_2r_rep4.csv`, `E2_2r_rep5.json`, `E2_2r_rep5.csv` | `recursos_E2_2r_rep1.csv`, `recursos_E2_2r_rep2.csv`, `recursos_E2_2r_rep3.csv`, `recursos_E2_2r_rep4.csv`, `recursos_E2_2r_rep5.csv` |
| E2_3r | 5 | 2026-11-26T05:12:20+00:00 a 2026-11-26T05:27:07+00:00 | `E2_3r_rep1.json`, `E2_3r_rep1.csv`, `E2_3r_rep2.json`, `E2_3r_rep2.csv`, `E2_3r_rep3.json`, `E2_3r_rep3.csv`, `E2_3r_rep4.json`, `E2_3r_rep4.csv`, `E2_3r_rep5.json`, `E2_3r_rep5.csv` | `recursos_E2_3r_rep1.csv`, `recursos_E2_3r_rep2.csv`, `recursos_E2_3r_rep3.csv`, `recursos_E2_3r_rep4.csv`, `recursos_E2_3r_rep5.csv` |
| E3_vus10 | 5 | 2026-11-26T05:28:14+00:00 a 2026-11-26T05:45:47+00:00 | `E3_vus10_rep1.json`, `E3_vus10_rep1.csv`, `E3_vus10_rep2.json`, `E3_vus10_rep2.csv`, `E3_vus10_rep3.json`, `E3_vus10_rep3.csv`, `E3_vus10_rep4.json`, `E3_vus10_rep4.csv`, `E3_vus10_rep5.json`, `E3_vus10_rep5.csv` | `recursos_E3_vus10_rep1.csv`, `recursos_E3_vus10_rep2.csv`, `recursos_E3_vus10_rep3.csv`, `recursos_E3_vus10_rep4.csv`, `recursos_E3_vus10_rep5.csv` |
| E3_vus25 | 5 | 2026-11-26T05:29:18+00:00 a 2026-11-26T05:46:53+00:00 | `E3_vus25_rep1.json`, `E3_vus25_rep1.csv`, `E3_vus25_rep2.json`, `E3_vus25_rep2.csv`, `E3_vus25_rep3.json`, `E3_vus25_rep3.csv`, `E3_vus25_rep4.json`, `E3_vus25_rep4.csv`, `E3_vus25_rep5.json`, `E3_vus25_rep5.csv` | `recursos_E3_vus25_rep1.csv`, `recursos_E3_vus25_rep2.csv`, `recursos_E3_vus25_rep3.csv`, `recursos_E3_vus25_rep4.csv`, `recursos_E3_vus25_rep5.csv` |
| E3_vus50 | 5 | 2026-11-26T05:30:23+00:00 a 2026-11-26T05:48:06+00:00 | `E3_vus50_rep1.json`, `E3_vus50_rep1.csv`, `E3_vus50_rep2.json`, `E3_vus50_rep2.csv`, `E3_vus50_rep3.json`, `E3_vus50_rep3.csv`, `E3_vus50_rep4.json`, `E3_vus50_rep4.csv`, `E3_vus50_rep5.json`, `E3_vus50_rep5.csv` | `recursos_E3_vus50_rep1.csv`, `recursos_E3_vus50_rep2.csv`, `recursos_E3_vus50_rep3.csv`, `recursos_E3_vus50_rep4.csv`, `recursos_E3_vus50_rep5.csv` |
| E3_vus100 | 5 | 2026-11-26T05:31:30+00:00 a 2026-11-26T06:20:21+00:00 | `E3_vus100_rep1.json`, `E3_vus100_rep1.csv`, `E3_vus100_rep2.json`, `E3_vus100_rep2.csv`, `E3_vus100_rep3.json`, `E3_vus100_rep3.csv`, `E3_vus100_rep4.json`, `E3_vus100_rep4.csv`, `E3_vus100_rep5.json`, `E3_vus100_rep5.csv` | `recursos_E3_vus100_rep1.csv`, `recursos_E3_vus100_rep2.csv`, `recursos_E3_vus100_rep3.csv`, `recursos_E3_vus100_rep4.csv`, `recursos_E3_vus100_rep5.csv` |
| E4 | 5 | 2026-11-26T05:51:09+00:00 a 2026-11-26T06:21:53+00:00 | `E4_rep1.json`, `E4_rep1.csv`, `E4_rep2.json`, `E4_rep2.csv`, `E4_rep3.json`, `E4_rep3.csv`, `E4_rep4.json`, `E4_rep4.csv`, `E4_rep5.json`, `E4_rep5.csv` | `recursos_E4_rep1.csv`, `recuperacion_E4_rep1.csv`, `sondas_E4_rep1.csv`, `recursos_E4_rep2.csv`, `recuperacion_E4_rep2.csv`, `sondas_E4_rep2.csv`, `recursos_E4_rep3.csv`, `recuperacion_E4_rep3.csv`, `sondas_E4_rep3.csv`, `recursos_E4_rep4.csv`, `recuperacion_E4_rep4.csv`, `sondas_E4_rep4.csv`, `recursos_E4_rep5.csv`, `recuperacion_E4_rep5.csv`, `sondas_E4_rep5.csv` |
| E5 | 5 | 2026-11-26T05:55:40+00:00 a 2026-11-26T06:54:14+00:00 | `E5_rep1.json`, `E5_rep1.csv`, `E5_rep2.json`, `E5_rep2.csv`, `E5_rep3.json`, `E5_rep3.csv`, `E5_rep4.json`, `E5_rep4.csv`, `E5_rep5.json`, `E5_rep5.csv` | `recursos_E5_rep1.csv`, `persistencia_E5_rep1.csv`, `recursos_E5_rep2.csv`, `persistencia_E5_rep2.csv`, `recursos_E5_rep3.csv`, `persistencia_E5_rep3.csv`, `recursos_E5_rep4.csv`, `persistencia_E5_rep4.csv`, `recursos_E5_rep5.csv`, `persistencia_E5_rep5.csv` |

**Total: 50 corridas.**

Los agregados `resumen_corridas.csv`, `resumen_escenarios.csv`, `resumen_recursos.csv`, `resumen_recuperacion.csv`, `resumen_integridad.csv` y las graficas de `graficas/` se regeneraron con `docker/analisis/analizar.py` desde los archivos originales listados arriba.

- Modo del dataset: **real**; los CSV/JSON enumerados existen y fueron generados por k6.
- `--no-analizar` solo omite el resumen automatico del orquestador; no afecta a los CSV/JSON originales.
- `NO_DISPONIBLE` en los CSV de recursos indica que `kubectl top` no respondio en esa muestra.
- Los respaldos de corridas anomalas (`anomalias_originales/` y `anomalias_rerun2/`) se conservan localmente, pero no se versionan por el tamano de algunos CSV; la tabla refiere siempre la version final de cada corrida.
