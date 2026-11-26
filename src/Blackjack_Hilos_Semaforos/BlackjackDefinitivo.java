package Blackjack_Hilos_Semaforos;

import java.util.ArrayList;
import java.util.List;
import java.util.Random;
import java.util.Scanner;

public class BlackjackDefinitivo {

    public static void main(String[] args)
            throws InterruptedException {

        Scanner sc = new Scanner(System.in);

        boolean continuar = true;

        System.out.println();
        System.out.println(
            "========================================"
        );

        System.out.println(
            "       BLACKJACK MULTIHILO"
        );

        System.out.println(
            "    HILOS + SEMÁFOROS + JAVA"
        );

        System.out.println(
            "========================================"
        );

        while (continuar) {

            System.out.print(
                "\n¿Cuántos jugadores participarán? (1-6): "
            );

            int numJugadores;

            try {

                numJugadores = sc.nextInt();

            } catch (Exception e) {

                System.out.println(
                    "Entrada inválida."
                );

                sc.nextLine();
                continue;
            }

            if (numJugadores < 1) {
                numJugadores = 1;
            }

            if (numJugadores > 6) {
                numJugadores = 6;
            }

            // ====================================
            // 1. INICIALIZACIÓN
            // ====================================

            HiloInicializacion inicializacion =
                    new HiloInicializacion();

            Thread hiloInicializacion =
                    new Thread(
                        inicializacion,
                        "HILO-INICIALIZACION"
                    );

            hiloInicializacion.start();

            hiloInicializacion.join();

            Baraja baraja =
                    inicializacion.getBaraja();

            // ====================================
            // 2. CREAR JUGADORES
            // ====================================

            List<Jugador> jugadores =
                    new ArrayList<>();

            List<Thread> hilosJugadores =
                    new ArrayList<>();

            Random random = new Random();

            for (int i = 1;
                 i <= numJugadores;
                 i++) {

                int limite =
                        16 + random.nextInt(4);

                Jugador jugador =
                        new Jugador(
                            "Jugador " + i,
                            baraja,
                            new EstrategiaPorUmbral(
                                limite
                            )
                        );

                jugadores.add(jugador);

                Thread hilo =
                        new Thread(
                            jugador,
                            "HILO-JUGADOR-" + i
                        );

                hilosJugadores.add(hilo);

                System.out.println(
                    "Creado " +
                    hilo.getName() +
                    " - estrategia: plantarse en " +
                    limite
                );
            }

            // ====================================
            // 3. CREAR CRUPIER
            // ====================================

            Crupier crupier =
                    new Crupier(baraja);

            Thread hiloCrupier =
                    new Thread(
                        crupier,
                        "HILO-CRUPIER"
                    );

            // ====================================
            // 4. REPARTIR CARTAS
            // ====================================

            System.out.println();
            System.out.println(
                "========================================"
            );

            System.out.println(
                "[MESA] REPARTIENDO CARTAS"
            );

            System.out.println(
                "========================================"
            );

            for (int ronda = 1;
                 ronda <= 2;
                 ronda++) {

                System.out.println(
                    "\n[MESA] Ronda de reparto " +
                    ronda
                );

                for (Jugador jugador :
                        jugadores) {

                    Carta carta =
                            baraja.tomarCarta();

                    jugador
                        .getMano()
                        .agregarCarta(carta);

                    System.out.println(
                        jugador.getNombre() +
                        " recibe [" +
                        carta.getNombre() +
                        "]"
                    );
                }

                Carta cartaCrupier =
                        baraja.tomarCarta();

                crupier
                    .getMano()
                    .agregarCarta(
                        cartaCrupier
                    );

                System.out.println(
                    "Crupier recibe una carta."
                );
            }

            System.out.println();
            System.out.println(
                "[MESA] Reparto terminado."
            );

            System.out.println(
                "[MESA] Cartas restantes: " +
                baraja.cartasRestantes()
            );

            Thread.sleep(1000);

            // ====================================
            // 5. INICIAR JUGADORES
            // ====================================

            System.out.println();
            System.out.println(
                "========================================"
            );

            System.out.println(
                "          TURNOS DE JUGADORES"
            );

            System.out.println(
                "========================================"
            );

            for (Thread hilo :
                    hilosJugadores) {

                hilo.start();
            }

            // Esperar a que todos terminen

            for (Thread hilo :
                    hilosJugadores) {

                hilo.join();
            }

            // ====================================
            // 6. TURNO DEL CRUPIER
            // ====================================

            System.out.println();
            System.out.println(
                "Todos los jugadores terminaron."
            );

            System.out.println(
                "Inicia el crupier..."
            );

            hiloCrupier.start();

            hiloCrupier.join();

            // ====================================
            // 7. RESULTADOS
            // ====================================

            mostrarResultados(
                jugadores,
                crupier
            );

            // ====================================
            // 8. OTRA PARTIDA
            // ====================================

            System.out.print(
                "\n¿Deseas simular otra partida? (s/n): "
            );

            String respuesta =
                    sc.next();

            continuar =
                    respuesta.equalsIgnoreCase("s");
        }

        System.out.println();
        System.out.println(
            "========================================"
        );

        System.out.println(
            "Gracias por utilizar Blackjack."
        );

        System.out.println(
            "========================================"
        );

        sc.close();
    }

    private static void mostrarResultados(
            List<Jugador> jugadores,
            Crupier crupier) {

        System.out.println();
        System.out.println(
            "========================================"
        );

        System.out.println(
            "          RESULTADOS FINALES"
        );

        System.out.println(
            "========================================"
        );

        int puntosCrupier =
                crupier.getPuntos();

        System.out.println(
            "CRUPIER: " +
            puntosCrupier +
            "  " +
            crupier.getMano().mostrarCartas()
        );

        if (puntosCrupier > 21) {

            System.out.println(
                "El crupier se pasó de 21."
            );
        }

        for (Jugador jugador :
                jugadores) {

            int puntos =
                    jugador.getPuntos();

            System.out.print(
                jugador.getNombre() +
                ": " +
                puntos
            );

            if (puntos > 21) {

                System.out.println(
                    " -> PERDIÓ (VOLÓ)"
                );

            } else if (
                    jugador.getMano()
                          .esBlackjack()) {

                System.out.println(
                    " -> BLACKJACK"
                );

            } else if (
                    puntosCrupier > 21) {

                System.out.println(
                    " -> GANÓ"
                );

            } else if (
                    puntos > puntosCrupier) {

                System.out.println(
                    " -> GANÓ"
                );

            } else if (
                    puntos == puntosCrupier) {

                System.out.println(
                    " -> EMPATE"
                );

            } else {

                System.out.println(
                    " -> PERDIÓ"
                );
            }
        }

        System.out.println(
            "========================================"
        );
    }
}