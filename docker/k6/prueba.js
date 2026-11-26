// Prueba de carga para el procesador de Blackjack.
//
// Uso (ejemplo E1, línea base con 1 réplica):
//   k6 run -e URL=http://127.0.0.1:8080 -e VUS=10 -e DURACION=60s ^
//          -e ESCENARIO=E1 ^
//          --summary-trend-stats="avg,min,med,p(95),max" ^
//          --summary-export=resultados/E1_rep1.json ^
//          --out csv=resultados/E1_rep1.csv k6/prueba.js
//
// Lo habitual es no ejecutar este archivo a mano, sino usar el orquestador:
//   python scripts/experimentos.py all --repeticiones 5
//
// Variables (-e NOMBRE=valor):
//   URL        dirección del servicio (default http://127.0.0.1:8080)
//   VUS        clientes simultáneos (default 10)
//   DURACION   duración de la prueba (default 30s)
//   JUGADORES  jugadores por partida, 1 a 6 (default 3)
//   PAUSA      segundos entre solicitudes de cada cliente (default 0)
//   ESCENARIO  etiqueta de la corrida (default E1)
//
// Nota: en --summary-export, un umbral con valor false significa que NO se
// superó, es decir, que la prueba SÍ pasó el criterio (semántica de k6).

import http from 'k6/http';
import { check, sleep } from 'k6';

const URL = __ENV.URL || 'http://127.0.0.1:8080';
const JUGADORES = __ENV.JUGADORES || '3';
const PAUSA = parseFloat(__ENV.PAUSA || '0');
const ESCENARIO = __ENV.ESCENARIO || 'E1';

export const options = {
  vus: parseInt(__ENV.VUS || '10'),
  duration: __ENV.DURACION || '30s',
  // Criterios de éxito de la prueba (se muestran en el resumen).
  thresholds: {
    http_req_failed: ['rate<0.01'],      // menos de 1 % de errores
    http_req_duration: ['p(95)<1000'],   // p95 menor a 1 s
  },
};

// UUID v4 sin librerías externas (cada solicitud lleva su propio id).
function uuid() {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function (c) {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

// Conteo inicial para comprobar integridad y persistencia al final.
export function setup() {
  const res = http.get(`${URL}/estadisticas`);
  if (res.status !== 200) {
    throw new Error(`No se pudo consultar /estadisticas: HTTP ${res.status}`);
  }
  return res.json();
}

export default function (datos) {
  const res = http.post(
    `${URL}/partidas?jugadores=${JUGADORES}`,
    null,
    {
      headers: { 'X-Id-Solicitud': uuid() },
      tags: { name: 'POST /partidas', escenario: ESCENARIO },
    }
  );

  check(res, {
    'estado 201': (r) => r.status === 201,
  });

  if (PAUSA > 0) {
    sleep(PAUSA);
  }
}

// La integridad se verifica después de toda la carga. El orquestador guarda
// además el conteo exacto en persistencia_E5_repN.csv.
export function teardown(antes) {
  const res = http.get(`${URL}/estadisticas`);
  if (res.status !== 200) {
    console.error(`No se pudo verificar integridad: HTTP ${res.status}`);
    return;
  }
  const despues = res.json();
  check(res, {
    'integridad 0 violaciones': () => despues.violacionesIntegridad === 0,
  });
  console.log(
    `[integridad] escenario=${ESCENARIO} partidas ${antes.partidas} -> `
    + `${despues.partidas}; violaciones=${despues.violacionesIntegridad}`
  );
}
