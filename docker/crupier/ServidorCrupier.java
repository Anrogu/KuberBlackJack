package Blackjack_Hilos_Semaforos;

import java.io.*;
import java.net.*;
import java.util.*;

public class ServidorCrupier {

    private static final int PUERTO = 5000;

    public static void main(String[] args) {

        System.out.println("========================================");
        System.out.println("       SERVIDOR DEL CRUPIER");
        System.out.println("========================================");

        try (ServerSocket servidor = new ServerSocket(PUERTO)) {

            System.out.println("[SERVIDOR] Escuchando en el puerto " + PUERTO);

            while (true) {
                try {
                    Socket socket = servidor.accept();

                    System.out.println("[SERVIDOR] Cliente conectado.");

                    manejarPartida(socket);

                } catch (IOException | InterruptedException e) {
                    System.out.println("[SERVIDOR] Error: " + e.getMessage());
                }
            }

        } catch (IOException e) {
            System.err.println("[SERVIDOR] No se pudo iniciar: " + e.getMessage());
        }
    }

    private static void manejarPartida(Socket socket)
            throws IOException, InterruptedException {

        try (
            Socket conexion = socket;
            BufferedReader entrada = new BufferedReader(
                new InputStreamReader(conexion.getInputStream())
            );
            PrintWriter salida = new PrintWriter(
                conexion.getOutputStream(), true
            )
        ) {
            String solicitud = entrada.readLine();

            if (solicitud == null || !solicitud.startsWith("INICIAR|")) {
                salida.println("ERROR|Solicitud inválida");
                return;
            }

            int cantidad = Integer.parseInt(solicitud.split("\\|")[1]);

            if (cantidad < 1 || cantidad > 6) {
                salida.println("ERROR|Cantidad de jugadores inválida");
                return;
            }

            System.out.println("[MESA] Iniciando partida con " + cantidad + " jugador(es).");

            Baraja baraja = new Baraja();
            baraja.barajar();

            Crupier crupier = new Crupier(baraja);
            List<Mano> manos = new ArrayList<>();

            for (int i = 0; i < cantidad; i++) {
                manos.add(new Mano());
            }

            Thread.currentThread().setName("HILO-INICIALIZACION");

            for (int ronda = 1; ronda <= 2; ronda++) {
                System.out.println("[MESA] Ronda de reparto " + ronda);

                for (int i = 0; i < cantidad; i++) {
                    Carta carta = baraja.tomarCarta();
                    manos.get(i).agregarCarta(carta);
                    System.out.println("Jugador " + (i + 1) + " recibe [" + carta + "]");
                }

                Carta cartaCrupier = baraja.tomarCarta();
                crupier.getMano().agregarCarta(cartaCrupier);
                System.out.println("Crupier recibe una carta.");
            }

            salida.println("INICIO|" + cantidad);

            for (int i = 0; i < cantidad; i++) {
                Mano mano = manos.get(i);
                List<Carta> cartas = mano.getCartas();

                salida.println(
                    "MANO|" + (i + 1) + "|"
                    + cartas.get(0).getNombre() + "|"
                    + cartas.get(0).getValorBase() + "|"
                    + cartas.get(1).getNombre() + "|"
                    + cartas.get(1).getValorBase()
                );
            }

            System.out.println("[MESA] Reparto terminado. Esperando solicitudes de cartas.");

            String mensaje;

            while ((mensaje = entrada.readLine()) != null) {

                if (mensaje.equals("PEDIR_CARTA")) {
                    Carta carta = baraja.tomarCarta();

                    if (carta == null) {
                        salida.println("SIN_CARTA");
                    } else {
                        salida.println(
                            "CARTA|" + carta.getNombre()
                            + "|" + carta.getValorBase()
                        );
                    }

                } else if (mensaje.equals("FIN")) {
                    break;
                }
            }

            System.out.println("[MESA] Todos los jugadores terminaron.");

            Thread hiloCrupier = new Thread(crupier, "HILO-CRUPIER");
            hiloCrupier.start();
            hiloCrupier.join();

            salida.println(
                "FINAL|" + crupier.getPuntos()
                + "|" + crupier.getMano().mostrarCartas()
            );

            System.out.println("[SERVIDOR] Partida finalizada.");
        }
    }
}