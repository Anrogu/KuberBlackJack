package Blackjack_Hilos_Semaforos;

public class Crupier implements Runnable {

    private final Baraja baraja;
    private final Mano mano;

    public Crupier(Baraja baraja) {

        this.baraja = baraja;
        this.mano = new Mano();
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
                "[" + hilo + "] TURNO DEL CRUPIER"
            );

            System.out.println(
                "Carta visible: [" +
                mano.getCartas().get(0).getNombre() +
                "]"
            );

            System.out.println(
                "Carta oculta: [?]"
            );

            Thread.sleep(1200);

            Carta oculta =
                    mano.getCartas().get(1);

            System.out.println(
                "[" + hilo + "] " +
                "El crupier revela su carta: [" +
                oculta.getNombre() +
                "]"
            );

            System.out.println(
                "Total inicial del crupier: " +
                mano.getTotal()
            );

            Thread.sleep(700);

            if (mano.esBlackjack()) {

                System.out.println(
                    ">>> CRUPIER TIENE BLACKJACK!"
                );

                return;
            }

            while (mano.getTotal() < 17) {

                System.out.println(
                    "[" + hilo +
                    "] Crupier toma una carta."
                );

                Carta carta =
                        baraja.tomarCarta();

                if (carta == null) {
                    break;
                }

                mano.agregarCarta(carta);

                System.out.println(
                    "[" + hilo +
                    "] Crupier recibe [" +
                    carta.getNombre() +
                    "]"
                );

                System.out.println(
                    "Cartas del crupier: " +
                    mano.mostrarCartas()
                );

                System.out.println(
                    "Nuevo total: " +
                    mano.getTotal()
                );

                Thread.sleep(700);
            }

            if (mano.getTotal() > 21) {

                System.out.println(
                    ">>> CRUPIER VOLÓ con " +
                    mano.getTotal()
                );

            } else {

                System.out.println(
                    ">>> CRUPIER SE PLANTA con " +
                    mano.getTotal()
                );
            }

        } catch (InterruptedException e) {

            Thread.currentThread().interrupt();
        }
    }
}