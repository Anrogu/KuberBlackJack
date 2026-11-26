package Blackjack_Hilos_Semaforos;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ThreadLocalRandom;

/**
 * Juega una partida completa de Blackjack dentro del procesador:
 * reparto, turno de cada jugador (un hilo por jugador que toma cartas de la
 * misma baraja protegida con semáforo), turno del crupier y resultados.
 * No guarda estado entre partidas, por eso se puede replicar sin problema.
 */
public class SimuladorPartida {

    public record ResultadoPartida(
            int puntosCrupier,
            List<String> cartasCrupier,
            List<RepositorioPartidas.ResultadoJugador> jugadores) {
    }

    public static ResultadoPartida jugar(int cantidad)
            throws InterruptedException {

        BarajaSegura baraja = new BarajaSegura();

        List<Mano> manos = new ArrayList<>();
        for (int i = 0; i < cantidad; i++) {
            manos.add(new Mano());
        }

        Mano crupier = new Mano();

        // Reparto: dos rondas, un jugador a la vez y luego el crupier
        for (int ronda = 1; ronda <= 2; ronda++) {
            for (int i = 0; i < cantidad; i++) {
                manos.get(i).agregarCarta(baraja.tomarCarta());
            }
            crupier.agregarCarta(baraja.tomarCarta());
        }

        // Estrategia aleatoria por jugador (umbral 16, 17, 18 o 19)
        int[] limites = new int[cantidad];
        String[] nombresEstrategia = new String[cantidad];

        for (int i = 0; i < cantidad; i++) {
            limites[i] = 16 + ThreadLocalRandom.current().nextInt(4);
            nombresEstrategia[i] = nombreEstrategia(limites[i]);
        }

        // Un hilo por jugador, todos sobre la misma baraja
        List<Thread> hilos = new ArrayList<>();

        for (int i = 0; i < cantidad; i++) {

            final Mano mano = manos.get(i);
            final EstrategiaPorUmbral estrategia =
                    new EstrategiaPorUmbral(limites[i]);

            Thread hilo = new Thread(
                    () -> jugarMano(baraja, mano, estrategia),
                    "jugador-" + (i + 1));

            hilos.add(hilo);
            hilo.start();
        }

        for (Thread hilo : hilos) {
            hilo.join();
        }

        // Turno del crupier
        if (!crupier.esBlackjack()) {
            while (crupier.getTotal() < 17) {
                Carta carta = baraja.tomarCarta();
                if (carta == null) {
                    break;
                }
                crupier.agregarCarta(carta);
            }
        }

        int puntosCrupier = crupier.getTotal();

        // Resultados (misma lógica que ClienteJugadores)
        List<RepositorioPartidas.ResultadoJugador> filas = new ArrayList<>();

        for (int i = 0; i < cantidad; i++) {

            Mano mano = manos.get(i);
            int puntos = mano.getTotal();

            boolean blackjack = mano.esBlackjack() && puntosCrupier != 21;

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

            filas.add(new RepositorioPartidas.ResultadoJugador(
                    i + 1,
                    nombresEstrategia[i],
                    puntos,
                    nombres(mano),
                    gana,
                    pierde,
                    empata,
                    blackjack));
        }

        return new ResultadoPartida(puntosCrupier, nombres(crupier), filas);
    }

    private static void jugarMano(
            BarajaSegura baraja, Mano mano, EstrategiaPorUmbral estrategia) {

        try {
            if (mano.esBlackjack()) {
                return;
            }

            while (mano.getTotal() < 21 && estrategia.debePedir(mano)) {
                Carta carta = baraja.tomarCarta();
                if (carta == null) {
                    break;
                }
                mano.agregarCarta(carta);
            }

        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    private static List<String> nombres(Mano mano) {
        List<String> lista = new ArrayList<>();
        for (Carta carta : mano.getCartas()) {
            lista.add(carta.getNombre());
        }
        return lista;
    }

    private static String nombreEstrategia(int limite) {
        switch (limite) {
            case 16:
                return "AGRESIVO";
            case 17:
                return "COMO_CRUPIER";
            case 18:
                return "CONSERVADOR";
            default:
                return "BASICA";
        }
    }
}
