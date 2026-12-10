# Imagen multi-etapa: compila con el JDK y ejecuta con el JRE.
# Se usa Alpine para reducir el tamaño y el tiempo de descarga en equipos
# nuevos (la imagen final ronda los 180 MB en lugar de ~450 MB).
FROM eclipse-temurin:21-jdk-alpine AS build

WORKDIR /app

# curl + certificados para descargar el driver de PostgreSQL durante el build.
RUN apk add --no-cache curl ca-certificates \
    && mkdir -p /app/lib \
    && curl -fsSL -o /app/lib/postgresql-42.7.4.jar \
       https://repo1.maven.org/maven2/org/postgresql/postgresql/42.7.4/postgresql-42.7.4.jar

COPY *.java .

RUN javac -cp "/app/lib/*" -d . *.java

FROM eclipse-temurin:21-jre-alpine

WORKDIR /app

COPY --from=build /app /app

EXPOSE 8080

CMD ["java", "-cp", ".:/app/lib/*", "Blackjack_Hilos_Semaforos.ServidorHttp"]
