package Blackjack_Hilos_Semaforos;

import java.util.ArrayList;
import java.util.List;

public class Mano {

    private final List<Carta> cartas;

    public Mano() {
        cartas = new ArrayList<>();
    }

    public synchronized void agregarCarta(Carta carta) {
        if (carta != null) {
            cartas.add(carta);
        }
    }

    public synchronized int getTotal() {

        int total = 0;
        int ases = 0;

        for (Carta carta : cartas) {

            if (carta.getNombre().equals("A")) {
                ases++;
                total += 11;
            } else {
                total += carta.getValorBase();
            }
        }

        // Convertir As de 11 a 1 cuando sea necesario
        while (total > 21 && ases > 0) {
            total -= 10;
            ases--;
        }

        return total;
    }

    public synchronized boolean esBlackjack() {
        return cartas.size() == 2 && getTotal() == 21;
    }

    public synchronized boolean estaPasado() {
        return getTotal() > 21;
    }

    public synchronized List<Carta> getCartas() {
        return new ArrayList<>(cartas);
    }

    public synchronized String mostrarCartas() {

        StringBuilder resultado = new StringBuilder();

        for (Carta carta : cartas) {
            resultado.append("[")
                    .append(carta.getNombre())
                    .append("] ");
        }

        return resultado.toString().trim();
    }

    public synchronized int cantidadCartas() {
        return cartas.size();
    }
}
