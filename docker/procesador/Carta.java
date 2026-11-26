package Blackjack_Hilos_Semaforos;

public class Carta {
	
	private final String nombre;
    private final int valorBase;

    public Carta(String nombre, int valorBase) {
        this.nombre = nombre;
        this.valorBase = valorBase;
    }

    public String getNombre() {
        return nombre;
    }

    public int getValorBase() {
        return valorBase;
    }

    @Override
    public String toString() {
        return nombre;
    }
}
