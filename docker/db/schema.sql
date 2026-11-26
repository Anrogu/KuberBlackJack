-- Esquema PostgreSQL para el proyecto Blackjack distribuido
-- Se ejecuta automáticamente si se monta en /docker-entrypoint-initdb.d/

CREATE TABLE IF NOT EXISTS partida (
    id              BIGSERIAL PRIMARY KEY,
    -- Identificador único por solicitud: evita duplicados si hay reintentos
    -- o si se reinicia un procesador a media operación (prueba E5).
    id_solicitud    UUID        NOT NULL UNIQUE,
    fecha           TIMESTAMPTZ NOT NULL DEFAULT now(),
    num_jugadores   SMALLINT    NOT NULL CHECK (num_jugadores BETWEEN 1 AND 6),
    puntos_crupier  SMALLINT    NOT NULL CHECK (puntos_crupier BETWEEN 0 AND 31),
    cartas_crupier  TEXT        NOT NULL,
    -- Nombre del pod/contenedor que procesó la partida (útil en E2 y E4)
    procesador      TEXT
);

CREATE TABLE IF NOT EXISTS jugador_partida (
    id          BIGSERIAL PRIMARY KEY,
    partida_id  BIGINT      NOT NULL REFERENCES partida(id) ON DELETE CASCADE,
    numero      SMALLINT    NOT NULL CHECK (numero BETWEEN 1 AND 6),
    estrategia  VARCHAR(20) NOT NULL,
    puntos      SMALLINT    NOT NULL CHECK (puntos BETWEEN 0 AND 31),
    cartas      TEXT        NOT NULL,
    gana        BOOLEAN     NOT NULL,
    pierde      BOOLEAN     NOT NULL,
    empata      BOOLEAN     NOT NULL,
    blackjack   BOOLEAN     NOT NULL,
    UNIQUE (partida_id, numero),
    -- Regla de integridad: exactamente un resultado por jugador
    CHECK ((gana::int + pierde::int + empata::int) = 1),
    -- Un blackjack siempre es victoria
    CHECK (NOT blackjack OR gana)
);

-- Una fila por carta repartida (propietario 0 = crupier, 1..6 = jugador)
CREATE TABLE IF NOT EXISTS carta_repartida (
    id           BIGSERIAL PRIMARY KEY,
    partida_id   BIGINT      NOT NULL REFERENCES partida(id) ON DELETE CASCADE,
    propietario  SMALLINT    NOT NULL CHECK (propietario BETWEEN 0 AND 6),
    orden        SMALLINT    NOT NULL,
    nombre       VARCHAR(2)  NOT NULL
                 CHECK (nombre IN ('2','3','4','5','6','7','8','9','10','J','Q','K','A')),
    UNIQUE (partida_id, propietario, orden)
);

CREATE INDEX IF NOT EXISTS idx_jugador_partida      ON jugador_partida(partida_id);
CREATE INDEX IF NOT EXISTS idx_carta_partida        ON carta_repartida(partida_id);
-- Índice compuesto para agrupar por (partida_id, nombre) sin ordenar toda la
-- tabla: /estadisticas cuenta estas vistas en cada repetición de E5.
CREATE INDEX IF NOT EXISTS idx_carta_partida_nombre ON carta_repartida(partida_id, nombre);

-- ============================================================
-- Vistas de verificación de integridad (cada una debe devolver 0 filas)
-- ============================================================

-- Más de 4 cartas del mismo valor en una partida = baraja inválida
CREATE OR REPLACE VIEW v_violacion_cartas AS
SELECT partida_id, nombre, COUNT(*) AS veces
FROM carta_repartida
GROUP BY partida_id, nombre
HAVING COUNT(*) > 4;

-- Partidas cuyo número de jugadores guardados no coincide con el declarado
CREATE OR REPLACE VIEW v_violacion_jugadores AS
-- COUNT(j.partida_id) permite un Index Only Scan (j.id no está en el índice).
SELECT p.id AS partida_id, p.num_jugadores, COUNT(j.partida_id) AS guardados
FROM partida p
LEFT JOIN jugador_partida j ON j.partida_id = p.id
GROUP BY p.id, p.num_jugadores
HAVING COUNT(j.partida_id) <> p.num_jugadores;

-- Partidas con más de 52 cartas repartidas
CREATE OR REPLACE VIEW v_violacion_total_cartas AS
SELECT partida_id, COUNT(*) AS total
FROM carta_repartida
GROUP BY partida_id
HAVING COUNT(*) > 52;
