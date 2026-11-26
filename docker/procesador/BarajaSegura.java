package Blackjack_Hilos_Semaforos;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.Semaphore;

/**
 * Baraja de 52 cartas para el procesador HTTP.
 * Igual que Baraja, pero sin mensajes por consola (bajo carga imprimir
 * cada carta distorsionaría las mediciones). Un semáforo binario garantiza
 * que solo un hilo extrae una carta a la vez.
 */
public class BarajaSegura {

    private final List<Carta> cartas = new ArrayList<>();
    private final Semaphore semaforo = new Semaphore(1);

    public BarajaSegura() {

        String[] nombres = {
            "2", "3", "4", "5", "6", "7", "8", "9", "10",
            "J", "Q", "K", "A"
        };

        for (String nombre : nombres) {

            int valor;

            if (nombre.equals("A")) {
                valor = 11;
            } else if (nombre.equals("J")
                    || nombre.equals("Q")
                    || nombre.equals("K")) {
                valor = 10;
            } else {
                valor = Integer.parseInt(nombre);
            }

            for (int i = 0; i < 4; i++) {
                cartas.add(new Carta(nombre, valor));
            }
        }

        Collections.shuffle(cartas);
    }

    public Carta tomarCarta() throws InterruptedException {

        semaforo.acquire();

        try {
            if (cartas.isEmpty()) {
                return null;
            }
            return cartas.remove(cartas.size() - 1);

        } finally {
            semaforo.release();
        }
    }

    public int restantes() {
        return cartas.size();
    }
}
