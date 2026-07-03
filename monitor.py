#!/usr/bin/env python3
"""
Monitor de Actualizaciones de Padlet
====================================

Este script monitorea automáticamente un Padlet específico y envía
notificaciones cuando se actualiza su contenido usando el feed RSS.

Autor: Asistente de IA
Fecha: 2026-07-03
Versión: 1.0.0
"""

import os
import sys
import json
import time
import hashlib
import logging
import signal
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict
from logging.handlers import RotatingFileHandler

try:
    import feedparser
except ImportError:
    print("Error: feedparser no está instalado. Ejecuta: pip install feedparser")
    sys.exit(1)

try:
    import yaml
except ImportError:
    print("Error: pyyaml no está instalado. Ejecuta: pip install pyyaml")
    sys.exit(1)

try:
    import requests
except ImportError:
    print("Error: requests no está instalado. Ejecuta: pip install requests")
    sys.exit(1)


@dataclass
class Post:
    """Representa un post del Padlet"""
    id: str
    title: str
    author: str
    published: str
    content_hash: str
    link: str
    summary: str


@dataclass
class Change:
    """Representa un cambio detectado"""
    type: str  # 'new', 'modified', 'deleted'
    post: Post
    timestamp: str


class PadletMonitor:
    """Monitor principal de Padlet"""
    
    def __init__(self, config_path: str = "config.yaml"):
        """
        Inicializar el monitor
        
        Args:
            config_path: Ruta al archivo de configuración
        """
        self.config = self._load_config(config_path)
        self._setup_logging()
        self.state_file = Path(self.config['state']['file_path'])
        self.running = True
        
        # Registrar manejador de señales para apagado limpio
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
        
        self.logger.info("Monitor de Padlet inicializado")
    
    def _load_config(self, config_path: str) -> Dict:
        """
        Cargar configuración desde variables de entorno o archivo YAML.
        
        Prioridad:
        1. Variables de entorno (para Docker/Dokploy)
        2. Archivo YAML (para ejecución local)
        3. Valores por defecto
        """
        # Configuración por defecto (sin tokens hardcodeados)
        default_config = {
            'padlet': {
                'feed_url': None,  # REQUERIDO via env o config
                'name': 'CONVOCATORIA DE SERVICIO SOCIAL'
            },
            'monitor': {
                'interval_seconds': 300,
                'max_retries': 3,
                'retry_delay_seconds': 30
            },
            'state': {
                'file_path': '/app/data/padlet_state.json'
            },
            'notification': {
                'method': 'ntfy'
            },
            'logging': {
                'level': 'INFO',
                'file': '/app/data/padlet_monitor.log',
                'max_bytes': 10485760,
                'backup_count': 5
            }
        }
        
        # Cargar desde YAML si existe (para ejecución local)
        config_file = Path(config_path)
        if config_file.exists():
            with open(config_file, 'r', encoding='utf-8') as f:
                yaml_config = yaml.safe_load(f)
                if yaml_config:
                    # Fusionar con defaults
                    default_config = self._deep_merge(default_config, yaml_config)
        
        # Sobreescribir con variables de entorno (PRIORIDAD MÁXIMA)
        env_config = self._load_from_env()
        if env_config:
            default_config = self._deep_merge(default_config, env_config)
        
        # Validar que feed_url esté configurado
        if not default_config.get('padlet', {}).get('feed_url'):
            raise ValueError(
                "PADLET_FEED_URL es requerido. "
                "Configúralo via variable de entorno o en config.yaml"
            )
        
        return default_config
    
    def _deep_merge(self, base: Dict, override: Dict) -> Dict:
        """Fusionar dos diccionarios anidados"""
        result = base.copy()
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = self._deep_merge(result[key], value)
            else:
                result[key] = value
        return result
    
    def _load_from_env(self) -> Optional[Dict]:
        """Cargar configuración desde variables de entorno"""
        env_config = {}
        
        # Variables de entorno soportadas
        env_mapping = {
            'PADLET_FEED_URL': ('padlet', 'feed_url'),
            'PADLET_NAME': ('padlet', 'name'),
            'PADLET_API_KEY': ('padlet', 'api_key'),
            'PADLET_BOARD_ID': ('padlet', 'board_id'),
            'MONITOR_INTERVAL': ('monitor', 'interval_seconds'),
            'MONITOR_MAX_RETRIES': ('monitor', 'max_retries'),
            'MONITOR_RETRY_DELAY': ('monitor', 'retry_delay_seconds'),
            'STATE_FILE_PATH': ('state', 'file_path'),
            'NOTIFICATION_METHOD': ('notification', 'method'),
            'NTFY_TOPIC': ('notification', 'ntfy', 'topic'),
            'NTFY_SERVER': ('notification', 'ntfy', 'server'),
            'TELEGRAM_BOT_TOKEN': ('notification', 'telegram', 'bot_token'),
            'TELEGRAM_CHAT_ID': ('notification', 'telegram', 'chat_id'),
            'LOG_LEVEL': ('logging', 'level'),
            'LOG_FILE': ('logging', 'file'),
        }
        
        # Construir config desde variables de entorno
        for env_var, path in env_mapping.items():
            value = os.environ.get(env_var)
            if value is not None:
                # Crear estructura anidada
                current = env_config
                for key in path[:-1]:
                    if key not in current:
                        current[key] = {}
                    current = current[key]
                
                # Convertir tipos numéricos
                if path[-1] in ('interval_seconds', 'max_retries', 'retry_delay_seconds', 'max_bytes', 'backup_count'):
                    try:
                        value = int(value)
                    except ValueError:
                        pass
                
                current[path[-1]] = value
        
        return env_config if env_config else None
    
    def _setup_logging(self):
        """Configurar sistema de logging"""
        log_config = self.config.get('logging', {})
        log_level = getattr(logging, log_config.get('level', 'INFO'))
        log_file = log_config.get('file', 'padlet_monitor.log')
        max_bytes = log_config.get('max_bytes', 10485760)
        backup_count = log_config.get('backup_count', 5)
        
        # Crear logger
        self.logger = logging.getLogger('PadletMonitor')
        self.logger.setLevel(log_level)
        
        # Formatter
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        
        # Console handler
        console_handler = logging.StreamHandler()
        console_handler.setLevel(log_level)
        console_handler.setFormatter(formatter)
        self.logger.addHandler(console_handler)
        
        # File handler
        try:
            file_handler = RotatingFileHandler(
                log_file,
                maxBytes=max_bytes,
                backupCount=backup_count,
                encoding='utf-8'
            )
            file_handler.setLevel(log_level)
            file_handler.setFormatter(formatter)
            self.logger.addHandler(file_handler)
        except Exception as e:
            self.logger.warning(f"No se pudo crear archivo de log: {e}")
    
    def _signal_handler(self, signum, frame):
        """Manejador de señales para apagado limpio"""
        self.logger.info(f"Señal recibida ({signum}), apagando...")
        self.running = False
    
    def _load_state(self) -> Dict:
        """Cargar estado anterior desde archivo"""
        if not self.state_file.exists():
            return {'posts': {}, 'last_check': None}
        
        try:
            with open(self.state_file, 'r', encoding='utf-8') as f:
                state = json.load(f)
                self.logger.debug(f"Estado cargado: {len(state.get('posts', {}))} posts")
                return state
        except Exception as e:
            self.logger.error(f"Error cargando estado: {e}")
            return {'posts': {}, 'last_check': None}
    
    def _save_state(self, state: Dict):
        """Guardar estado en archivo de forma atómica"""
        try:
            # Escribir a archivo temporal primero, luego renombrar atómicamente
            temp_file = self.state_file.with_suffix('.tmp')
            with open(temp_file, 'w', encoding='utf-8') as f:
                json.dump(state, f, indent=2, ensure_ascii=False)
            
            # Renombrar atómicamente (previene corrupción si hay crash)
            temp_file.replace(self.state_file)
            self.logger.debug("Estado guardado exitosamente")
        except Exception as e:
            self.logger.error(f"Error guardando estado: {e}")
    
    def _calculate_content_hash(self, content: str) -> str:
        """Calcular hash del contenido para detectar cambios"""
        return hashlib.md5(content.encode('utf-8')).hexdigest()
    
    def _fetch_feed(self) -> Optional[feedparser.FeedParserDict]:
        """Obtener y parsear el feed RSS"""
        feed_url = self.config['padlet']['feed_url']
        max_retries = self.config['monitor']['max_retries']
        retry_delay = self.config['monitor']['retry_delay_seconds']
        
        for attempt in range(max_retries):
            try:
                self.logger.info(f"Obteniendo feed RSS (intento {attempt + 1}/{max_retries})")
                
                feed = feedparser.parse(feed_url)
                
                # Verificar si el feed es válido
                if feed.bozo and not feed.entries:
                    self.logger.warning(f"Feed parseado con advertencias: {feed.bozo_exception}")
                
                # Verificar si hay entries
                if not feed.entries:
                    self.logger.warning("Feed RSS vacío - puede que no haya posts o el token haya expirado")
                    # Intentar método alternativo
                    return self._fetch_via_api()
                
                self.logger.info(f"Feed obtenido: {len(feed.entries)} entries")
                return feed
                
            except Exception as e:
                self.logger.warning(f"Error obteniendo feed (intento {attempt + 1}): {e}")
                
                if attempt < max_retries - 1:
                    self.logger.info(f"Reintentando en {retry_delay} segundos...")
                    time.sleep(retry_delay)
        
        self.logger.error("No se pudo obtener el feed después de múltiples intentos")
        return None
    
    def _fetch_via_api(self) -> Optional[feedparser.FeedParserDict]:
        """Método alternativo: usar la API pública de Padlet"""
        api_key = self.config.get('padlet', {}).get('api_key')
        board_id = self.config.get('padlet', {}).get('board_id')
        
        if not api_key or not board_id:
            self.logger.info("API key o board_id no configurados, usando método de scraping")
            return self._fetch_via_scraping()
        
        try:
            url = f"https://api.padlet.dev/v1/boards/{board_id}"
            params = {'include': 'posts,sections,comments'}
            headers = {'X-API-KEY': api_key}
            
            self.logger.info(f"Obteniendo datos via API: {url}")
            
            response = requests.get(url, params=params, headers=headers, timeout=30)
            response.raise_for_status()
            
            data = response.json()
            
            # Convertir formato API a formato feedparser
            feed = self._convert_api_to_feed(data)
            
            self.logger.info(f"API response procesada: {len(feed.entries)} posts")
            return feed
            
        except Exception as e:
            self.logger.warning(f"Error usando API: {e}")
            return self._fetch_via_scraping()
    
    def _fetch_via_scraping(self) -> Optional[feedparser.FeedParserDict]:
        """Método alternativo: usar endpoint interno de Padlet"""
        try:
            import re
            import json
            
            feed_url = self.config['padlet']['feed_url']
            
            # Extraer token del feed URL
            token_match = re.search(r'token=([^&]+)', feed_url)
            token = token_match.group(1) if token_match else None
            
            # Extraer board_id del feed URL
            board_match = re.search(r'/padlets/([^/]+)/', feed_url)
            board_id = board_match.group(1) if board_match else None
            
            if not token:
                self.logger.warning("No se pudo extraer token del feed URL")
                return None
            
            self.logger.info(f"Usando endpoint interno de Padlet")
            
            # Primero, obtener la página principal para obtener cookies y headers
            base_url = f"https://padlet.com/padlets/{board_id}"
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.5',
                'Referer': base_url,
            }
            
            # Obtener sesión
            session = requests.Session()
            main_response = session.get(base_url, headers=headers, timeout=30)
            
            # Buscar el endpoint de starting_state en el HTML
            starting_state_match = re.search(
                r'href="(/api/\d+/padlet_starting_state\?token=[^"]+)"',
                main_response.text
            )
            
            if starting_state_match:
                api_path = starting_state_match.group(1)
                api_url = f"https://padlet.com{api_path}"
                
                self.logger.info(f"Endpoint de starting_state encontrado: {api_path[:50]}...")
                
                # Obtener datos iniciales
                api_headers = headers.copy()
                api_headers['Accept'] = 'application/json'
                api_headers['X-Requested-With'] = 'XMLHttpRequest'
                
                api_response = session.get(api_url, headers=api_headers, timeout=30)
                api_response.raise_for_status()
                
                # Parsear respuesta
                data = api_response.json()
                
                # Crear feed desde los datos
                feed = self._parse_starting_state(data)
                
                if feed and feed.entries:
                    self.logger.info(f"Datos obtenidos via endpoint interno: {len(feed.entries)} posts")
                    return feed
            
            # Si no se encontró el endpoint, intentar con el feed RSS original
            self.logger.info("Endpoint interno no encontrado, intentando feed RSS original")
            feed = feedparser.parse(feed_url)
            return feed
            
        except Exception as e:
            self.logger.warning(f"Error usando endpoint interno: {e}")
            return None
    
    def _parse_starting_state(self, data: Dict) -> feedparser.FeedParserDict:
        """Parsear respuesta del endpoint starting_state"""
        feed = feedparser.FeedParserDict()
        feed.entries = []
        feed.bozo = False
        
        try:
            # Buscar board en los datos
            board = data.get('board', data.get('wall', {}))
            feed.feed = {
                'title': board.get('title', 'Padlet'),
                'description': board.get('description', '')
            }
            
            # Buscar posts/wishes
            wishes = data.get('wishes', data.get('posts', []))
            
            if isinstance(wishes, list):
                for wish in wishes:
                    entry = feedparser.FeedParserDict()
                    entry.title = wish.get('subject', wish.get('title', 'Sin título'))
                    entry.summary = wish.get('body', wish.get('description', ''))
                    entry.author = wish.get('author_name', wish.get('author', {}).get('fullName', 'Anónimo'))
                    entry.published = wish.get('created_at', wish.get('createdAt', ''))
                    entry.link = wish.get('web_url', wish.get('webUrl', {}).get('live', ''))
                    entry.id = str(wish.get('id', ''))
                    
                    feed.entries.append(entry)
            
            self.logger.info(f"Parseados {len(feed.entries)} posts del endpoint interno")
            
        except Exception as e:
            self.logger.error(f"Error parseando starting_state: {e}")
        
        return feed
    
    def _convert_api_to_feed(self, api_data: Dict) -> feedparser.FeedParserDict:
        """Convertir respuesta de API a formato feedparser"""
        feed = feedparser.FeedParserDict()
        feed.entries = []
        feed.bozo = False
        
        # Extraer board info
        board = api_data.get('data', {})
        feed.feed = {
            'title': board.get('attributes', {}).get('title', 'Padlet'),
            'description': board.get('attributes', {}).get('description', '')
        }
        
        # Extraer posts
        included = api_data.get('included', [])
        for item in included:
            if item.get('type') == 'post':
                attrs = item.get('attributes', {})
                content = attrs.get('content', {})
                
                entry = feedparser.FeedParserDict()
                entry.title = content.get('subject', 'Sin título')
                entry.summary = content.get('bodyHtml', content.get('body', ''))
                entry.author = attrs.get('author', {}).get('fullName', 'Anónimo')
                entry.published = attrs.get('createdAt', '')
                entry.link = attrs.get('webUrl', {}).get('live', '')
                entry.id = item.get('id', '')
                
                feed.entries.append(entry)
        
        return feed
    
    def _extract_posts(self, feed: feedparser.FeedParserDict) -> Dict[str, Post]:
        """Extraer posts del feed RSS"""
        posts = {}
        
        for entry in feed.entries:
            # Generar ID único basado en el link
            post_id = hashlib.md5(entry.get('link', '').encode()).hexdigest()
            
            # Obtener contenido para hash
            content = entry.get('summary', '') or entry.get('description', '')
            content_hash = self._calculate_content_hash(content)
            
            post = Post(
                id=post_id,
                title=entry.get('title', 'Sin título'),
                author=entry.get('author', 'Anónimo'),
                published=entry.get('published', ''),
                content_hash=content_hash,
                link=entry.get('link', ''),
                summary=content[:200] + '...' if len(content) > 200 else content
            )
            
            posts[post_id] = post
        
        return posts
    
    def _detect_changes(self, old_posts: Dict[str, Post], new_posts: Dict[str, Post]) -> List[Change]:
        """Detectar cambios entre el estado anterior y el actual"""
        changes = []
        current_time = datetime.now(timezone.utc).isoformat()
        
        # Detectar posts nuevos y modificados
        for post_id, new_post in new_posts.items():
            if post_id not in old_posts:
                # Post nuevo
                changes.append(Change(
                    type='new',
                    post=new_post,
                    timestamp=current_time
                ))
                self.logger.info(f"Nuevo post detectado: {new_post.title}")
            else:
                # Verificar si fue modificado
                old_post = old_posts[post_id]
                if old_post.content_hash != new_post.content_hash:
                    changes.append(Change(
                        type='modified',
                        post=new_post,
                        timestamp=current_time
                    ))
                    self.logger.info(f"Post modificado detectado: {new_post.title}")
        
        # Detectar posts eliminados
        for post_id, old_post in old_posts.items():
            if post_id not in new_posts:
                changes.append(Change(
                    type='deleted',
                    post=old_post,
                    timestamp=current_time
                ))
                self.logger.info(f"Post eliminado detectado: {old_post.title}")
        
        return changes
    
    def _send_notification(self, changes: List[Change]):
        """Enviar notificación sobre los cambios detectados"""
        if not changes:
            return
        
        method = self.config['notification']['method']
        
        # Preparar mensaje
        message = self._format_notification(changes)
        
        try:
            if method == 'console':
                self._send_console_notification(message)
            elif method == 'email':
                self._send_email_notification(message)
            elif method == 'telegram':
                self._send_telegram_notification(message)
            elif method == 'webhook':
                self._send_webhook_notification(changes)
            elif method == 'ntfy':
                self._send_ntfy_notification(message)
            else:
                self.logger.warning(f"Método de notificación no soportado: {method}")
        
        except Exception as e:
            self.logger.error(f"Error enviando notificación: {e}")
    
    def _format_notification(self, changes: List[Change]) -> str:
        """Formatear mensaje de notificación"""
        padlet_name = self.config['padlet']['name']
        
        lines = [
            f"🔔 Actualización detectada en: {padlet_name}",
            f"📅 Fecha: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"📊 Cambios: {len(changes)}",
            ""
        ]
        
        for i, change in enumerate(changes, 1):
            if change.type == 'new':
                emoji = "🆕"
                action = "Nuevo post"
            elif change.type == 'modified':
                emoji = "✏️"
                action = "Post modificado"
            elif change.type == 'deleted':
                emoji = "🗑️"
                action = "Post eliminado"
            else:
                emoji = "❓"
                action = "Cambio desconocido"
            
            lines.append(f"{emoji} {action} {i}:")
            lines.append(f"   Título: {change.post.title}")
            lines.append(f"   Autor: {change.post.author}")
            lines.append(f"   Enlace: {change.post.link}")
            lines.append("")
        
        return "\n".join(lines)
    
    def _send_console_notification(self, message: str):
        """Enviar notificación por consola"""
        print("\n" + "=" * 60)
        print(message)
        print("=" * 60 + "\n")
        self.logger.info("Notificación enviada por consola")
    
    def _send_email_notification(self, message: str):
        """Enviar notificación por email"""
        import smtplib
        from email.mime.text import MIMEText
        from email.mime.multipart import MIMEMultipart
        
        email_config = self.config['notification']['email']
        
        # Crear mensaje
        msg = MIMEMultipart()
        msg['From'] = email_config['sender']
        msg['To'] = email_config['recipient']
        msg['Subject'] = f"Actualización Padlet: {self.config['padlet']['name']}"
        
        msg.attach(MIMEText(message, 'plain'))
        
        # Enviar
        with smtplib.SMTP(email_config['smtp_server'], email_config['smtp_port']) as server:
            server.starttls()
            server.login(email_config['sender'], email_config['password'])
            server.send_message(msg)
        
        self.logger.info(f"Email enviado a {email_config['recipient']}")
    
    def _send_telegram_notification(self, message: str):
        """Enviar notificación por Telegram"""
        telegram_config = self.config['notification']['telegram']
        bot_token = telegram_config['bot_token']
        chat_id = telegram_config['chat_id']
        
        url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        payload = {
            'chat_id': chat_id,
            'text': message,
            'parse_mode': 'HTML'
        }
        
        response = requests.post(url, json=payload, timeout=30)
        response.raise_for_status()
        
        self.logger.info(f"Mensaje enviado a Telegram chat {chat_id}")
    
    def _send_webhook_notification(self, changes: List[Change]):
        """Enviar notificación por webhook"""
        webhook_config = self.config['notification']['webhook']
        
        payload = {
            'padlet_name': self.config['padlet']['name'],
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'changes': [asdict(change) for change in changes]
        }
        
        headers = webhook_config.get('headers', {})
        
        response = requests.post(
            webhook_config['url'],
            json=payload,
            headers=headers,
            timeout=30
        )
        response.raise_for_status()
        
        self.logger.info(f"Webhook enviado a {webhook_config['url']}")
    
    def _send_ntfy_notification(self, message: str):
        """Enviar notificación por NTFY"""
        ntfy_config = self.config['notification']['ntfy']
        topic = ntfy_config['topic']
        server = ntfy_config.get('server', 'https://ntfy.sh')
        
        url = f"{server}/{topic}"
        
        # Enmascarar token en logs
        safe_url = url.split('?token=')[0] if '?token=' in url else url
        
        response = requests.post(
            url,
            data=message.encode('utf-8'),
            headers={
                'Title': f'Padlet: {self.config["padlet"]["name"]}',
                'Priority': 'high',
                'Tags': 'bell,rotation'
            },
            timeout=30
        )
        response.raise_for_status()
        
        self.logger.info(f"Notificación enviada a NTFY topic: {topic}")
    
    def run(self):
        """Ejecutar el monitor"""
        self.logger.info("Iniciando monitor de Padlet")
        self.logger.info(f"URL del feed: {self.config['padlet']['feed_url']}")
        self.logger.info(f"Intervalo de verificación: {self.config['monitor']['interval_seconds']} segundos")
        
        while self.running:
            try:
                # Cargar estado anterior
                state = self._load_state()
                old_posts = {
                    post_id: Post(**post_data)
                    for post_id, post_data in state.get('posts', {}).items()
                }
                
                # Obtener feed actual
                feed = self._fetch_feed()
                
                if feed is None:
                    self.logger.warning("No se pudo obtener el feed, reintentando en el próximo ciclo")
                    self._sleep_with_check(self.config['monitor']['interval_seconds'])
                    continue
                
                # Extraer posts actuales
                new_posts = self._extract_posts(feed)
                
                # Detectar cambios
                changes = self._detect_changes(old_posts, new_posts)
                
                # Enviar notificación si hay cambios
                if changes:
                    self._send_notification(changes)
                else:
                    self.logger.info("No se detectaron cambios")
                
                # Guardar estado actual
                new_state = {
                    'posts': {
                        post_id: asdict(post)
                        for post_id, post in new_posts.items()
                    },
                    'last_check': datetime.now(timezone.utc).isoformat()
                }
                self._save_state(new_state)
                
                # Esperar antes de la próxima verificación
                self._sleep_with_check(self.config['monitor']['interval_seconds'])
                
            except Exception as e:
                self.logger.error(f"Error en el ciclo principal: {e}")
                self._sleep_with_check(60)  # Esperar 1 minuto en caso de error
        
        self.logger.info("Monitor detenido")
    
    def _sleep_with_check(self, seconds: int):
        """Dormir con verificación periódica de señal de apagado"""
        end_time = time.time() + seconds
        while time.time() < end_time and self.running:
            time.sleep(1)


def main():
    """Función principal"""
    import argparse
    import io
    
    # Fix Windows console encoding for Unicode
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
    
    parser = argparse.ArgumentParser(
        description='Monitor de actualizaciones de Padlet',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos de uso:
  python monitor.py                          # Usar configuración por defecto
  python monitor.py --config mi_config.yaml  # Usar configuración personalizada
  python monitor.py --check                  # Verificar una vez y salir
        """
    )
    
    parser.add_argument(
        '--config', '-c',
        default='config.yaml',
        help='Ruta al archivo de configuración (default: config.yaml)'
    )
    
    parser.add_argument(
        '--check',
        action='store_true',
        help='Verificar una vez y salir'
    )
    
    args = parser.parse_args()
    
    try:
        monitor = PadletMonitor(args.config)
        
        if args.check:
            # Verificación única
            feed = monitor._fetch_feed()
            if feed:
                posts = monitor._extract_posts(feed)
                print(f"\n✅ Feed obtenido exitosamente")
                print(f"📊 Total de posts: {len(posts)}")
                
                state = monitor._load_state()
                old_posts = {
                    post_id: Post(**post_data)
                    for post_id, post_data in state.get('posts', {}).items()
                }
                
                changes = monitor._detect_changes(old_posts, posts)
                
                if changes:
                    print(f"🔔 Cambios detectados: {len(changes)}")
                    for change in changes:
                        print(f"  - {change.type}: {change.post.title}")
                else:
                    print("ℹ️  No se detectaron cambios desde la última verificación")
            else:
                print("❌ No se pudo obtener el feed")
                sys.exit(1)
        else:
            # Monitoreo continuo
            monitor.run()
    
    except KeyboardInterrupt:
        print("\n⏹️  Monitor detenido por el usuario")
    except Exception as e:
        print(f"\n❌ Error fatal: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()