import discord
from discord.ext import commands
import sqlite3
import asyncio
from datetime import datetime
from config import config
import json

# Настройка интентов (permissions)
intents = discord.Intents.default()
intents.presences = True  # Для отслеживания статусов
intents.members = True    # Для получения информации о пользователях
intents.message_content = True  # Для чтения команд

class StatusTrackerBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix=config.get("prefix"), intents=intents)
        self.config = config
        self.db_connection = None
        self.notification_channel = None
        self.user_status_cache = {}  # Кэш предыдущих статусов
        
    async def setup_hook(self):
        # Инициализация базы данных
        self.init_database()
        # Загрузка сохраненных пользователей из базы данных
        await self.load_tracked_users()
        print(f"Бот {self.user} запущен!")
        print(f"Отслеживается пользователей: {len(self.tracked_users)}")
        
    def init_database(self):
        """Инициализация базы данных SQLite"""
        self.db_connection = sqlite3.connect('status_tracker.db')
        cursor = self.db_connection.cursor()
        
        # Создание таблицы для отслеживаемых пользователей
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS tracked_users (
                user_id INTEGER PRIMARY KEY,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_notified TIMESTAMP
            )
        ''')
        
        # Создание таблицы для логов
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS status_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                status TEXT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES tracked_users (user_id)
            )
        ''')
        
        self.db_connection.commit()
        
    async def load_tracked_users(self):
        """Загрузка отслеживаемых пользователей из базы данных"""
        cursor = self.db_connection.cursor()
        cursor.execute("SELECT user_id FROM tracked_users")
        rows = cursor.fetchall()
        self.tracked_users = {row[0] for row in rows}
        
    def add_tracked_user(self, user_id):
        """Добавление пользователя в базу данных"""
        cursor = self.db_connection.cursor()
        try:
            cursor.execute(
                "INSERT OR IGNORE INTO tracked_users (user_id) VALUES (?)",
                (user_id,)
            )
            self.db_connection.commit()
            self.tracked_users.add(user_id)
            return True
        except sqlite3.Error as e:
            print(f"Ошибка при добавлении пользователя: {e}")
            return False
            
    def remove_tracked_user(self, user_id):
        """Удаление пользователя из базы данных"""
        cursor = self.db_connection.cursor()
        try:
            cursor.execute(
                "DELETE FROM tracked_users WHERE user_id = ?",
                (user_id,)
            )
            self.db_connection.commit()
            self.tracked_users.discard(user_id)
            return True
        except sqlite3.Error as e:
            print(f"Ошибка при удалении пользователя: {e}")
            return False
    
    def log_status_change(self, user_id, status):
        """Логирование изменения статуса"""
        cursor = self.db_connection.cursor()
        cursor.execute(
            "INSERT INTO status_logs (user_id, status) VALUES (?, ?)",
            (user_id, status)
        )
        self.db_connection.commit()

# Создаем экземпляр бота
bot = StatusTrackerBot()

@bot.event
async def on_ready():
    """Событие при запуске бота"""
    print(f'Бот {bot.user} успешно подключился к Discord!')
    
    # Получаем канал для уведомлений
    channel_id = bot.config.get("channel_id")
    if channel_id:
        bot.notification_channel = bot.get_channel(channel_id)
        if bot.notification_channel:
            print(f"Канал для уведомлений: {bot.notification_channel.name}")
        else:
            print(f"Канал с ID {channel_id} не найден!")
    
    # Инициализируем кэш статусов для отслеживаемых пользователей
    for guild in bot.guilds:
        for user_id in bot.tracked_users:
            member = guild.get_member(user_id)
            if member:
                bot.user_status_cache[user_id] = {
                    'status': str(member.status),
                    'is_online': member.status != discord.Status.offline,
                    'is_invisible': member.status == discord.Status.invisible
                }

@bot.event
async def on_presence_update(before, after):
    """Отслеживание изменения статуса пользователя"""
    # Проверяем, отслеживается ли пользователь
    if after.id not in bot.tracked_users:
        return
    
    # Получаем предыдущий статус из кэша
    previous_status = bot.user_status_cache.get(after.id, {})
    
    # Проверяем изменения
    status_changed = False
    online_status_changed = False
    
    # Проверка изменения статуса (online, idle, dnd, offline, invisible)
    current_status = str(after.status)
    previous_status_str = previous_status.get('status', '')
    
    # Проверка изменения невидимки
    was_invisible = previous_status.get('is_invisible', False)
    is_invisible_now = after.status == discord.Status.invisible
    
    # Проверка изменения онлайн статуса (в сети/не в сети)
    was_online = previous_status.get('is_online', False)
    is_online_now = after.status != discord.Status.offline
    
    # Определяем, было ли значимое изменение
    if current_status != previous_status_str:
        status_changed = True
    
    # Изменился ли онлайн статус (был оффлайн, стал онлайн или наоборот)
    if was_online != is_online_now:
        online_status_changed = True
    
    # Обновляем кэш
    bot.user_status_cache[after.id] = {
        'status': current_status,
        'is_online': is_online_now,
        'is_invisible': is_invisible_now
    }
    
    # Если есть канал для уведомлений и произошло изменение
    if bot.notification_channel and (online_status_changed or status_changed):
        await send_notification(before, after, is_online_now, was_online, is_invisible_now)

async def send_notification(before, after, is_online_now, was_online, is_invisible_now):
    """Отправка уведомления об изменении статуса"""
    try:
        # Формируем сообщение
        if is_online_now and not was_online:
            # Пользователь зашел в сеть
            if is_invisible_now:
                message = f"👁️ {after.mention} зашел в сеть (невидимка)"
            else:
                message = f"✅ {after.mention} зашел в сеть"
        elif not is_online_now and was_online:
            # Пользователь вышел из сети
            message = f"❌ {after.mention} вышел из сети"
        elif is_invisible_now and not after.status == discord.Status.invisible:
            # Пользователь стал невидимкой
            message = f"👻 {after.mention} перешел в невидимку"
        elif not is_invisible_now and before.status == discord.Status.invisible:
            # Пользователь вышел из невидимки
            message = f"🎭 {after.mention} вышел из невидимки"
        else:
            # Другие изменения статуса (idle, dnd)
            status_emojis = {
                'idle': '🌙',
                'dnd': '⛔',
                'online': '✅',
                'offline': '❌'
            }
            emoji = status_emojis.get(str(after.status), '🔹')
            status_names = {
                'idle': 'Не активен',
                'dnd': 'Не беспокоить',
                'online': 'В сети',
                'offline': 'Не в сети'
            }
            status_name = status_names.get(str(after.status), str(after.status))
            message = f"{emoji} {after.mention} изменил статус на: {status_name}"
        
        # Добавляем время
        current_time = datetime.now().strftime("%H:%M:%S")
        message += f" | {current_time}"
        
        # Отправляем сообщение
        await bot.notification_channel.send(message)
        
        # Логируем изменение
        bot.log_status_change(after.id, message)
        
    except Exception as e:
        print(f"Ошибка при отправке уведомления: {e}")

# Команды бота
@bot.command(name="adduser", aliases=["add", "track"])
async def add_user(ctx, user: discord.User = None):
    """Добавить пользователя для отслеживания"""
    if not user:
        await ctx.send("Пожалуйста, укажите пользователя: `!adduser @username`")
        return
    
    if user.id in bot.tracked_users:
        await ctx.send(f"Пользователь {user.mention} уже отслеживается!")
        return
    
    if bot.add_tracked_user(user.id):
        await ctx.send(f"✅ Пользователь {user.mention} добавлен для отслеживания!")
    else:
        await ctx.send("❌ Произошла ошибка при добавлении пользователя!")

@bot.command(name="removeuser", aliases=["remove", "untrack"])
async def remove_user(ctx, user: discord.User = None):
    """Удалить пользователя из отслеживания"""
    if not user:
        await ctx.send("Пожалуйста, укажите пользователя: `!removeuser @username`")
        return
    
    if user.id not in bot.tracked_users:
        await ctx.send(f"Пользователь {user.mention} не отслеживается!")
        return
    
    if bot.remove_tracked_user(user.id):
        await ctx.send(f"✅ Пользователь {user.mention} удален из отслеживания!")
    else:
        await ctx.send("❌ Произошла ошибка при удалении пользователя!")

@bot.command(name="listusers", aliases=["list", "tracked"])
async def list_users(ctx):
    """Показать список отслеживаемых пользователей"""
    if not bot.tracked_users:
        await ctx.send("Список отслеживаемых пользователей пуст!")
        return
    
    embed = discord.Embed(
        title="📋 Отслеживаемые пользователи",
        color=discord.Color.blue()
    )
    
    users_list = []
    for user_id in bot.tracked_users:
        user = bot.get_user(user_id)
        if user:
            users_list.append(f"{user.mention} (`{user_id}`)")
        else:
            users_list.append(f"Неизвестный пользователь (`{user_id}`)")
    
    embed.description = "\n".join(users_list)
    embed.set_footer(text=f"Всего пользователей: {len(bot.tracked_users)}")
    await ctx.send(embed=embed)

@bot.command(name="setchannel", aliases=["channel"])
@commands.has_permissions(administrator=True)
async def set_channel(ctx):
    """Установить текущий канал для уведомлений"""
    bot.config.set("channel_id", ctx.channel.id)
    bot.notification_channel = ctx.channel
    await ctx.send(f"✅ Канал для уведомлений установлен: {ctx.channel.mention}")

@bot.command(name="status", aliases=["info"])
async def bot_status(ctx):
    """Показать статус бота"""
    embed = discord.Embed(
        title="🤖 Статус бота",
        color=discord.Color.green()
    )
    
    embed.add_field(name="Канал уведомлений", 
                   value=f"{bot.notification_channel.mention if bot.notification_channel else 'Не установлен'}", 
                   inline=False)
    embed.add_field(name="Отслеживается пользователей", 
                   value=str(len(bot.tracked_users)), 
                   inline=True)
    embed.add_field(name="Префикс команд", 
                   value=bot.config.get("prefix"), 
                   inline=True)
    embed.add_field(name="Задержка", 
                   value=f"{round(bot.latency * 1000)}ms", 
                   inline=True)
    
    await ctx.send(embed=embed)

@bot.command(name="helpbot")
async def help_command(ctx):
    """Показать справку по командам"""
    embed = discord.Embed(
        title="📚 Справка по командам",
        color=discord.Color.purple(),
        description="Бот для отслеживания статусов пользователей"
    )
    
    commands_list = [
        ("!adduser @user", "Добавить пользователя для отслеживания"),
        ("!removeuser @user", "Удалить пользователя из отслеживания"),
        ("!listusers", "Показать список отслеживаемых пользователей"),
        ("!setchannel", "Установить текущий канал для уведомлений (только для администраторов)"),
        ("!status", "Показать статус бота"),
        ("!helpbot", "Показать эту справку")
    ]
    
    for cmd, desc in commands_list:
        embed.add_field(name=cmd, value=desc, inline=False)
    
    await ctx.send(embed=embed)

@bot.event
async def on_command_error(ctx, error):
    """Обработка ошибок команд"""
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("❌ У вас недостаточно прав для выполнения этой команды!")
    elif isinstance(error, commands.CommandNotFound):
        pass  # Игнорируем неизвестные команды
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(f"❌ Неправильное использование команды. Используйте: `{ctx.prefix}{ctx.command.name} {ctx.command.signature}`")
    else:
        await ctx.send(f"❌ Произошла ошибка: {str(error)}")
        print(f"Ошибка команды: {error}")

# Запуск бота
if __name__ == "__main__":
    token = bot.config.get("token")
    if token == "YOUR_BOT_TOKEN_HERE":
        print("Пожалуйста, установите токен бота в файле config.json!")
        print("Инструкция:")
        print("1. Перейдите на https://discord.com/developers/applications")
        print("2. Создайте новое приложение и добавьте бота")
        print("3. Скопируйте токен и вставьте его в config.json")
        print("4. Включите следующие интенты в настройках бота:")
        print("   - PRESENCE INTENT")
        print("   - SERVER MEMBERS INTENT")
        print("   - MESSAGE CONTENT INTENT")
    else:
        bot.run(token)
