FROM python:3.11-slim

# Establecer directorio de trabajo
WORKDIR /app

# Copiar archivos de dependencias primero (para mejor cache de Docker)
COPY requirements.txt .

# Instalar dependencias
RUN pip install --no-cache-dir -r requirements.txt

# Copiar código de la aplicación
COPY . .

# Crear directorio para datos persistentes
RUN mkdir -p /app/data

# Crear usuario no-root para seguridad
RUN groupadd -r monitor && useradd -r -g monitor -d /app -s /sbin/nologin monitor \
    && chown -R monitor:monitor /app

# Variables de entorno por defecto (SIN tokens sensibles)
ENV PADLET_FEED_URL=""
ENV PADLET_NAME="CONVOCATORIA DE SERVICIO SOCIAL"
ENV MONITOR_INTERVAL=300
ENV MONITOR_MAX_RETRIES=3
ENV MONITOR_RETRY_DELAY=30
ENV STATE_FILE_PATH="/app/data/padlet_state.json"
ENV NOTIFICATION_METHOD="ntfy"
ENV NTFY_TOPIC="servicio-tec"
ENV NTFY_SERVER="https://ntfy.sh"
ENV LOG_LEVEL="INFO"
ENV LOG_FILE="/app/data/padlet_monitor.log"

# Volumen para datos persistentes (estado y logs)
VOLUME ["/app/data"]

# Cambiar a usuario no-root
USER monitor

# Comando por defecto
CMD ["python", "monitor.py"]