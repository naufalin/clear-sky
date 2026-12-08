FROM python@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89
COPY requirements.txt /tmp/clear-sky-docx-requirements.txt
RUN python -m pip install --disable-pip-version-check --no-cache-dir --no-deps \
    --only-binary=:all: --require-hashes -r /tmp/clear-sky-docx-requirements.txt
