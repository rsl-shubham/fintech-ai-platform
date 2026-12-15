FROM eclipse-temurin:17-jre
WORKDIR /app
COPY ledger-service/build/libs/ledger-service-0.1.0-SNAPSHOT.jar app.jar
EXPOSE 8082
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
