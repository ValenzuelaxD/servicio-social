# Monitor de Actualizaciones de Padlet

Un script Python que monitorea automáticamente un Padlet específico y envía notificaciones cuando se actualiza su contenido.

## Características

- 🔍 Monitoreo automático usando RSS
- 🔔 Múltiples métodos de notificación (email, Telegram, webhook, consola)
- 💾 Persistencia de estado entre ejecuciones
- ⚙️ Configuración externa flexible
- 📝 Logging detallado
- 🛡️ Manejo robusto de errores

## Requisitos

- Python 3.8 o superior
- pip (gestor de paquetes de Python)

## Instalación

1. Clona o descarga este repositorio
2. Instala las dependencias:

```bash
pip install -r requirements.txt
```

## Configuración

### Variables de Entorno (Recomendado para Dokploy)

El script soporta configuración mediante variables de entorno. Copia `.env.example` como `.env` y edita los valores:

```bash
cp .env.example .env
```

**Variables disponibles:**

| Variable | Descripción | Valor por defecto |
|----------|-------------|-------------------|
| `PADLET_FEED_URL` | URL del feed RSS | (requerido) |
| `PADLET_NAME` | Nombre del Padlet | CONVOCATORIA DE SERVICIO SOCIAL |
| `MONITOR_INTERVAL` | Segundos entre verificaciones | 300 |
| `NOTIFICATION_METHOD` | Método de notificación | ntfy |
| `NTFY_TOPIC` | Topic de NTFY | servicio-tec |
| `NTFY_SERVER` | Servidor NTFY | https://ntfy.sh |
| `LOG_LEVEL` | Nivel de log | INFO |

### Archivo YAML (Ejecución local)

Para ejecución local sin Dokploy, puedes usar un archivo `config.yaml`:

1. Copia el archivo de ejemplo:
```bash
cp config.example.yaml config.yaml
```

2. Edita el archivo `config.yaml` según tus necesidades:

```yaml
# URL del feed RSS del Padlet
padlet:
  feed_url: "https://padlet.com/padlets/TU_ID/exports/feed.xml?token=TU_TOKEN"
  name: "Nombre de tu Padlet"

# Intervalo de verificación (en segundos)
monitor:
  interval_seconds: 300  # 5 minutos

# Método de notificación
notification:
  method: "console"  # Options: console, email, telegram, webhook, ntfy
```

**Nota**: Las variables de entorno tienen PRIORIDAD sobre el archivo YAML.

## Uso

### Monitoreo Continuo

```bash
python monitor.py
```

### Verificación Única

```bash
python monitor.py --check
```

### Usar Configuración Personalizada

```bash
python monitor.py --config mi_config.yaml
```

## Métodos de Notificación

### Consola (Por defecto)
Imprime las notificaciones en la terminal.

### Email
Configura los parámetros SMTP en `config.yaml`:

```yaml
notification:
  method: "email"
  email:
    smtp_server: "smtp.gmail.com"
    smtp_port: 587
    sender: "tu@email.com"
    password: "tu_contraseña_app"
    recipient: "destinatario@email.com"
```

**Nota**: Para Gmail, usa una [contraseña de aplicación](https://myaccount.google.com/apppasswords).

### Telegram
1. Crea un bot con [@BotFather](https://t.me/BotFather)
2. Obtén el token del bot
3. Obtén tu chat_id enviando un mensaje a [@userinfobot](https://t.me/userinfobot)

```yaml
notification:
  method: "telegram"
  telegram:
    bot_token: "TU_TOKEN_BOT"
    chat_id: "TU_CHAT_ID"
```

### Webhook
Envía notificaciones a un endpoint HTTP:

```yaml
notification:
  method: "webhook"
  webhook:
    url: "https://tu-servidor.com/webhook"
    headers:
      Authorization: "Bearer tu_token"
```

## Ejecutar como Servicio

### Con Docker (Recomendado para Dokploy)

1. Construye la imagen:
```bash
docker build -t padlet-monitor .
```

2. Ejecuta con variables de entorno:
```bash
docker run -d \
  --name padlet-monitor \
  -e PADLET_FEED_URL="TU_URL_AQUI" \
  -e NTFY_TOPIC="tu-topic" \
  -e NOTIFICATION_METHOD="ntfy" \
  padlet-monitor
```

O usando un archivo `.env`:
```bash
docker run -d --name padlet-monitor --env-file .env padlet-monitor
```

### Con Dokploy (GitHub Auto-Deploy)

1. Sube el repositorio a GitHub
2. Conecta GitHub a Dokploy
3. Crea un proyecto y selecciona el repositorio
4. Configura las variables de entorno en Dokploy:
   - `PADLET_FEED_URL`: Tu URL del feed
   - `NTFY_TOPIC`: Tu topic de notificación
   - `NOTIFICATION_METHOD`: ntfy
5. Dokploy construirá y desplegará automáticamente

### En Linux (systemd)

1. Crea un archivo de servicio:

```bash
sudo nano /etc/systemd/system/padlet-monitor.service
```

2. Agrega el contenido:

```ini
[Unit]
Description=Padlet Monitor
After=network.target

[Service]
ExecStart=/usr/bin/python3 /ruta/a/padlet_monitor/monitor.py
WorkingDirectory=/ruta/a/padlet_monitor
Restart=always
User=tu_usuario

[Install]
WantedBy=multi-user.target
```

3. Habilita e inicia el servicio:

```bash
sudo systemctl enable padlet-monitor
sudo systemctl start padlet-monitor
```

### Con Docker

1. Crea un archivo `Dockerfile`:

```dockerfile
FROM python:3.9-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python", "monitor.py"]
```

2. Construye y ejecuta:

```bash
docker build -t padlet-monitor .
docker run -d --name padlet-monitor padlet-monitor
```

## Estructura de Archivos

```
padlet_monitor/
├── monitor.py              # Script principal
├── config.yaml             # Configuración (no incluir en git)
├── config.example.yaml     # Ejemplo de configuración
├── requirements.txt        # Dependencias de Python
├── padlet_state.json       # Estado del monitoreo (auto-generado)
├── padlet_monitor.log      # Archivo de log (auto-generado)
└── README.md              # Este archivo
```

## Solución de Problemas

### "Error: feedparser no está instalado"
```bash
pip install feedparser
```

### "No se pudo obtener el feed"
1. Verifica que la URL del feed sea correcta
2. Comprueba tu conexión a internet
3. Asegúrate de que el Padlet sea público

### "Las notificaciones de email no llegan"
1. Verifica que uses una contraseña de aplicación (no tu contraseña normal)
2. Comprueba que el servidor SMTP sea correcto
3. Revisa la carpeta de spam

## Licencia

MIT License - Ver archivo LICENSE para detalles.

## Autor

Creado con asistencia de IA - 2026