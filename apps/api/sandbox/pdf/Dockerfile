FROM python@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89
RUN apk add --no-cache weasyprint=68.1-r1 py3-pypdf=6.12.1-r0 font-dejavu=2.37-r6
COPY render_pdf.py /opt/clear-sky/render_pdf.py
