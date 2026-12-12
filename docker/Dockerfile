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
    && apt-get install -y --no-install-recommends bash ca-certificates curl util-linux \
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
COPY instance/conf/mesh_Jena5.ttl /opt/mtw/mesh.ttl
RUN sed -i 's|d:/Data/jena5/databases/mesh|/data/database|; s|d:/Data/jena5/indexes/mesh|/data/index|' /opt/mtw/mesh.ttl
COPY src/tools/mesh-nt2trx.py /opt/mtw/mesh-nt2trx.py
COPY docker/manage.py /opt/mtw/manage.py
WORKDIR /data
EXPOSE 3030
# One lock covers loading, indexing, and the complete server lifetime.
ENTRYPOINT ["python", "/opt/mtw/manage.py"]
CMD ["serve"]
