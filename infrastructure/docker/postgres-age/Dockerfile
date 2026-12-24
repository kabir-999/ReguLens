# PostgreSQL 16 + Apache AGE 1.5.0 (official Apache AGE image).
FROM apache/age:release_PG16_1.5.0

# AGE must be preloaded: non-superuser roles cannot `LOAD 'age'`.
COPY init/ /docker-entrypoint-initdb.d/
CMD ["postgres", "-c", "shared_preload_libraries=age", "-c", "password_encryption=scram-sha-256", \
     "-c", "log_connections=on", "-c", "log_disconnections=on", "-c", "log_min_duration_statement=2000"]
