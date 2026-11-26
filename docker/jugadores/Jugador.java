package Blackjack_Hilos_Semaforos;

public class Jugador implements Runnable {

    private final String nombre;
    private final Baraja baraja;
    private final Mano mano;
    private final Estrategia estrategia;

    public Jugador(
            String nombre,
            Baraja baraja,
            Estrategia estrategia) {

        this.nombre = nombre;
        this.baraja = baraja;
        this.mano = new Mano();
        this.estrategia = estrategia;
    }

    public String getNombre() {
        return nombre;
    }

    public Mano getMano() {
        return mano;
    }

    public int getPuntos() {
        return mano.getTotal();
    }

    @Override
    public void run() {

        String hilo =
                Thread.currentThread().getName();

        try {

            System.out.println();
            System.out.println(
                "========================================"
            );

            System.out.println(
                "[" + hilo + "] TURNO DE " +
                nombre.toUpperCase()
            );

            System.out.println(
                "Cartas iniciales: " +
                mano.mostrarCartas()
            );

            System.out.println(
                "Total inicial: " +
                mano.getTotal()
            );

            if (mano.esBlackjack()) {

                System.out.println(
                    ">>> " + nombre +
                    " tiene BLACKJACK!"
                );

                return;
            }

            while (
                mano.getTotal() < 21 &&
                estrategia.debePedir(mano)
            ) {

                System.out.println(
                    "[" + hilo + "] " +
                    nombre +
                    " solicita una carta."
                );

                Carta carta =
                        baraja.tomarCarta();

                if (carta == null) {

                    System.out.println(
                        "La baraja está vacía."
                    );

                    break;
                }

                mano.agregarCarta(carta);

                System.out.println(
                    "[" + hilo + "] " +
                    nombre +
                    " recibe [" +
                    carta.getNombre() +
                    "]"
                );

                System.out.println(
                	    "[" + hilo + "] " +
                	    "Cartas: " +
                	    mano.mostrarCartas()
                
                );

                System.out.println(
                	    "[" + hilo + "] " +
                	    "Nuevo total: " +
                	    mano.getTotal()
                
                );

                Thread.sleep(700);
            }

            if (mano.getTotal() > 21) {

                System.out.println(
                    ">>> " +
                    nombre +
                    " VOLÓ con " +
                    mano.getTotal()
                );

            } else {

                System.out.println(
                    ">>> " +
                    nombre +
                    " SE PLANTA con " +
                    mano.getTotal()
                );
            }

        } catch (InterruptedException e) {

            Thread.currentThread().interrupt();

            System.out.println(
                nombre +
                " fue interrumpido."
            );
        }
    }
}