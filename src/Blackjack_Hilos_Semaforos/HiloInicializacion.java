package Blackjack_Hilos_Semaforos;

public class HiloInicializacion implements Runnable {

    private Baraja baraja;

    @Override
    public void run() {

        System.out.println();
        System.out.println(
            "========================================"
        );

        System.out.println(
            "[HILO-INICIALIZACION] " +
            "Creando nueva baraja..."
        );

        baraja = new Baraja();

        System.out.println(
            "[HILO-INICIALIZACION] " +
            "Baraja creada con " +
            baraja.cartasRestantes() +
            " cartas."
        );

        System.out.println(
            "[HILO-INICIALIZACION] " +
            "Barajando cartas..."
        );

        baraja.barajar();

        System.out.println(
            "[HILO-INICIALIZACION] " +
            "Baraja lista."
        );
    }

    public Baraja getBaraja() {
        return baraja;
    }
}