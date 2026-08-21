import os
import logging
import asyncio
from datetime import datetime, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, CallbackQueryHandler, ContextTypes
from PIL import Image
from PIL.ExifTags import TAGS, GPSTAGS
import requests
import json
import re
from urllib.parse import urlparse
import socket
import whois
import dns.resolver
import phonenumbers
from phonenumbers import carrier, geocoder, timezone
import shodan
import hashlib
import pycountry
import sqlite3

# ==================== КОНФИГУРАЦИЯ ====================
BOT_TOKEN = "8846382513:AAEdNprh7qkWbTGlbMUNv8fO_7J9kCUBKOo"  # Замени на свой токен
SHODAN_API_KEY = "https://api.shodan.io"
ADMIN_IDS = [8656379025]  # ID админов (замени на свои)
SUPPORT_USERNAME = "@zeropoa"
CHANNEL_USERNAME = "@infobotOsint"  # Канал для подписки
CHANNEL_LINK = "https://t.me/infobotOsint"  # Ссылка на канал

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ==================== БАЗА ДАННЫХ ====================

def init_db():
    """Инициализация базы данных"""
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    # Таблица пользователей
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            subscription_end TEXT,
            is_admin INTEGER DEFAULT 0,
            registration_date TEXT,
            last_activity TEXT,
            is_subscribed INTEGER DEFAULT 0
        )
    ''')
    
    # Таблица логов
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            username TEXT,
            action TEXT,
            timestamp TEXT,
            details TEXT
        )
    ''')
    
    # Таблица для подписок
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            subscription_type TEXT,
            start_date TEXT,
            end_date TEXT,
            status TEXT
        )
    ''')
    
    conn.commit()
    conn.close()

def add_user(user_id, username, first_name, last_name):
    """Добавление или обновление пользователя"""
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        SELECT user_id FROM users WHERE user_id = ?
    ''', (user_id,))
    
    if cursor.fetchone() is None:
        cursor.execute('''
            INSERT INTO users (user_id, username, first_name, last_name, registration_date, last_activity, is_subscribed)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (user_id, username, first_name, last_name, datetime.now().isoformat(), datetime.now().isoformat(), 0))
    else:
        cursor.execute('''
            UPDATE users SET last_activity = ?, username = ?, first_name = ?, last_name = ?
            WHERE user_id = ?
        ''', (datetime.now().isoformat(), username, first_name, last_name, user_id))
    
    conn.commit()
    conn.close()

def update_subscription_status(user_id, status):
    """Обновление статуса подписки на канал"""
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        UPDATE users SET is_subscribed = ?
        WHERE user_id = ?
    ''', (status, user_id))
    
    conn.commit()
    conn.close()

def check_subscription_status(user_id):
    """Проверка статуса подписки на канал"""
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        SELECT is_subscribed FROM users WHERE user_id = ?
    ''', (user_id,))
    
    result = cursor.fetchone()
    conn.close()
    
    return result and result[0] == 1

def add_log(user_id, username, action, details=""):
    """Добавление лога"""
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        INSERT INTO logs (user_id, username, action, timestamp, details)
        VALUES (?, ?, ?, ?, ?)
    ''', (user_id, username, action, datetime.now().isoformat(), details))
    
    conn.commit()
    conn.close()

def get_all_users():
    """Получение всех пользователей"""
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        SELECT user_id, username, first_name, last_name, subscription_end, registration_date, last_activity
        FROM users
        ORDER BY registration_date DESC
    ''')
    
    users = cursor.fetchall()
    conn.close()
    return users

def get_user_stats():
    """Статистика пользователей"""
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    cursor.execute('SELECT COUNT(*) FROM users')
    total_users = cursor.fetchone()[0]
    
    cursor.execute('''
        SELECT COUNT(*) FROM users 
        WHERE subscription_end > datetime('now')
    ''')
    active_subscriptions = cursor.fetchone()[0]
    
    cursor.execute('''
        SELECT COUNT(*) FROM users 
        WHERE datetime(last_activity) > datetime('now', '-7 days')
    ''')
    active_last_week = cursor.fetchone()[0]
    
    cursor.execute('SELECT COUNT(*) FROM users WHERE is_subscribed = 1')
    subscribed = cursor.fetchone()[0]
    
    conn.close()
    
    return {
        'total_users': total_users,
        'active_subscriptions': active_subscriptions,
        'active_last_week': active_last_week,
        'subscribed': subscribed
    }

def get_logs(limit=100):
    """Получение последних логов"""
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        SELECT id, user_id, username, action, timestamp, details
        FROM logs
        ORDER BY timestamp DESC
        LIMIT ?
    ''', (limit,))
    
    logs = cursor.fetchall()
    conn.close()
    return logs

def export_logs_to_txt(days=30):
    """Экспорт логов за последние N дней в txt файл"""
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    cutoff_date = (datetime.now() - timedelta(days=days)).isoformat()
    
    cursor.execute('''
        SELECT id, user_id, username, action, timestamp, details
        FROM logs
        WHERE timestamp > ?
        ORDER BY timestamp DESC
    ''', (cutoff_date,))
    
    logs = cursor.fetchall()
    conn.close()
    
    filename = f"logs_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    
    with open(filename, 'w', encoding='utf-8') as f:
        f.write(f"=== ЛОГИ БОТА ЗА ПОСЛЕДНИЕ {days} ДНЕЙ ===\n")
        f.write(f"Создано: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write("=" * 50 + "\n\n")
        
        for log in logs:
            log_id, user_id, username, action, timestamp, details = log
            f.write(f"[{timestamp}] User: {user_id} (@{username or 'None'})\n")
            f.write(f"Action: {action}\n")
            if details:
                f.write(f"Details: {details}\n")
            f.write("-" * 40 + "\n")
    
    return filename

def give_subscription(user_id, days=30):
    """Выдача подписки пользователю"""
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    end_date = (datetime.now() + timedelta(days=days)).isoformat()
    
    cursor.execute('''
        UPDATE users SET subscription_end = ?
        WHERE user_id = ?
    ''', (end_date, user_id))
    
    cursor.execute('''
        INSERT INTO subscriptions (user_id, subscription_type, start_date, end_date, status)
        VALUES (?, ?, ?, ?, ?)
    ''', (user_id, 'premium', datetime.now().isoformat(), end_date, 'active'))
    
    conn.commit()
    conn.close()

def remove_subscription(user_id):
    """Удаление подписки"""
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        UPDATE users SET subscription_end = NULL
        WHERE user_id = ?
    ''', (user_id,))
    
    conn.commit()
    conn.close()

# ==================== ПРОВЕРКА ПОДПИСКИ НА КАНАЛ ====================

async def check_channel_subscription(user_id, context):
    """Проверка подписки пользователя на канал"""
    try:
        chat_member = await context.bot.get_chat_member(
            chat_id=f"@{CHANNEL_USERNAME.replace('@', '')}",
            user_id=user_id
        )
        
        status = chat_member.status
        if status in ['member', 'administrator', 'creator']:
            return True
        else:
            return False
    except:
        return False

# ==================== ОСНОВНЫЕ ФУНКЦИИ ОСИНТ ====================

def extract_metadata(image_path):
    """Извлекает все метаданные из изображения"""
    try:
        image = Image.open(image_path)
        exifdata = image.getexif()
        metadata = {}
        
        if not exifdata:
            return {"error": "Метаданные отсутствуют"}
        
        for tag_id, value in exifdata.items():
            tag = TAGS.get(tag_id, tag_id)
            if isinstance(value, bytes):
                try:
                    value = value.decode('utf-8', errors='ignore')
                except:
                    value = str(value)
            metadata[tag] = value
        
        gps_info = extract_gps(exifdata)
        if gps_info:
            metadata['GPS'] = gps_info
            
        return metadata
    except Exception as e:
        return {"error": str(e)}

def extract_gps(exif):
    """Извлекает GPS координаты из EXIF"""
    gps = {}
    try:
        for tag_id, value in exif.items():
            tag = TAGS.get(tag_id, tag_id)
            if tag == 'GPSInfo':
                for t in value:
                    sub_tag = GPSTAGS.get(t, t)
                    gps[sub_tag] = value[t]
        
        if gps:
            lat = gps.get('GPSLatitude')
            lon = gps.get('GPSLongitude')
            lat_ref = gps.get('GPSLatitudeRef')
            lon_ref = gps.get('GPSLongitudeRef')
            
            if lat and lon:
                lat_deg = float(lat[0]) + float(lat[1])/60 + float(lat[2])/3600
                lon_deg = float(lon[0]) + float(lon[1])/60 + float(lon[2])/3600
                
                if lat_ref == 'S':
                    lat_deg = -lat_deg
                if lon_ref == 'W':
                    lon_deg = -lon_deg
                    
                return {
                    'latitude': lat_deg,
                    'longitude': lon_deg,
                    'gmaps_link': f"https://www.google.com/maps?q={lat_deg},{lon_deg}"
                }
    except:
        pass
    return None

def get_whois(domain):
    """Получение WHOIS данных"""
    try:
        w = whois.whois(domain)
        return {
            'domain': domain,
            'registrar': w.registrar,
            'creation_date': str(w.creation_date),
            'expiration_date': str(w.expiration_date),
            'name_servers': w.name_servers,
            'org': w.org,
            'country': w.country,
            'emails': w.emails,
        }
    except:
        return {'error': 'Не удалось получить WHOIS'}

def dns_recon(domain):
    """DNS рекон"""
    result = {}
    record_types = ['A', 'AAAA', 'MX', 'NS', 'TXT', 'CNAME', 'SOA']
    
    for record in record_types:
        try:
            answers = dns.resolver.resolve(domain, record)
            result[record] = [str(r) for r in answers]
        except:
            result[record] = ['Нет записей']
    
    return result

def ip_lookup(ip):
    """Информация об IP"""
    try:
        response = requests.get(f'http://ip-api.com/json/{ip}')
        data = response.json()
        return data
    except:
        return {'error': 'Не удалось получить данные'}

def shodan_search(query):
    """Поиск в Shodan"""
    try:
        api = shodan.Shodan(SHODAN_API_KEY)
        results = api.search(query, limit=5)
        return {
            'total': results['total'],
            'matches': [{
                'ip': r['ip_str'],
                'port': r['port'],
                'org': r.get('org', 'N/A'),
                'hostnames': r.get('hostnames', []),
                'data': r.get('data', '')[:200]
            } for r in results['matches']]
        }
    except:
        return {'error': 'Shodan API недоступен'}

def email_breach_search(email):
    """Поиск утечек по email"""
    try:
        response = requests.get(f'https://haveibeenpwned.com/api/v3/breachedaccount/{email}')
        if response.status_code == 200:
            breaches = response.json()
            return {
                'breaches': [b['Name'] for b in breaches],
                'count': len(breaches)
            }
        elif response.status_code == 404:
            return {'breaches': [], 'count': 0}
        else:
            return {'error': 'Ошибка API'}
    except:
        return {'error': 'Не удалось проверить'}

def url_analysis(url):
    """Анализ URL"""
    parsed = urlparse(url)
    return {
        'scheme': parsed.scheme,
        'netloc': parsed.netloc,
        'path': parsed.path,
        'params': parsed.params,
        'query': parsed.query,
        'fragment': parsed.fragment,
        'is_secure': parsed.scheme == 'https',
        'domain': parsed.netloc.split(':')[0]
    }

def ssl_check(domain):
    """Проверка SSL сертификата"""
    try:
        import ssl
        import socket
        
        context = ssl.create_default_context()
        with socket.create_connection((domain, 443), timeout=5) as sock:
            with context.wrap_socket(sock, server_hostname=domain) as ssock:
                cert = ssock.getpeercert()
                
        return {
            'subject': cert.get('subject', 'N/A'),
            'issuer': cert.get('issuer', 'N/A'),
            'expiry': cert.get('notAfter', 'N/A'),
            'issued': cert.get('notBefore', 'N/A'),
            'alt_names': cert.get('subjectAltName', 'N/A')
        }
    except:
        return {'error': 'SSL сертификат не найден'}

def port_scan(host, ports=None):
    """Сканирование портов"""
    if ports is None:
        ports = [21, 22, 23, 25, 53, 80, 110, 135, 139, 143, 443, 445, 993, 995, 1723, 3306, 3389, 5900, 8080, 8443]
    
    open_ports = []
    for port in ports:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(1)
        result = sock.connect_ex((host, port))
        if result == 0:
            open_ports.append(port)
        sock.close()
    
    return open_ports

def subdomain_scan(domain):
    """Поиск поддоменов"""
    subdomains = ['www', 'mail', 'ftp', 'localhost', 'webmail', 'smtp', 'pop', 'ns1', 'webdisk', 'ns2',
                  'cpanel', 'whm', 'autodiscover', 'autoconfig', 'm', 'imap', 'test', 'ns', 'blog', 'pop3',
                  'dev', 'www2', 'admin', 'forum', 'news', 'vpn', 'ns3', 'mail2', 'new', 'mysql', 'old',
                  'lists', 'support', 'mobile', 'mx', 'static', 'docs', 'beta', 'shop', 'sql', 'secure',
                  'demo', 'cp', 'calendar', 'wiki', 'web', 'media', 'email', 'images', 'img', 'download']
    
    found = []
    for sub in subdomains:
        try:
            target = f"{sub}.{domain}"
            socket.gethostbyname(target)
            found.append(target)
        except:
            pass
    
    return found

def geo_search_by_image(image_path):
    """Поиск геолокации по фото"""
    metadata = extract_metadata(image_path)
    
    if 'GPS' in metadata and metadata['GPS']:
        gps = metadata['GPS']
        return {
            'found': True,
            'latitude': gps['latitude'],
            'longitude': gps['longitude'],
            'map_link': gps['gmaps_link'],
            'method': 'Извлечено из EXIF'
        }
    else:
        return {
            'found': False,
            'message': 'GPS координаты не найдены в метаданных'
        }

# ==================== TELEGRAM БОТ ====================

# Клавиатуры
def subscription_menu():
    """Меню для подписки на канал"""
    keyboard = [
        [InlineKeyboardButton("📢 Подписаться на канал", url=CHANNEL_LINK)],
        [InlineKeyboardButton("✅ Проверить подписку", callback_data='check_subscription')],
    ]
    return InlineKeyboardMarkup(keyboard)

def main_menu():
    """Главное меню бота"""
    keyboard = [
        [InlineKeyboardButton("📸 Метаданные фото", callback_data='metadata')],
        [InlineKeyboardButton("📍 Geo-поиск по фото", callback_data='geosearch')],
        [InlineKeyboardButton("🛠️ OSINT Инструменты", callback_data='osint_tools')],
        [InlineKeyboardButton("ℹ️ Информация о боте", callback_data='info')],
        [InlineKeyboardButton("🆘 Поддержка", callback_data='support')],
    ]
    return InlineKeyboardMarkup(keyboard)

def osint_menu():
    """Меню OSINT инструментов"""
    keyboard = [
        [InlineKeyboardButton("🌐 WHOIS домена", callback_data='whois')],
        [InlineKeyboardButton("🔍 DNS разведка", callback_data='dns')],
        [InlineKeyboardButton("🖥️ IP информация", callback_data='ip')],
        [InlineKeyboardButton("🔎 Shodan поиск", callback_data='shodan')],
        [InlineKeyboardButton("📧 Проверка email", callback_data='email')],
        [InlineKeyboardButton("🔗 Анализ URL", callback_data='url')],
        [InlineKeyboardButton("🔒 SSL проверка", callback_data='ssl')],
        [InlineKeyboardButton("📡 Сканирование портов", callback_data='portscan')],
        [InlineKeyboardButton("🌐 Поиск поддоменов", callback_data='subdomain')],
        [InlineKeyboardButton("🔙 Назад в меню", callback_data='back_to_main')],
    ]
    return InlineKeyboardMarkup(keyboard)

def admin_menu():
    """Меню админ-панели"""
    keyboard = [
        [InlineKeyboardButton("📊 Статистика", callback_data='admin_stats')],
        [InlineKeyboardButton("👥 Все пользователи", callback_data='admin_users')],
        [InlineKeyboardButton("📋 Логи пользователей", callback_data='admin_logs')],
        [InlineKeyboardButton("📥 Экспорт логов (txt)", callback_data='admin_export_logs')],
        [InlineKeyboardButton("📤 Выдать подписку", callback_data='admin_give_sub')],
        [InlineKeyboardButton("🚫 Забрать подписку", callback_data='admin_remove_sub')],
        [InlineKeyboardButton("📨 Рассылка", callback_data='admin_broadcast')],
        [InlineKeyboardButton("🔙 В главное меню", callback_data='back_to_main')],
    ]
    return InlineKeyboardMarkup(keyboard)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /start"""
    user = update.effective_user
    
    # Добавляем пользователя в БД
    add_user(user.id, user.username, user.first_name, user.last_name)
    add_log(user.id, user.username, "start", "Запустил бота")
    
    # Проверяем подписку на канал
    is_subscribed = await check_channel_subscription(user.id, context)
    
    if is_subscribed:
        # Если подписан - сразу показываем меню
        update_subscription_status(user.id, 1)
        await show_main_menu(update)
    else:
        # Если не подписан - показываем приглашение
        await show_subscription_required(update)

async def show_subscription_required(update: Update):
    """Показывает сообщение о необходимости подписки"""
    text = (
        "🔒 **Для использования бота необходимо подписаться на наш канал!**\n\n"
        "📢 **Канал:** @infobotOsint\n"
        "На канале выходят полезные материалы по OSINT, обновления бота и многое другое.\n\n"
        "👇 **Нажми на кнопку ниже, чтобы подписаться**\n"
        "После подписки нажми «✅ Проверить подписку»"
    )
    
    await update.message.reply_text(
        text,
        parse_mode='Markdown',
        reply_markup=subscription_menu()
    )

async def show_main_menu(update: Update):
    """Показывает главное меню"""
    text = (
        "🕵️ **OSINT Бот для разведки**\n\n"
        "Я помогу тебе собрать информацию:\n"
        "📸 Извлечь метаданные из фото\n"
        "📍 Найти геолокацию\n"
        "🛠️ Использовать OSINT инструменты\n\n"
        "Выбери нужную функцию:"
    )
    
    if update.callback_query:
        await update.callback_query.edit_message_text(
            text,
            parse_mode='Markdown',
            reply_markup=main_menu()
        )
    else:
        await update.message.reply_text(
            text,
            parse_mode='Markdown',
            reply_markup=main_menu()
        )

async def check_subscription(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Проверка подписки после нажатия кнопки"""
    query = update.callback_query
    await query.answer()
    
    user = query.from_user
    
    # Проверяем подписку
    is_subscribed = await check_channel_subscription(user.id, context)
    
    if is_subscribed:
        # Обновляем статус в БД
        update_subscription_status(user.id, 1)
        add_log(user.id, user.username, "subscribe", "Подписался на канал")
        
        # Показываем меню
        await show_main_menu(update)
    else:
        # Если не подписан - показываем сообщение
        await query.edit_message_text(
            "❌ **Вы еще не подписались на канал!**\n\n"
            "Пожалуйста, подпишитесь на @infobotOsint и нажмите «✅ Проверить подписку»",
            parse_mode='Markdown',
            reply_markup=subscription_menu()
        )

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик кнопок"""
    query = update.callback_query
    await query.answer()
    
    user = query.from_user
    action = query.data
    
    # Проверяем подписку для всех действий, кроме проверки подписки
    if action != 'check_subscription':
        is_subscribed = await check_channel_subscription(user.id, context)
        if not is_subscribed:
            await query.edit_message_text(
                "❌ **Для использования бота необходимо подписаться на канал!**\n\n"
                "Подпишись на @infobotOsint и нажми «✅ Проверить подписку»",
                parse_mode='Markdown',
                reply_markup=subscription_menu()
            )
            return
    
    context.user_data['action'] = action
    add_log(user.id, user.username, f"button_{action}", f"Нажал кнопку {action}")
    
    # Проверка подписки
    if action == 'check_subscription':
        await check_subscription(update, context)
        return
    
    # OSINT инструменты
    if action == 'osint_tools':
        await query.edit_message_text(
            "🛠️ **OSINT Инструменты**\n\n"
            "Выбери нужный инструмент:",
            parse_mode='Markdown',
            reply_markup=osint_menu()
        )
        return
    
    if action == 'back_to_main':
        await query.edit_message_text(
            "🕵️ Главное меню:",
            reply_markup=main_menu()
        )
        context.user_data['action'] = None
        return
    
    if action == 'support':
        await query.edit_message_text(
            f"🆘 **Поддержка**\n\n"
            f"По всем вопросам обращайся:\n"
            f"{SUPPORT_USERNAME}\n\n"
            f"Также ты можешь написать в поддержку бота:",
            parse_mode='Markdown',
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📩 Написать поддержку", url=f"https://t.me/{SUPPORT_USERNAME.replace('@', '')}")],
                [InlineKeyboardButton("🔙 Назад", callback_data='back_to_main')]
            ])
        )
        return
    
    if action == 'info':
        await query.edit_message_text(
            "ℹ️ **Информация о боте**\n\n"
            "🤖 **OSINT Разведчик v2.0**\n\n"
            "📌 **Что умеет бот:**\n"
            "• Извлекать метаданные из фото (EXIF, GPS)\n"
            "• Находить геолокацию по фото\n"
            "• Проверять WHOIS доменов\n"
            "• Делать DNS разведку\n"
            "• Получать информацию об IP\n"
            "• Искать в Shodan\n"
            "• Проверять email на утечки\n"
            "• Анализировать URL\n"
            "• Проверять SSL сертификаты\n"
            "• Сканировать порты\n"
            "• Искать поддомены\n\n"
            "👨‍💻 **Разработчик:** @zeropoa\n"
            "📅 **Дата создания:** 2024\n"
            "🔒 **Бот использует:** Python, Telegram API, OSINT инструменты\n\n"
            "📢 **Наш канал:** @infobotOsint",
            parse_mode='Markdown',
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Назад", callback_data='back_to_main')]
            ])
        )
        return
    
    # Админ-панель
    if action == 'admin_panel':
        if user.id not in ADMIN_IDS:
            await query.edit_message_text("⛔ У вас нет доступа к админ-панели")
            return
        
        stats = get_user_stats()
        text = "🔐 **Админ-панель**\n\n"
        text += f"📊 **Статистика:**\n"
        text += f"• Всего пользователей: {stats['total_users']}\n"
        text += f"• Активных подписок: {stats['active_subscriptions']}\n"
        text += f"• Активны за 7 дней: {stats['active_last_week']}\n"
        text += f"• Подписаны на канал: {stats['subscribed']}\n\n"
        text += "Выбери действие:"
        
        await query.edit_message_text(
            text,
            parse_mode='Markdown',
            reply_markup=admin_menu()
        )
        return
    
    # Другие действия
    messages = {
        'metadata': "📸 Отправь фото для извлечения метаданных",
        'geosearch': "📍 Отправь фото для поиска геолокации",
        'whois': "🌐 Введи домен (пример: example.com)",
        'dns': "🔍 Введи домен для DNS разведки",
        'ip': "🖥️ Введи IP адрес",
        'shodan': "🔎 Введи поисковый запрос для Shodan",
        'email': "📧 Введи email для проверки утечек",
        'url': "🔗 Введи URL для анализа",
        'ssl': "🔒 Введи домен для проверки SSL",
        'portscan': "📡 Введи IP или домен для сканирования портов",
        'subdomain': "🌐 Введи домен для поиска поддоменов"
    }
    
    if action in messages:
        await query.edit_message_text(
            messages[action],
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Назад в OSINT", callback_data='osint_tools')]
            ])
        )

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик сообщений"""
    user = update.effective_user
    action = context.user_data.get('action')
    
    # Проверяем подписку для всех действий
    is_subscribed = await check_channel_subscription(user.id, context)
    if not is_subscribed and action not in ['check_subscription', 'start']:
        await update.message.reply_text(
            "❌ **Для использования бота необходимо подписаться на канал!**\n\n"
            "Подпишись на @infobotOsint и нажми «✅ Проверить подписку»",
            parse_mode='Markdown',
            reply_markup=subscription_menu()
        )
        return
    
    if not action:
        await update.message.reply_text("Сначала выбери функцию в меню", reply_markup=main_menu())
        return
    
    add_log(user.id, user.username, f"action_{action}", f"Выполнил действие {action}")
    
    # Обработка фото
    if action in ['metadata', 'geosearch']:
        if not update.message.photo:
            await update.message.reply_text("Отправь фото!")
            return
        
        photo_file = await update.message.photo[-1].get_file()
        file_path = f"temp_{user.id}.jpg"
        await photo_file.download_to_drive(file_path)
        
        if action == 'metadata':
            metadata = extract_metadata(file_path)
            if 'error' in metadata:
                await update.message.reply_text(f"❌ {metadata['error']}")
            else:
                text = "📸 **Метаданные фото:**\n\n"
                for key, value in metadata.items():
                    if key != 'GPS':
                        text += f"**{key}:** {value}\n"
                
                if 'GPS' in metadata and metadata['GPS']:
                    gps = metadata['GPS']
                    text += f"\n📍 **GPS координаты:**\n"
                    text += f"Широта: {gps['latitude']}\n"
                    text += f"Долгота: {gps['longitude']}\n"
                    text += f"[Открыть на карте]({gps['gmaps_link']})"
                
                await update.message.reply_text(text, parse_mode='Markdown')
        
        elif action == 'geosearch':
            result = geo_search_by_image(file_path)
            if result['found']:
                await update.message.reply_text(
                    f"📍 **Геолокация найдена!**\n\n"
                    f"Широта: {result['latitude']}\n"
                    f"Долгота: {result['longitude']}\n"
                    f"[Открыть на карте]({result['map_link']})",
                    parse_mode='Markdown'
                )
            else:
                await update.message.reply_text(
                    f"❌ {result['message']}\n\n"
                    "Попробуй другой метод или фото с геотегами"
                )
        
        os.remove(file_path)
        return
    
    # Обработка текста
    text_input = update.message.text.strip()
    if not text_input:
        await update.message.reply_text("Введи данные!")
        return
    
    # Освобождаем действие после выполнения
    context.user_data['action'] = None
    
    # OSINT функции
    if action == 'whois':
        result = get_whois(text_input)
        if 'error' in result:
            await update.message.reply_text(f"❌ {result['error']}")
        else:
            text = f"🌐 **WHOIS {text_input}**\n\n"
            text += f"Регистратор: {result.get('registrar', 'N/A')}\n"
            text += f"Создан: {result.get('creation_date', 'N/A')}\n"
            text += f"Истекает: {result.get('expiration_date', 'N/A')}\n"
            text += f"Организация: {result.get('org', 'N/A')}\n"
            text += f"Страна: {result.get('country', 'N/A')}\n"
            text += f"NS серверы: {', '.join(result.get('name_servers', ['N/A']))}"
            await update.message.reply_text(text)
    
    elif action == 'dns':
        result = dns_recon(text_input)
        text = f"🔍 **DNS записи для {text_input}**\n\n"
        for record, values in result.items():
            text += f"**{record}:** {', '.join(values)}\n"
        await update.message.reply_text(text[:4000])
    
    elif action == 'ip':
        result = ip_lookup(text_input)
        if 'error' in result:
            await update.message.reply_text(f"❌ {result['error']}")
        else:
            text = f"🖥️ **IP информация {text_input}**\n\n"
            text += f"Страна: {result.get('country', 'N/A')}\n"
            text += f"Регион: {result.get('regionName', 'N/A')}\n"
            text += f"Город: {result.get('city', 'N/A')}\n"
            text += f"Провайдер: {result.get('isp', 'N/A')}\n"
            text += f"Организация: {result.get('org', 'N/A')}\n"
            text += f"Координаты: {result.get('lat', 'N/A')}, {result.get('lon', 'N/A')}"
            await update.message.reply_text(text)
    
    elif action == 'shodan':
        result = shodan_search(text_input)
        if 'error' in result:
            await update.message.reply_text(f"❌ {result['error']}")
        else:
            text = f"🔎 **Shodan результаты: {text_input}**\n"
            text += f"Найдено: {result['total']}\n\n"
            for i, match in enumerate(result['matches'][:3], 1):
                text += f"{i}. IP: {match['ip']}:{match['port']}\n"
                text += f"   Орг: {match['org']}\n"
                if match['hostnames']:
                    text += f"   Хосты: {', '.join(match['hostnames'])}\n"
                text += f"   Данные: {match['data']}\n\n"
            await update.message.reply_text(text[:4000])
    
    elif action == 'email':
        if '@' not in text_input:
            await update.message.reply_text("Введи корректный email!")
            return
        
        result = email_breach_search(text_input)
        if 'error' in result:
            await update.message.reply_text(f"❌ {result['error']}")
        else:
            text = f"📧 **Проверка email: {text_input}**\n\n"
            if result['count'] > 0:
                text += f"⚠️ Найден в {result['count']} утечках:\n"
                for breach in result['breaches']:
                    text += f"- {breach}\n"
            else:
                text += "✅ Не найден в известных утечках"
            await update.message.reply_text(text)
    
    elif action == 'url':
        result = url_analysis(text_input)
        text = f"🔗 **Анализ URL**\n\n"
        text += f"Протокол: {result['scheme']}\n"
        text += f"Домен: {result['domain']}\n"
        text += f"Путь: {result['path'] or '/'}\n"
        text += f"Параметры: {result['query'] or 'Нет'}\n"
        text += f"Безопасный: {'✅ Да' if result['is_secure'] else '❌ Нет'}"
        await update.message.reply_text(text)
    
    elif action == 'ssl':
        result = ssl_check(text_input)
        if 'error' in result:
            await update.message.reply_text(f"❌ {result['error']}")
        else:
            text = f"🔒 **SSL сертификат для {text_input}**\n\n"
            text += f"Издатель: {result['issuer']}\n"
            text += f"Выдан: {result['issued']}\n"
            text += f"Истекает: {result['expiry']}\n"
            text += f"Альтернативные имена: {result['alt_names']}"
            await update.message.reply_text(text)
    
    elif action == 'portscan':
        await update.message.reply_text("📡 Сканирование портов... Это может занять минуту")
        open_ports = port_scan(text_input)
        if open_ports:
            text = f"📡 **Открытые порты для {text_input}**\n\n"
            for port in open_ports:
                text += f"✅ Порт {port} открыт\n"
            await update.message.reply_text(text)
        else:
            await update.message.reply_text("❌ Открытых портов не найдено")
    
    elif action == 'subdomain':
        await update.message.reply_text("🌐 Поиск поддоменов... Это может занять время")
        found = subdomain_scan(text_input)
        if found:
            text = f"🌐 **Найденные поддомены для {text_input}**\n\n"
            for sub in found:
                text += f"✅ {sub}\n"
            await update.message.reply_text(text)
        else:
            await update.message.reply_text("❌ Поддомены не найдены")
    
    # Возврат в меню
    await update.message.reply_text("Выбери следующую функцию:", reply_markup=main_menu())

# ==================== АДМИН КОМАНДЫ ====================

async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /admin для входа в админ-панель"""
    user = update.effective_user
    
    if user.id not in ADMIN_IDS:
        # Не показываем ничего обычным пользователям
        return
    
    stats = get_user_stats()
    text = "🔐 **Админ-панель**\n\n"
    text += f"📊 **Статистика:**\n"
    text += f"• Всего пользователей: {stats['total_users']}\n"
    text += f"• Активных подписок: {stats['active_subscriptions']}\n"
    text += f"• Активны за 7 дней: {stats['active_last_week']}\n"
    text += f"• Подписаны на канал: {stats['subscribed']}\n\n"
    text += "Выбери действие:"
    
    await update.message.reply_text(
        text,
        parse_mode='Markdown',
        reply_markup=admin_menu()
    )

async def admin_button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка кнопок админ-панели"""
    query = update.callback_query
    await query.answer()
    
    user = query.from_user
    action = query.data
    
    if user.id not in ADMIN_IDS:
        await query.edit_message_text("⛔ У вас нет доступа")
        return
    
    add_log(user.id, user.username, f"admin_{action}", f"Админ действие {action}")
    
    if action == 'admin_stats':
        stats = get_user_stats()
        text = "📊 **Статистика бота**\n\n"
        text += f"👥 Всего пользователей: {stats['total_users']}\n"
        text += f"✅ Активных подписок: {stats['active_subscriptions']}\n"
        text += f"📈 Активны за 7 дней: {stats['active_last_week']}\n"
        text += f"📢 Подписаны на канал: {stats['subscribed']}\n"
        text += f"📅 Дата: {datetime.now().strftime('%Y-%m-%d %H:%M')}"
        
        await query.edit_message_text(
            text,
            parse_mode='Markdown',
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Назад в админ-панель", callback_data='admin_panel')]
            ])
        )
        return
    
    if action == 'admin_users':
        users = get_all_users()
        text = "👥 **Список пользователей**\n\n"
        
        for i, user_data in enumerate(users[:10], 1):
            user_id, username, first_name, last_name, sub_end, reg_date, last_act = user_data
            status = "🔴"
            if sub_end and datetime.fromisoformat(sub_end) > datetime.now():
                status = "🟢"
            
            text += f"{i}. {status} ID: {user_id}\n"
            text += f"   Имя: {first_name or 'Не указано'}\n"
            if username:
                text += f"   @{username}\n"
            text += f"   Регистрация: {reg_date[:10]}\n\n"
        
        if len(users) > 10:
            text += f"И еще {len(users) - 10} пользователей...\n"
        
        await query.edit_message_text(
            text[:4000],
            parse_mode='Markdown',
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Назад в админ-панель", callback_data='admin_panel')]
            ])
        )
        return
    
    if action == 'admin_logs':
        logs = get_logs(20)
        text = "📋 **Последние логи**\n\n"
        
        for log in logs[:10]:
            log_id, user_id, username, action_log, timestamp, details = log
            text += f"[{timestamp[11:16]}] {username or user_id}: {action_log}\n"
            if details:
                text += f"   {details}\n"
            text += "\n"
        
        await query.edit_message_text(
            text[:4000],
            parse_mode='Markdown',
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📥 Экспортировать логи в TXT", callback_data='admin_export_logs')],
                [InlineKeyboardButton("🔙 Назад в админ-панель", callback_data='admin_panel')]
            ])
        )
        return
    
    if action == 'admin_export_logs':
        await query.edit_message_text("📥 Экспортирую логи за последние 30 дней...")
        filename = export_logs_to_txt(30)
        
        with open(filename, 'rb') as f:
            await context.bot.send_document(
                chat_id=user.id,
                document=f,
                filename=filename,
                caption=f"📋 Логи за последние 30 дней\nСоздано: {datetime.now().strftime('%Y-%m-%d %H:%M')}"
            )
        
        os.remove(filename)
        
        await query.edit_message_text(
            "✅ Логи экспортированы!",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Назад в админ-панель", callback_data='admin_panel')]
            ])
        )
        return
    
    if action == 'admin_give_sub':
        await query.edit_message_text(
            "📤 **Выдача подписки**\n\n"
            "Отправь команду:\n"
            "/give_sub user_id [days]\n\n"
            "Пример: /give_sub 123456789 30\n"
            "Если не указать дни, будет выдано 30 дней",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Назад в админ-панель", callback_data='admin_panel')]
            ])
        )
        context.user_data['action'] = 'admin_give_sub'
        return
    
    if action == 'admin_remove_sub':
        await query.edit_message_text(
            "🚫 **Удаление подписки**\n\n"
            "Отправь ID пользователя:\n"
            "Пример: 123456789",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Назад в админ-панель", callback_data='admin_panel')]
            ])
        )
        context.user_data['action'] = 'admin_remove_sub'
        return
    
    if action == 'admin_broadcast':
        await query.edit_message_text(
            "📨 **Рассылка**\n\n"
            "Отправь сообщение для рассылки всем пользователям:",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Назад в админ-панель", callback_data='admin_panel')]
            ])
        )
        context.user_data['action'] = 'admin_broadcast'
        return
    
    # Если админ нажал на кнопку выдачи подписки в меню
    if action.startswith('give_sub_to_'):
        target_id = int(action.split('_')[3])
        give_subscription(target_id, 30)
        
        await query.edit_message_text(
            f"✅ Подписка выдана пользователю {target_id} на 30 дней",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 Назад в админ-панель", callback_data='admin_panel')]
            ])
        )
        
        # Уведомление пользователя
        try:
            await context.bot.send_message(
                target_id,
                "🎉 Вам выдана подписка на 30 дней!\n"
                "Теперь вам доступны все функции бота."
            )
        except:
            pass
        return

# ==================== ЗАПУСК БОТА ====================

def main():
    # Инициализация БД
    init_db()
    
    # Добавляем админов в БД
    for admin_id in ADMIN_IDS:
        try:
            add_user(admin_id, "admin", "Admin", "Bot")
        except:
            pass
    
    # Создаем приложение
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Регистрируем обработчики
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", admin_command))
    
    # Обработчики кнопок
    application.add_handler(CallbackQueryHandler(button_handler, pattern='^(metadata|geosearch|osint_tools|whois|dns|ip|shodan|email|url|ssl|portscan|subdomain|support|info|back_to_main|check_subscription)$'))
    application.add_handler(CallbackQueryHandler(admin_button_handler, pattern='^admin_'))
    application.add_handler(CallbackQueryHandler(admin_button_handler, pattern='^give_sub_to_'))
    
    # Обработчики сообщений
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    application.add_handler(MessageHandler(filters.PHOTO, handle_message))
    
    # Запускаем
    print("🤖 Бот запущен! Нажми Ctrl+C для остановки.")
    print(f"👑 Админы: {ADMIN_IDS}")
    print(f"📢 Канал: {CHANNEL_USERNAME}")
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == '__main__':
    main()