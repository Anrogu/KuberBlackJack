package Blackjack_Hilos_Semaforos;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.Semaphore;

public class Baraja {

    private final List<Carta> cartas;

    // Semáforo binario: solamente un hilo puede tomar
    // una carta de la baraja al mismo tiempo.
    private final Semaphore semaforo;

    public Baraja() {

        cartas = new ArrayList<>();
        semaforo = new Semaphore(1);

        crearBaraja();
    }

    private void crearBaraja() {

        String[] nombres = {
            "2", "3", "4", "5", "6", "7",
            "8", "9", "10",
            "J", "Q", "K", "A"
        };

        for (String nombre : nombres) {

            int valor;

            if (nombre.equals("A")) {
                valor = 11;
            } 
            else if (
                nombre.equals("J") ||
                nombre.equals("Q") ||
                nombre.equals("K")
            ) {
                valor = 10;
            } 
            else {
                valor = Integer.parseInt(nombre);
            }

            // Cuatro cartas de cada valor
            for (int i = 0; i < 4; i++) {
                cartas.add(new Carta(nombre, valor));
            }
        }
    }

    public void barajar() {

        Collections.shuffle(cartas);
    }

    public Carta tomarCarta() throws InterruptedException {

        System.out.println(
            "[SEMÁFORO] " +
            Thread.currentThread().getName() +
            " solicita acceso a la baraja."
        );

        semaforo.acquire();

        try {

            System.out.println(
                "[SEMÁFORO] " +
                Thread.currentThread().getName() +
                " obtuvo acceso a la baraja."
            );

            if (cartas.isEmpty()) {
                return null;
            }

            Carta carta = cartas.remove(0);

            System.out.println(
                "[BARAJA] " +
                Thread.currentThread().getName() +
                " retiró [" +
                carta.getNombre() +
                "]"
            );

            return carta;

        } finally {

            semaforo.release();

            System.out.println(
                "[SEMÁFORO] " +
                Thread.currentThread().getName() +
                " liberó la baraja."
            );
        }
    }

    public int cartasRestantes() {

        return cartas.size();
    }
}
