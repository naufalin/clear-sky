FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS tools
RUN apt-get update \
    && apt-get install -y --no-install-recommends libreoffice-impress poppler-utils fonts-dejavu-core \
    && apt-get clean
COPY sandbox/pptx/requirements.txt /tmp/clear-sky-pptx-requirements.txt
RUN python -m pip install --disable-pip-version-check --no-cache-dir --no-deps \
    --only-binary=:all: --require-hashes -r /tmp/clear-sky-pptx-requirements.txt

FROM tools
COPY clear_sky/office_package.py clear_sky/presentation_package.py /usr/local/lib/python3.12/site-packages/clear_sky/
COPY sandbox/pptx/check_pptx.py /opt/clear-sky/check_pptx.py
