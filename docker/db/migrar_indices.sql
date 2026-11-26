-- Aplicar a una base ya creada (el PVC no vuelve a ejecutar schema.sql).
-- Uso:
--   kubectl exec -i deploy/postgres -- env PGPASSWORD=blackjack \
--     psql -U blackjack -d blackjack < docker/db/migrar_indices.sql

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_carta_partida_nombre
    ON carta_repartida (partida_id, nombre);

CREATE OR REPLACE VIEW v_violacion_jugadores AS
SELECT p.id AS partida_id, p.num_jugadores, COUNT(j.partida_id) AS guardados
FROM partida p
LEFT JOIN jugador_partida j ON j.partida_id = p.id
GROUP BY p.id, p.num_jugadores
HAVING COUNT(j.partida_id) <> p.num_jugadores;
