package Blackjack_Hilos_Semaforos;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

/**
 * Guarda partidas de Blackjack en PostgreSQL.
 * Configuración por variables de entorno (útil en Docker y Kubernetes):
 *   DB_URL  (default jdbc:postgresql://postgres:5432/blackjack)
 *   DB_USER (default blackjack)
 *   DB_PASS (default blackjack)
 */
public class RepositorioPartidas {

    public record ResultadoJugador(
            int numero,
            String estrategia,
            int puntos,
            List<String> cartas,
            boolean gana,
            boolean pierde,
            boolean empata,
            boolean blackjack) {
    }

    private final String url;
    private final String usuario;
    private final String clave;

    public RepositorioPartidas() {
        this.url = env("DB_URL", "jdbc:postgresql://postgres:5432/blackjack");
        this.usuario = env("DB_USER", "blackjack");
        this.clave = env("DB_PASS", "blackjack");
    }

    private static String env(String nombre, String defecto) {
        String valor = System.getenv(nombre);
        return (valor == null || valor.isBlank()) ? defecto : valor;
    }

    /** Abre una conexión; reintenta porque Postgres tarda en arrancar. */
    public Connection conectar() throws SQLException {
        SQLException ultimo = null;

        for (int intento = 1; intento <= 15; intento++) {
            try {
                return DriverManager.getConnection(url, usuario, clave);
            } catch (SQLException e) {
                ultimo = e;
                System.out.println("[BD] Esperando a PostgreSQL... intento " + intento);
                try {
                    Thread.sleep(1000);
                } catch (InterruptedException ie) {
                    Thread.currentThread().interrupt();
                    throw new SQLException("Interrumpido esperando la BD", ie);
                }
            }
        }
        throw ultimo;
    }

    /**
     * Guarda una partida completa en UNA transacción: o se guarda todo o nada.
     *
     * @return id de la partida, o Optional.empty() si esa solicitud ya estaba
     *         guardada (duplicado evitado por id_solicitud).
     */
    public Optional<Long> guardarPartida(
            UUID idSolicitud,
            String procesador,
            int puntosCrupier,
            List<String> cartasCrupier,
            List<ResultadoJugador> jugadores) throws SQLException {

        final String sqlPartida =
                "INSERT INTO partida (id_solicitud, num_jugadores, puntos_crupier, "
                + "cartas_crupier, procesador) VALUES (?, ?, ?, ?, ?) "
                + "ON CONFLICT (id_solicitud) DO NOTHING RETURNING id";

        final String sqlJugador =
                "INSERT INTO jugador_partida (partida_id, numero, estrategia, puntos, "
                + "cartas, gana, pierde, empata, blackjack) VALUES (?,?,?,?,?,?,?,?,?)";

        final String sqlCarta =
                "INSERT INTO carta_repartida (partida_id, propietario, orden, nombre) "
                + "VALUES (?,?,?,?)";

        try (Connection con = conectar()) {

            con.setAutoCommit(false);

            try {
                long partidaId;

                try (PreparedStatement ps = con.prepareStatement(sqlPartida)) {
                    ps.setObject(1, idSolicitud);
                    ps.setInt(2, jugadores.size());
                    ps.setInt(3, puntosCrupier);
                    ps.setString(4, String.join(" ", cartasCrupier));
                    ps.setString(5, procesador);

                    try (ResultSet rs = ps.executeQuery()) {
                        if (!rs.next()) {
                            // Ya existía: no se duplica
                            con.rollback();
                            return Optional.empty();
                        }
                        partidaId = rs.getLong(1);
                    }
                }

                try (PreparedStatement ps = con.prepareStatement(sqlJugador)) {
                    for (ResultadoJugador j : jugadores) {
                        ps.setLong(1, partidaId);
                        ps.setInt(2, j.numero());
                        ps.setString(3, j.estrategia());
                        ps.setInt(4, j.puntos());
                        ps.setString(5, String.join(" ", j.cartas()));
                        ps.setBoolean(6, j.gana());
                        ps.setBoolean(7, j.pierde());
                        ps.setBoolean(8, j.empata());
                        ps.setBoolean(9, j.blackjack());
                        ps.addBatch();
                    }
                    ps.executeBatch();
                }

                try (PreparedStatement ps = con.prepareStatement(sqlCarta)) {
                    agregarCartas(ps, partidaId, 0, cartasCrupier);
                    for (ResultadoJugador j : jugadores) {
                        agregarCartas(ps, partidaId, j.numero(), j.cartas());
                    }
                    ps.executeBatch();
                }

                con.commit();
                return Optional.of(partidaId);

            } catch (SQLException e) {
                con.rollback();
                throw e;
            }
        }
    }

    private static void agregarCartas(
            PreparedStatement ps, long partidaId, int propietario, List<String> cartas)
            throws SQLException {

        for (int orden = 0; orden < cartas.size(); orden++) {
            ps.setLong(1, partidaId);
            ps.setInt(2, propietario);
            ps.setInt(3, orden + 1);
            ps.setString(4, cartas.get(orden));
            ps.addBatch();
        }
    }

    /**
     * Comprobación rápida para la sonda /salud: sin reintentos largos, porque
     * Kubernetes necesita una respuesta en pocos segundos. Si la BD no responde,
     * el pod deja de estar Ready y no recibe tráfico (importante en E4).
     */
    public boolean saludOk() {
        try {
            DriverManager.setLoginTimeout(2);
            try (Connection con = DriverManager.getConnection(url, usuario, clave);
                 PreparedStatement ps = con.prepareStatement("SELECT 1")) {
                ps.setQueryTimeout(2);
                try (ResultSet rs = ps.executeQuery()) {
                    return rs.next() && rs.getInt(1) == 1;
                }
            }
        } catch (SQLException e) {
            return false;
        }
    }

    /** Total de partidas guardadas (para la prueba de persistencia E5). */
    public long contarPartidas() throws SQLException {
        try (Connection con = conectar();
             Statement st = con.createStatement();
             ResultSet rs = st.executeQuery("SELECT COUNT(*) FROM partida")) {
            rs.next();
            return rs.getLong(1);
        }
    }

    /** Número de violaciones de integridad detectadas (debe ser 0). */
    public long contarViolaciones() throws SQLException {
        String sql =
                "SELECT (SELECT COUNT(*) FROM v_violacion_cartas) "
                + "+ (SELECT COUNT(*) FROM v_violacion_jugadores) "
                + "+ (SELECT COUNT(*) FROM v_violacion_total_cartas)";

        try (Connection con = conectar();
             Statement st = con.createStatement();
             ResultSet rs = st.executeQuery(sql)) {
            rs.next();
            return rs.getLong(1);
        }
    }
}