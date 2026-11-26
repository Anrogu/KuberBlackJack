package Blackjack_Hilos_Semaforos;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.sql.SQLException;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Procesador replicable de Blackjack con API HTTP.
 *
 *   GET  /salud                      -> sondeo de vida/disponibilidad
 *   POST /partidas?jugadores=N       -> juega y guarda una partida (N de 1 a 6)
 *        (o cuerpo JSON {"jugadores": N})
 *        Cabecera opcional X-Id-Solicitud: UUID para evitar duplicados al reintentar
 *   GET  /estadisticas               -> partidas guardadas y violaciones de integridad
 *
 * Variables de entorno: PUERTO (8080), HILOS (16), DB_URL, DB_USER, DB_PASS.
 */
public class ServidorHttp {

    private static final RepositorioPartidas REPOSITORIO =
            new RepositorioPartidas();

    private static final String PROCESADOR =
            System.getenv().getOrDefault("HOSTNAME", "local");

    private static final Pattern JUGADORES_JSON =
            Pattern.compile("\"jugadores\"\\s*:\\s*(\\d+)");

    private static final Pattern JUGADORES_QUERY =
            Pattern.compile("(?:^|&)jugadores=(\\d+)");

    public static void main(String[] args) throws IOException {

        int puerto = Integer.parseInt(
                System.getenv().getOrDefault("PUERTO", "8080"));

        int hilos = Integer.parseInt(
                System.getenv().getOrDefault("HILOS", "16"));

        HttpServer servidor =
                HttpServer.create(new InetSocketAddress(puerto), 0);

        servidor.createContext("/salud", ServidorHttp::salud);
        servidor.createContext("/partidas", ServidorHttp::partidas);
        servidor.createContext("/estadisticas", ServidorHttp::estadisticas);

        servidor.setExecutor(Executors.newFixedThreadPool(hilos));
        servidor.start();

        System.out.println("[HTTP] Procesador " + PROCESADOR
                + " escuchando en el puerto " + puerto
                + " con " + hilos + " hilos.");
    }

    // ---------------------------------------------------------------

    private static void salud(HttpExchange ex) throws IOException {
        // La sonda verifica también PostgreSQL: un pod Ready debe poder
        // atender POST /partidas, no solo responder que el proceso vive.
        boolean bd = REPOSITORIO.saludOk();
        responder(ex, bd ? 200 : 503,
                "{\"estado\":\"" + (bd ? "ok" : "degradado")
                + "\",\"baseDeDatos\":\"" + (bd ? "ok" : "no disponible")
                + "\",\"procesador\":\"" + PROCESADOR + "\"}");
    }

    private static void partidas(HttpExchange ex) throws IOException {

        try {
            if (!ex.getRequestMethod().equalsIgnoreCase("POST")) {
                responder(ex, 405, error("Usa POST /partidas?jugadores=N"));
                return;
            }

            String cuerpo = new String(
                    ex.getRequestBody().readAllBytes(),
                    StandardCharsets.UTF_8);

            String consulta = ex.getRequestURI().getRawQuery();

            Integer jugadores = extraer(JUGADORES_QUERY, consulta);
            if (jugadores == null) {
                jugadores = extraer(JUGADORES_JSON, cuerpo);
            }

            if (jugadores == null || jugadores < 1 || jugadores > 6) {
                responder(ex, 400,
                        error("jugadores debe ser un número entre 1 y 6"));
                return;
            }

            UUID idSolicitud;
            String cabecera = ex.getRequestHeaders().getFirst("X-Id-Solicitud");

            try {
                idSolicitud = (cabecera == null || cabecera.isBlank())
                        ? UUID.randomUUID()
                        : UUID.fromString(cabecera.trim());
            } catch (IllegalArgumentException e) {
                responder(ex, 400, error("X-Id-Solicitud no es un UUID válido"));
                return;
            }

            SimuladorPartida.ResultadoPartida r =
                    SimuladorPartida.jugar(jugadores);

            Optional<Long> id = REPOSITORIO.guardarPartida(
                    idSolicitud,
                    PROCESADOR,
                    r.puntosCrupier(),
                    r.cartasCrupier(),
                    r.jugadores());

            if (id.isEmpty()) {
                responder(ex, 200,
                        "{\"duplicada\":true,\"idSolicitud\":\""
                        + idSolicitud + "\",\"procesador\":\""
                        + PROCESADOR + "\"}");
                return;
            }

            responder(ex, 201, resultadoJson(id.get(), idSolicitud, r));

        } catch (SQLException e) {
            System.out.println("[HTTP] Error de base de datos: " + e.getMessage());
            responder(ex, 500, error("Error de base de datos"));

        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            responder(ex, 500, error("Solicitud interrumpida"));

        } catch (RuntimeException e) {
            System.out.println("[HTTP] Error inesperado: " + e);
            responder(ex, 500, error("Error interno"));
        }
    }

    private static void estadisticas(HttpExchange ex) throws IOException {

        try {
            long total = REPOSITORIO.contarPartidas();
            long violaciones = REPOSITORIO.contarViolaciones();

            responder(ex, 200,
                    "{\"partidas\":" + total
                    + ",\"violacionesIntegridad\":" + violaciones
                    + ",\"procesador\":\"" + PROCESADOR + "\"}");

        } catch (SQLException e) {
            System.out.println("[HTTP] Error de base de datos: " + e.getMessage());
            responder(ex, 500, error("Error de base de datos"));
        }
    }

    // ---------------------------------------------------------------

    private static Integer extraer(Pattern patron, String texto) {

        if (texto == null) {
            return null;
        }

        Matcher m = patron.matcher(texto);

        if (!m.find()) {
            return null;
        }

        try {
            return Integer.parseInt(m.group(1));
        } catch (NumberFormatException e) {
            return null;
        }
    }

    private static String resultadoJson(
            long id, UUID idSolicitud, SimuladorPartida.ResultadoPartida r) {

        StringBuilder sb = new StringBuilder();

        sb.append("{\"id\":").append(id)
          .append(",\"idSolicitud\":\"").append(idSolicitud).append("\"")
          .append(",\"procesador\":\"").append(PROCESADOR).append("\"")
          .append(",\"crupier\":{\"puntos\":").append(r.puntosCrupier())
          .append(",\"cartas\":").append(listaJson(r.cartasCrupier())).append("}")
          .append(",\"jugadores\":[");

        for (int i = 0; i < r.jugadores().size(); i++) {

            RepositorioPartidas.ResultadoJugador j = r.jugadores().get(i);

            if (i > 0) {
                sb.append(",");
            }

            sb.append("{\"numero\":").append(j.numero())
              .append(",\"estrategia\":\"").append(j.estrategia()).append("\"")
              .append(",\"puntos\":").append(j.puntos())
              .append(",\"cartas\":").append(listaJson(j.cartas()))
              .append(",\"gana\":").append(j.gana())
              .append(",\"pierde\":").append(j.pierde())
              .append(",\"empata\":").append(j.empata())
              .append(",\"blackjack\":").append(j.blackjack())
              .append("}");
        }

        return sb.append("]}").toString();
    }

    private static String listaJson(List<String> elementos) {

        StringBuilder sb = new StringBuilder("[");

        for (int i = 0; i < elementos.size(); i++) {
            if (i > 0) {
                sb.append(",");
            }
            sb.append("\"").append(elementos.get(i)).append("\"");
        }

        return sb.append("]").toString();
    }

    private static String error(String mensaje) {
        return "{\"error\":\"" + mensaje.replace("\"", "'") + "\"}";
    }

    private static void responder(HttpExchange ex, int codigo, String cuerpo)
            throws IOException {

        byte[] bytes = cuerpo.getBytes(StandardCharsets.UTF_8);

        ex.getResponseHeaders().set("Content-Type", "application/json");
        ex.sendResponseHeaders(codigo, bytes.length);

        try (OutputStream salida = ex.getResponseBody()) {
            salida.write(bytes);
        }
    }
}
