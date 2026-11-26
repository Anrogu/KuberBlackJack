package Blackjack_Hilos_Semaforos;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.PrintWriter;

public class BarajaRemota extends Baraja {

    private final BufferedReader entrada;
    private final PrintWriter salida;

    public BarajaRemota(
            BufferedReader entrada,
            PrintWriter salida) {
        this.entrada = entrada;
        this.salida = salida;
    }

    @Override
    public synchronized Carta tomarCarta()
            throws InterruptedException {

        try {
            System.out.println(
                "[RED] " + Thread.currentThread().getName()
                + " solicita una carta al crupier."
            );

            salida.println("PEDIR_CARTA");

            String respuesta = entrada.readLine();

            if (respuesta == null || respuesta.equals("SIN_CARTA")) {
                return null;
            }

            String[] datos = respuesta.split("\\|");

            if (datos.length != 3 || !datos[0].equals("CARTA")) {
                System.out.println("[RED] Respuesta no válida: " + respuesta);
                return null;
            }

            Carta carta = new Carta(
                datos[1],
                Integer.parseInt(datos[2])
            );

            System.out.println(
                "[RED] Carta recibida: [" + carta.getNombre() + "]"
            );

            return carta;

        } catch (IOException | NumberFormatException e) {
            System.out.println("[RED] Error al solicitar carta: " + e.getMessage());
            return null;
        }
    }

    @Override
    public void barajar() {
        // La baraja se baraja en el servidor.
    }
}
