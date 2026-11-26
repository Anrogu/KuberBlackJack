FROM eclipse-temurin:17-jdk
WORKDIR /app
ADD https://repo1.maven.org/maven2/org/postgresql/postgresql/42.7.4/postgresql-42.7.4.jar /app/lib/
COPY *.java .
RUN javac -d . *.java
CMD ["tail", "-f", "/dev/null"]