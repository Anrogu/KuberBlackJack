FROM eclipse-temurin:17-jdk

WORKDIR /app

COPY *.java .

RUN javac -d . *.java

EXPOSE 5000

CMD ["java", "Blackjack_Hilos_Semaforos.ServidorCrupier"]
