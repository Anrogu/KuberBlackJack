package Blackjack_Hilos_Semaforos;

public class EstrategiaPorUmbral implements Estrategia {

    private final int limite;

    public EstrategiaPorUmbral(int limite) {
        this.limite = limite;
    }

    @Override
    public boolean debePedir(Mano mano) {

        return mano.getTotal() < limite;
    }

    public int getLimite() {
        return limite;
    }
}
