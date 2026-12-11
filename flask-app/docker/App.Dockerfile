FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
RUN apt-get update \
    && apt-get install -y --no-install-recommends libodbc2 util-linux \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements_mtw.txt ./
RUN pip install --no-cache-dir -r requirements_mtw.txt
COPY src ./src
COPY instance/conf/*.json instance/conf/norm_chars_table.tsv.txt /opt/default-instance/conf/
COPY instance/db/mtw_schema.sql /opt/default-instance/db/mtw_schema.sql
COPY instance/resources /opt/default-instance/resources
COPY docker/mtw-docker.ini /opt/default-instance/conf/mtw-docker.ini
COPY docker/install.py /opt/mtw/install.py
RUN mkdir -p /app/instance
EXPOSE 55930
ENTRYPOINT ["python", "/opt/mtw/install.py"]
CMD ["web"]
