FROM eclipse-temurin:17-jdk

WORKDIR /app

ADD https://repo1.maven.org/maven2/org/postgresql/postgresql/42.7.4/postgresql-42.7.4.jar /app/lib/

COPY *.java .

RUN javac -cp "/app/lib/*" -d . *.java

EXPOSE 8080

CMD ["java", "-cp", ".:/app/lib/*", "Blackjack_Hilos_Semaforos.ServidorHttp"]
