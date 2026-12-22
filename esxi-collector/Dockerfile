FROM python:3.11-slim
WORKDIR /collector
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chmod=0444 esxi_host.py .
USER 65534:65534
CMD ["python","-Bu","esxi_host.py"]


