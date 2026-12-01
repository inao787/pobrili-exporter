FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY exporter.py provider.py config.yml ./
USER 10001:10001
EXPOSE 9808
CMD ["python", "-u", "exporter.py"]
