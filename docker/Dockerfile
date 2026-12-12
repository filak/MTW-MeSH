FROM eclipse-temurin:21-jre-jammy AS java
FROM python:3.12-slim-bookworm

ARG JENA_VERSION=5.6.0
ENV JAVA_HOME=/opt/java/openjdk \
    JAVA_TOOL_OPTIONS=--add-modules=jdk.incubator.vector \
    JENA_HOME=/opt/jena \
    FUSEKI_HOME=/opt/fuseki \
    FUSEKI_BASE=/data/fuseki \
    PATH=/opt/java/openjdk/bin:/opt/jena/bin:$PATH \
    PYTHONUNBUFFERED=1
COPY --from=java /opt/java/openjdk /opt/java/openjdk
RUN apt-get update \
    && apt-get install -y --no-install-recommends bash ca-certificates curl libodbc2 \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /opt/jena /opt/fuseki /opt/mtw /data /input /management \
    && for package in apache-jena apache-jena-fuseki; do \
         archive="${package}-${JENA_VERSION}.tar.gz"; \
         curl --fail --location --retry 3 "https://archive.apache.org/dist/jena/binaries/${archive}" -o "/tmp/${archive}"; \
         curl --fail --location --retry 3 "https://archive.apache.org/dist/jena/binaries/${archive}.sha512" -o /tmp/checksum; \
         expected="$(grep -oE '[a-fA-F0-9]{128}' /tmp/checksum | head -n 1)"; \
         test -n "$expected" && echo "${expected}  /tmp/${archive}" | sha512sum -c - || exit 1; \
         if [ "$package" = apache-jena ]; then destination=/opt/jena; else destination=/opt/fuseki; fi; \
         tar -xzf "/tmp/${archive}" --strip-components=1 -C "$destination" || exit 1; \
         rm "/tmp/${archive}" /tmp/checksum; \
       done
WORKDIR /app
COPY pyproject.toml setup.py MANIFEST.in requirements_mtw.txt ./
COPY src ./src
COPY instance/conf/mtw.ini instance/conf/mesh_Jena5.ttl instance/conf/structure.json instance/conf/mesh_tree_top_cs.json instance/conf/mesh_tree_top_fr.json instance/conf/norm_chars_table.tsv.txt ./instance/conf/
COPY instance/resources ./instance/resources
RUN pip install --no-cache-dir . && rm -rf /app/instance /app/src && mkdir -p /app/instance
COPY docker/manage.py docker/install.py /opt/mtw/
ENV MTW_INSTANCE_DIR=/app/instance MTW_DATA_DIR=/data MTW_BACKUP_DIR=/backups MTW_JENA_HOME=/opt/jena MTW_FUSEKI_JAR=/opt/fuseki/fuseki-server.jar
EXPOSE 3030 5900
ENTRYPOINT ["mtw"]
CMD ["rdf", "serve"]
