package Blackjack_Hilos_Semaforos;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileWriter;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.PrintWriter;
import java.net.Socket;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.Random;
import java.util.Scanner;
import java.util.UUID;

public class ClienteJugadores {

    private static final int PUERTO = 5000;
    private static final String HOST = "crupier";

    // ============================================
    // ESTADÍSTICAS GENERALES
    // ============================================

    private static int partidasJugadas = 0;
    private static int victoriasTotales = 0;
    private static int derrotasTotales = 0;
    private static int empatesTotales = 0;
    private static int blackjacksTotales = 0;
    private static int jugadoresTotales = 0;

    // ============================================
    // ARCHIVO DE ANÁLISIS
    // ============================================

    private static final String ARCHIVO_ANALISIS =
            "/app/analisis/analisis_blackjack.txt";

    // ============================================
    // BASE DE DATOS (POSTGRESQL)
    // ============================================

    private static final RepositorioPartidas repositorio =
            new RepositorioPartidas();

    public static void main(String[] args) {

        Scanner sc = new Scanner(System.in);

        boolean continuar = true;

        System.out.println("========================================");
        System.out.println("       BLACKJACK MULTIHILO");
        System.out.println("      HILOS + SEMÁFOROS + DOCKER");
        System.out.println("========================================");

        inicializarArchivo();

        while (continuar) {

            System.out.print("\n¿Cuántos jugadores participarán? (1-6): ");

            int cantidad;

            try {
                cantidad = Integer.parseInt(sc.nextLine());

                if (cantidad < 1 || cantidad > 6) {
                    System.out.println("Ingresa un número entre 1 y 6.");
                    continue;
                }

            } catch (NumberFormatException e) {
                System.out.println("Entrada inválida.");
                continue;
            }

            jugadoresTotales += cantidad;

            try (
                    Socket socket = conectar();

                    BufferedReader entrada = new BufferedReader(
                            new InputStreamReader(socket.getInputStream()));

                    PrintWriter salida = new PrintWriter(
                            socket.getOutputStream(), true)
            ) {

                // ============================================
                // INICIAR PARTIDA
                // ============================================

                salida.println("INICIAR|" + cantidad);

                String respuesta = entrada.readLine();

                if (respuesta == null || respuesta.startsWith("ERROR")) {
                    System.out.println(
                            "No se pudo iniciar la partida: " + respuesta);
                    continue;
                }

                if (!respuesta.startsWith("INICIO|")) {
                    System.out.println(
                            "Respuesta inesperada del servidor: " + respuesta);
                    continue;
                }

                partidasJugadas++;

                System.out.println("\n[MESA] Partida número " + partidasJugadas);
                System.out.println("[MESA] Jugadores: " + cantidad);
                System.out.println("[MESA] Repartiendo cartas...");

                BarajaRemota barajaRemota = new BarajaRemota(entrada, salida);

                List<Jugador> jugadores = new ArrayList<>();
                List<Thread> hilos = new ArrayList<>();
                List<String> estrategias = new ArrayList<>();

                Random random = new Random();

                // ============================================
                // RECIBIR MANOS INICIALES
                // ============================================

                for (int i = 1; i <= cantidad; i++) {

                    String linea = entrada.readLine();

                    if (linea == null) {
                        throw new IOException(
                                "Se perdió la conexión durante el reparto.");
                    }

                    String[] datos = linea.split("\\|");

                    if (datos.length != 6 || !datos[0].equals("MANO")) {
                        throw new IOException(
                                "Datos de reparto inválidos: " + linea);
                    }

                    int id = Integer.parseInt(datos[1]);

                    Carta carta1 = new Carta(datos[2], Integer.parseInt(datos[3]));
                    Carta carta2 = new Carta(datos[4], Integer.parseInt(datos[5]));

                    // 16, 17, 18 o 19
                    int limite = 16 + random.nextInt(4);

                    String nombreEstrategia = obtenerNombreEstrategia(limite);

                    EstrategiaPorUmbral estrategia =
                            new EstrategiaPorUmbral(limite);

                    Jugador jugador = new Jugador(
                            "Jugador " + id, barajaRemota, estrategia);

                    jugador.getMano().agregarCarta(carta1);
                    jugador.getMano().agregarCarta(carta2);

                    jugadores.add(jugador);
                    estrategias.add(nombreEstrategia);

                    Thread hilo = new Thread(jugador, "HILO-JUGADOR-" + id);
                    hilos.add(hilo);

                    System.out.println(
                            "[MESA] Jugador " + id
                            + " recibe " + jugador.getMano().mostrarCartas()
                            + " | Estrategia: " + nombreEstrategia);
                }

                // ============================================
                // INICIAR HILOS
                // ============================================

                System.out.println("\n========================================");
                System.out.println("          TURNOS DE JUGADORES");
                System.out.println("========================================");

                for (Thread hilo : hilos) {
                    hilo.start();
                }

                for (Thread hilo : hilos) {
                    hilo.join();
                }

                System.out.println("\n[MESA] Todos los jugadores terminaron.");

                // ============================================
                // FINALIZAR TURNO DE JUGADORES
                // ============================================

                salida.println("FIN");

                String resultadoFinal = entrada.readLine();

                if (resultadoFinal == null
                        || !resultadoFinal.startsWith("FINAL|")) {
                    throw new IOException(
                            "No se recibió el resultado del crupier.");
                }

                String[] datosFinales = resultadoFinal.split("\\|", 3);

                int puntosCrupier = Integer.parseInt(datosFinales[1]);

                String cartasCrupier =
                        datosFinales.length > 2 ? datosFinales[2] : "";

                // ============================================
                // RESULTADOS FINALES
                // ============================================

                System.out.println(
                        "\n======================================================================");
                System.out.println(
                        "                         RESULTADOS FINALES");
                System.out.println(
                        "======================================================================");

                System.out.println(
                        "CRUPIER: " + puntosCrupier + " | " + cartasCrupier);

                System.out.println();

                System.out.printf(
                        "%-10s %-18s %-7s %-8s %-8s %-10s%n",
                        "Jugador", "Estrategia", "Gana", "Pierde",
                        "Empata", "Blackjack");

                System.out.println(
                        "----------------------------------------------------------------------");

                // ============================================
                // CONSTRUIR ANÁLISIS DE LA PARTIDA
                // ============================================

                StringBuilder analisisPartida = new StringBuilder();

                analisisPartida.append(
                        "\n========================================\n");
                analisisPartida.append("PARTIDA " + partidasJugadas + "\n");
                analisisPartida.append(
                        "========================================\n");
                analisisPartida.append(
                        "Número de jugadores: " + cantidad + "\n");
                analisisPartida.append(
                        "Contenedor jugadores: blackjack-jugadores\n");
                analisisPartida.append(
                        "Contenedor crupier: blackjack-crupier\n");
                analisisPartida.append(
                        "Crupier: " + puntosCrupier + " | "
                        + cartasCrupier + "\n\n");

                analisisPartida.append(String.format(
                        "%-10s %-18s %-7s %-8s %-8s %-10s%n",
                        "Jugador", "Estrategia", "Gana", "Pierde",
                        "Empata", "Blackjack"));

                analisisPartida.append(
                        "----------------------------------------------------------------------\n");

                // ============================================
                // CALCULAR RESULTADOS (y preparar filas para la BD)
                // ============================================

                List<RepositorioPartidas.ResultadoJugador> filas =
                        new ArrayList<>();

                for (int i = 0; i < jugadores.size(); i++) {

                    Jugador jugador = jugadores.get(i);

                    int puntos = jugador.getPuntos();

                    boolean blackjack =
                            jugador.getMano().esBlackjack()
                            && puntosCrupier != 21;

                    boolean gana = false;
                    boolean pierde = false;
                    boolean empata = false;

                    if (puntos > 21) {
                        pierde = true;
                    } else if (blackjack) {
                        gana = true;
                    } else if (puntosCrupier > 21) {
                        gana = true;
                    } else if (puntos > puntosCrupier) {
                        gana = true;
                    } else if (puntos == puntosCrupier) {
                        empata = true;
                    } else {
                        pierde = true;
                    }

                    int ganaValor = gana ? 1 : 0;
                    int pierdeValor = pierde ? 1 : 0;
                    int empataValor = empata ? 1 : 0;
                    int blackjackValor = blackjack ? 1 : 0;

                    // Estadísticas generales

                    if (gana) {
                        victoriasTotales++;
                    }

                    if (pierde) {
                        derrotasTotales++;
                    }

                    if (empata) {
                        empatesTotales++;
                    }

                    if (blackjack) {
                        blackjacksTotales++;
                    }

                    // Fila para la base de datos

                    List<String> nombresCartas = new ArrayList<>();

                    for (Carta c : jugador.getMano().getCartas()) {
                        nombresCartas.add(c.getNombre());
                    }

                    filas.add(new RepositorioPartidas.ResultadoJugador(
                            i + 1,
                            estrategias.get(i),
                            puntos,
                            nombresCartas,
                            gana,
                            pierde,
                            empata,
                            blackjack));

                    // Mostrar tabla en pantalla

                    System.out.printf(
                            "%-10d %-18s %-7d %-8d %-8d %-10d%n",
                            i + 1, estrategias.get(i),
                            ganaValor, pierdeValor,
                            empataValor, blackjackValor);

                    // Guardar tabla en archivo

                    analisisPartida.append(String.format(
                            "%-10d %-18s %-7d %-8d %-8d %-10d%n",
                            i + 1, estrategias.get(i),
                            ganaValor, pierdeValor,
                            empataValor, blackjackValor));
                }

                System.out.println(
                        "======================================================================");

                analisisPartida.append(
                        "----------------------------------------------------------------------\n");

                analisisPartida.append(
                        "Fin de la partida " + partidasJugadas + "\n");

                guardarAnalisis(analisisPartida.toString());

                // ============================================
                // GUARDAR EN POSTGRESQL
                // ============================================

                guardarEnBaseDeDatos(puntosCrupier, cartasCrupier, filas);

                // IMPORTANTE:
                // SOLO SE ENVÍA FIN UNA VEZ.

            } catch (
                    IOException
                    | InterruptedException
                    | NumberFormatException e
            ) {

                System.out.println(
                        "[CLIENTE] Error en la partida: " + e.getMessage());

                if (e instanceof InterruptedException) {
                    Thread.currentThread().interrupt();
                    break;
                }
            }

            // ============================================
            // SIGUIENTE PARTIDA
            // ============================================

            System.out.print("\n¿Deseas simular otra partida? (s/n): ");

            continuar = sc.nextLine().trim().equalsIgnoreCase("s");
        }

        // ============================================
        // RESUMEN GENERAL
        // ============================================

        guardarResumenFinal();

        System.out.println("\nGracias por utilizar Blackjack.");
        System.out.println("[ANÁLISIS] Archivo generado en:");
        System.out.println(ARCHIVO_ANALISIS);

        sc.close();
    }

    // ============================================
    // GUARDAR PARTIDA EN POSTGRESQL
    // ============================================

    private static void guardarEnBaseDeDatos(
            int puntosCrupier,
            String cartasCrupier,
            List<RepositorioPartidas.ResultadoJugador> filas
    ) {

        List<String> cartasCrupierLista = new ArrayList<>();

        for (String s : cartasCrupier
                .replace("[", "")
                .replace("]", "")
                .split(" ")) {

            if (!s.isBlank()) {
                cartasCrupierLista.add(s);
            }
        }

        try {

            Optional<Long> idGuardado = repositorio.guardarPartida(
                    UUID.randomUUID(),
                    System.getenv().getOrDefault("HOSTNAME", "local"),
                    puntosCrupier,
                    cartasCrupierLista,
                    filas);

            System.out.println(
                    "[BD] Partida guardada con id: "
                    + idGuardado.map(String::valueOf).orElse("duplicada"));

        } catch (SQLException e) {

            System.out.println(
                    "[BD] Error al guardar: " + e.getMessage());
        }
    }

    // ============================================
    // NOMBRE DE LAS ESTRATEGIAS
    // ============================================

    private static String obtenerNombreEstrategia(int limite) {

        switch (limite) {

            case 16:
                return "AGRESIVO";

            case 17:
                return "COMO_CRUPIER";

            case 18:
                return "CONSERVADOR";

            case 19:
                return "BASICA";

            default:
                return "BASICA";
        }
    }

    // ============================================
    // CREAR ARCHIVO
    // ============================================

    private static void inicializarArchivo() {

        try {

            File carpeta = new File("/app/analisis");

            if (!carpeta.exists()) {
                carpeta.mkdirs();
            }

            File archivo = new File(ARCHIVO_ANALISIS);

            if (!archivo.exists()) {

                try (PrintWriter writer =
                             new PrintWriter(new FileWriter(archivo))) {

                    writer.println("========================================");
                    writer.println("       ANÁLISIS GENERAL DE BLACKJACK");
                    writer.println("========================================");
                    writer.println("Contenedores utilizados:");
                    writer.println("- blackjack-crupier");
                    writer.println("- blackjack-jugadores");
                    writer.println();
                }
            }

        } catch (IOException e) {

            System.out.println(
                    "[ANÁLISIS] No se pudo crear el archivo: "
                    + e.getMessage());
        }
    }

    // ============================================
    // GUARDAR CADA PARTIDA
    // ============================================

    private static void guardarAnalisis(String contenido) {

        try (
                FileWriter writer = new FileWriter(ARCHIVO_ANALISIS, true);
                PrintWriter salida = new PrintWriter(writer)
        ) {

            salida.println(contenido);

        } catch (IOException e) {

            System.out.println(
                    "[ANÁLISIS] Error guardando partida: " + e.getMessage());
        }
    }

    // ============================================
    // RESUMEN FINAL
    // ============================================

    private static void guardarResumenFinal() {

        try (
                FileWriter writer = new FileWriter(ARCHIVO_ANALISIS, true);
                PrintWriter salida = new PrintWriter(writer)
        ) {

            salida.println();
            salida.println("========================================");
            salida.println("          RESUMEN GENERAL");
            salida.println("========================================");
            salida.println("Partidas jugadas: " + partidasJugadas);
            salida.println("Total de jugadores participantes: "
                    + jugadoresTotales);
            salida.println("Victorias totales: " + victoriasTotales);
            salida.println("Derrotas totales: " + derrotasTotales);
            salida.println("Empates totales: " + empatesTotales);
            salida.println("Blackjacks totales: " + blackjacksTotales);
            salida.println();
            salida.println("Contenedores utilizados:");
            salida.println("- blackjack-crupier");
            salida.println("- blackjack-jugadores");
            salida.println("========================================");

        } catch (IOException e) {

            System.out.println(
                    "[ANÁLISIS] Error guardando resumen: " + e.getMessage());
        }
    }

    // ============================================
    // CONEXIÓN AL CRUPIER
    // ============================================

    private static Socket conectar()
            throws IOException, InterruptedException {

        IOException ultimoError = null;

        for (int intento = 1; intento <= 15; intento++) {

            try {

                return new Socket(HOST, PUERTO);

            } catch (IOException e) {

                ultimoError = e;

                System.out.println(
                        "[CLIENTE] Esperando al servidor... intento "
                        + intento);

                Thread.sleep(1000);
            }
        }

        throw new IOException(
                "No fue posible conectar con el crupier.", ultimoError);
    }
}
