import logging
import asyncio
import sqlite3
from datetime import datetime
from aiogram import Bot, Dispatcher, types
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardRemove
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram import F
from aiogram.filters import Command
import config

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Инициализация бота
bot = Bot(token=config.BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# Настройки уведомлений
MANAGER_CHAT_IDS = [5011530740, -4849638091]
ADMIN_IDS = [5011530740]


# Инициализация базы данных
def init_db():
    conn = sqlite3.connect("bot.db")
    cursor = conn.cursor()

    # Таблица пользователей
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        full_name TEXT,
        first_seen TEXT,
        last_seen TEXT,
        orders_count INTEGER DEFAULT 0
    )
    """)

    # Таблица продуктов
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS products (
        product_id TEXT PRIMARY KEY,
        name TEXT,
        price INTEGER,
        description TEXT,
        category TEXT
    )
    """)

    conn.commit()
    conn.close()


def add_category_column():
    conn = sqlite3.connect("bot.db")
    cursor = conn.cursor()

    try:
        # Проверяем, есть ли столбец category
        cursor.execute("PRAGMA table_info(products)")
        columns = [column[1] for column in cursor.fetchall()]
        if 'category' not in columns:
            # Добавляем столбец, если его нет
            cursor.execute("ALTER TABLE products ADD COLUMN category TEXT")
            conn.commit()
            print("Столбец 'category' успешно добавлен в таблицу 'products'")
    except Exception as e:
        print(f"Ошибка при добавлении столбца: {e}")
    finally:
        conn.close()

# Вызов инициализации БД при старте
init_db()


# Состояния FSM
class OrderStates(StatesGroup):
    waiting_for_name = State()
    waiting_for_phone = State()
    waiting_for_address = State()
    waiting_for_confirmation = State()
    waiting_for_payment = State()


class AdminStates(StatesGroup):
    waiting_for_product_select = State()
    waiting_for_new_price = State()
    waiting_for_broadcast_message = State()

class ProductQuantityStates(StatesGroup):
    waiting_for_quantity = State()

class EditCartStates(StatesGroup):
    editing_item = State()

# Класс для работы с базой данных
class Database:
    @staticmethod
    def add_user(user: types.User):
        conn = sqlite3.connect("bot.db")
        cursor = conn.cursor()
        cursor.execute("""
        INSERT OR IGNORE INTO users (user_id, username, full_name, first_seen, last_seen)
        VALUES (?, ?, ?, ?, ?)
        """, (
            user.id,
            user.username,
            user.full_name,
            datetime.now().isoformat(),
            datetime.now().isoformat()
        ))
        conn.commit()
        conn.close()

    @staticmethod
    def update_user_last_seen(user_id: int):
        conn = sqlite3.connect("bot.db")
        cursor = conn.cursor()
        cursor.execute("""
        UPDATE users SET last_seen = ? WHERE user_id = ?
        """, (datetime.now().isoformat(), user_id))
        conn.commit()
        conn.close()

    @staticmethod
    def increment_user_orders(user_id: int):
        conn = sqlite3.connect("bot.db")
        cursor = conn.cursor()
        cursor.execute("""
        UPDATE users SET orders_count = orders_count + 1 WHERE user_id = ?
        """, (user_id,))
        conn.commit()
        conn.close()

    @staticmethod
    def get_all_users():
        conn = sqlite3.connect("bot.db")
        cursor = conn.cursor()
        cursor.execute("SELECT user_id, username, full_name FROM users")
        users = cursor.fetchall()
        conn.close()
        return users

    @staticmethod
    def get_active_users(days=30):
        conn = sqlite3.connect("bot.db")
        cursor = conn.cursor()
        cursor.execute("""
        SELECT user_id, username, full_name FROM users 
        WHERE date(last_seen) >= date('now', ?)
        """, (f"-{days} days",))
        users = cursor.fetchall()
        conn.close()
        return users

    @staticmethod
    def get_all_products():
        conn = sqlite3.connect("bot.db")
        cursor = conn.cursor()
        cursor.execute("SELECT product_id, name, price, description, category FROM products")
        products = cursor.fetchall()
        conn.close()
        return products

    @staticmethod
    def update_product_price(product_id: str, new_price: int):
        conn = sqlite3.connect("bot.db")
        cursor = conn.cursor()
        cursor.execute("""
        UPDATE products SET price = ? WHERE product_id = ?
        """, (new_price, product_id))
        conn.commit()
        conn.close()


# Клавиатуры
def make_main_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🍖 Мясо"), KeyboardButton(text="🍢 Мангал")],
            [KeyboardButton(text="🥟 Все полуфабрикаты")],
            [KeyboardButton(text="🛒 Корзина")],
            [KeyboardButton(text="📦 Оформить заказ")]
        ],
        resize_keyboard=True
    )


def make_admin_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Изменить цену продукта")],
            [KeyboardButton(text="Список всех продуктов")],
            [KeyboardButton(text="Сделать рассылку")],
            [KeyboardButton(text="Выйти из админ-панели")]
        ],
        resize_keyboard=True
    )


def make_broadcast_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Напоминание о боте")],
            [KeyboardButton(text="Своё сообщение")],
            [KeyboardButton(text="Отменить рассылку")]
        ],
        resize_keyboard=True
    )


def get_category_name(category_key):
    category_names = {
        "grill_products": "🍢 Мангал",
        "meat_products": "🍖 Мясо",
        "meat_semifinished": "🍖 Мясные полуфабрикаты",  # Добавьте эту строку
        "dough_semifinished": "🥟 Полуфабрикаты из теста",
        "culinary_semifinished": "👨‍🍳 Кулинарные полуфабрикаты",
        "pork_products": "🐷 Свинина"
    }
    return category_names.get(category_key, "Неизвестная категория")


# Хранение корзин пользователей
user_carts = {}

# База данных продуктов
products_db = {
    "dough_semifinished": {
        "pelmeni-svin-gov": {"name": "Пельмени свино-говяжьи", "price": 490, "description": "Домашние пельмени, 1 кг"},
        "pelmeni-chicken": {"name": "Пельмени куриные", "price": 470, "description": "Домашние пельмени, 1 кг"},
        "pelmeni-beef": {"name": "Пельмени говяжьи", "price": 620, "description": "Домашние пельмени, 1 кг"},
        "hinkali-svin-gov": {"name": "Хинкали свино-говяжьи", "price": 520, "description": "Хинкали, 1 кг"},
        "hinkali-beef": {"name": "Хинкали говяжьи", "price": 620, "description": "Хинкали, 1 кг"},
        "hinkali-lamb": {"name": "Хинкали из мяса ягнёнка", "price": 620, "description": "Хинкали, 1 кг"},
        "manty-svin-gov": {"name": "Манты свино-говяжьи", "price": 520, "description": "Манты, 1 кг"},
        "manty-beef": {"name": "Манты из мяса говядины", "price": 620, "description": "Манты, 1 кг"},
        "manty-lamb": {"name": "Манты из мяса ягнёнка", "price": 620, "description": "Манты, 1 кг"},
        "beriki-svin-gov": {"name": "Бёрики калм свино-говяжьи", "price": 520, "description": "Бёрики, 1 кг"},
        "beriki-beef": {"name": "Бёрики калм говяжьи", "price": 620, "description": "Бёрики, 1 кг"},
        "beriki-lamb": {"name": "Бёрики калм с бараниной", "price": 620, "description": "Бёрики, 1 кг"},
        "varenyky-kapusta": {"name": "Вареники с картошкой и капустой", "price": 390, "description": "Вареники, 1 кг"},
        "varenyky-griby": {"name": "Вареники с картошкой и грибами", "price": 390, "description": "Вареники, 1 кг"},
        "varenyky-kartofel": {"name": "Вареники с картофелем", "price": 380, "description": "Вареники, 1 кг"},
        "varenyky-tvorog": {"name": "Вареники с творогом", "price": 400, "description": "Вареники, 1 кг"},
        "varenyky-syr": {"name": "Вареники с сыром", "price": 450, "description": "Вареники, 1 кг"},
        "varenyky-vishnya": {"name": "Вареники с вишней", "price": 800, "description": "Вареники, 1 кг"},
        "varenyky-klubnika": {"name": "Вареники с клубникой", "price": 500, "description": "Вареники, 1 кг"}
    },
    "meat_semifinished": {
        "cutlet-kyiv_maslo": {"name": "Котлеты Киевские с маслом", "price": 620, "description": "Котлеты, 1 кг"},
        "cutlet-kyiv_syr": {"name": "Котлеты по-Киевски с сыром", "price": 620, "description": "Котлеты, 1 кг"},
        "cutlet-svin_gov": {"name": "Котлеты свино-говяжьи", "price": 480, "description": "Котлеты, 1 кг"},
        "cutlet-chicken": {"name": "Котлеты куриные", "price": 460, "description": "Котлеты, 1 кг"},
        "cutlet-kyiv-file": {"name": "Котлеты по-киевски из филе", "price": 750, "description": "Котлеты, 1 кг"},
        "kupaty-svin": {"name": "Купаты свиные", "price": 500, "description": "Купаты, 1 кг"},
        "kupaty-chicken": {"name": "Купаты куриные", "price": 480, "description": "Купаты, 1 кг"},
        "salniki": {"name": "Сальники говяжьи", "price": 480, "description": "Сальники, 1 кг"},
        "golubcy": {"name": "Голубцы", "price": 490, "description": "Голубцы, 1 кг"},
        "lenivye-golubcy": {"name": "Ленивые голубцы", "price": 480, "description": "Голубцы, 1 кг"},
        "perec": {"name": "Перец фаршированный", "price": 550, "description": "Перец, 1 кг"},
        "palchiki-svin": {"name": "Пальчики свиные", "price": 620, "description": "Пальчики, 1 кг"},
        "palchiki-chicken": {"name": "Пальчики куриные", "price": 600, "description": "Пальчики, 1 кг"},
        "dolma-svin-gov": {"name": "Долма свино-говяжья", "price": 590, "description": "Долма, 1 кг"},
        "dolma-lamb": {"name": "Долма из баранины", "price": 680, "description": "Долма, 1 кг"},
        "dolma-beef": {"name": "Долма говяжья", "price": 680, "description": "Долма, 1 кг"},
        "lyulya-svin-gov": {"name": "Люля-кебаб свино-говяжий", "price": 480, "description": "Люля-кебаб, 1 кг"},
        "lyulya-chicken": {"name": "Люля-кебаб куриный", "price": 460, "description": "Люля-кебаб, 1 кг"},
        "lyulya-lamb": {"name": "Люля-кебаб из баранины", "price": 680, "description": "Люля-кебаб, 1 кг"},
        "tefteli": {"name": "Тефтели свино-говяжьи", "price": 480, "description": "Тефтели, 1 кг"},
        "medalony": {"name": "Куриные медальоны с сыром", "price": 620, "description": "Медальоны, 1 кг"},
        "nozhki-griby": {"name": "Ножки куриные с грибами", "price": 620, "description": "Ножки, 1 кг"},
        "nozhki-syr": {"name": "Ножки куриные с сыром", "price": 620, "description": "Ножки, 1 кг"},
        "zrazy-griby": {"name": "Зразы куриные с грибами", "price": 520, "description": "Зразы, 1 кг"},
        "zrazy-syr": {"name": "Зразы куриные с сыром", "price": 520, "description": "Зразы, 1 кг"},
        "rafaelo": {"name": "Рафаэло куриные с сыром", "price": 560, "description": "Рафаэло, 1 кг"}
    },
    "culinary_semifinished": {
        "blinchiki-meat": {"name": "Блинчики с мясом", "price": 560, "description": "Блинчики, 1 кг"},
        "blinchiki-vetchina": {"name": "Блинчики ветчина-сыр", "price": 580, "description": "Блинчики, 1 кг"},
        "blinchiki-tvorog": {"name": "Блинчики с творогом", "price": 480, "description": "Блинчики, 1 кг"},
        "blinchiki-sgush": {"name": "Блинчики с сгущенкой", "price": 480, "description": "Блинчики, 1 кг"},
        "blinchiki-pechen": {"name": "Блинчики с печенью", "price": 480, "description": "Блинчики, 1 кг"},
        "hachapuri-syr": {"name": "Хачапури с сыром", "price": 480, "description": "Хачапури, 1 кг"},
        "hachapuri-meat": {"name": "Хачапури с мясом", "price": 480, "description": "Хачапури, 1 кг"},
        "chebureki-beef": {"name": "Чебуреки с говядиной", "price": 500, "description": "Чебуреки, 1 кг"},
        "chebureki-syr": {"name": "Чебуреки с сыром", "price": 460, "description": "Чебуреки, 1 кг"},
        "chebureki-svin": {"name": "Чебуреки с свининой", "price": 460, "description": "Чебуреки, 1 кг"},
        "sosiska": {"name": "Сосиска в тесте", "price": 480, "description": "Сосиски, 1 кг"},
        "syrniki": {"name": "Сырники", "price": 460, "description": "Сырники, 1 кг"},
        "syrniki-izum": {"name": "Сырники с изюмом", "price": 470, "description": "Сырники, 1 кг"},
        "syrniki-kurag": {"name": "Сырники с курагой", "price": 470, "description": "Сырники, 1 кг"},
        "kruassan-shoko": {"name": "Круассаны с шоколадом", "price": 450, "description": "Круассаны, 1 кг"},
        "kruassan-kurag": {"name": "Круассаны с курагой", "price": 450, "description": "Круассаны, 1 кг"},
        "kruassan-vishnya": {"name": "Круассаны с вишней", "price": 450, "description": "Круассаны, 1 кг"},
        "kruassan-klubnika": {"name": "Круассаны с клубникой", "price": 450, "description": "Круассаны, 1 кг"},
        "kruassan-sgush": {"name": "Круассаны с сгущенкой", "price": 450, "description": "Круассаны, 1 кг"}
    },

    "grill_products": {
        "myakot-svin": {"name": "Мякоть свиная", "price": 610, "description": "Для мангала, 1 кг"},
        "sheya-na-kosti": {"name": "Шея на кости", "price": 650, "description": "Для мангала, 1 кг"},
        "sheya-myakot": {"name": "Шея мякоть", "price": 770, "description": "Для мангала, 1 кг"},
        "antrekot": {"name": "Антрекот", "price": 590, "description": "Для мангала, 1 кг"},
        "rebra-svin": {"name": "Ребра свиные", "price": 580, "description": "Для мангала, 1 кг"},
        "shashlyk-chicken": {"name": "Шашлык из курицы", "price": 450, "description": "Для мангала, 1 кг"},
        "lyulya-svin-gov-grill": {"name": "Люля-кебаб свино-говяжий", "price": 180, "description": "Люля-кебаб, 1 шт"},
        "lyulya-chicken-grill": {"name": "Люля-кебаб куриный", "price": 170, "description": "Люля-кебаб, 1 шт"},
        "potato-salo": {"name": "Картофель с салом", "price": 180, "description": "Для мангала, 1 шт"},
        "griby-grill": {"name": "Грибы на мангале", "price": 650, "description": "Для мангала, 1 кг"},
        "kupaty-svin-grill": {"name": "Купаты свиные", "price": 620, "description": "Для мангала, 1 кг"},
        "kupaty-chicken-grill": {"name": "Купаты куриные", "price": 600, "description": "Для мангала, 1 кг"},
    },

    # Главная категория: Мясо (будет содержать подкатегории)
    "meat_products": {
        # Это будет заглушка, так как у нас есть подкатегория "Свинина"
    },

    # Подкатегория: Свинина (входит в Мясо)
    "pork_products": {
        "farsh-svin-gov": {"name": "Фарш свино-говяжий", "price": 460, "description": "Фарш, 1 кг"},
        "steak-antrekot": {"name": "Стейки из антрекота", "price": 470, "description": "Стейки, 1 кг"},
        "sheynye-steaki": {"name": "Шейные стейки", "price": 530, "description": "Стейки, 1 кг"},
        "pochechnaya": {"name": "Почечная мякоть", "price": 490, "description": "Мякоть, 1 кг"},
        "sheynaya": {"name": "Шейная мякоть", "price": 650, "description": "Мякоть, 1 кг"},
        "myakot-marin": {"name": "Мякоть маринованная", "price": 500, "description": "Мякоть, 1 кг"},
        "lopatka": {"name": "Лопатка", "price": 450, "description": "Лопатка, 1 кг"},
        "rebro": {"name": "Ребро", "price": 460, "description": "Ребро, 1 кг"},
        "puzanina": {"name": "Пузанина", "price": 360, "description": "Пузанина, 1 кг"},
        "rulka": {"name": "Рулька", "price": 290, "description": "Рулька, 1 кг"}
    }
}

piece_products = [
    "lyulya-svin-gov-grill",
    "lyulya-chicken-grill",
    "potato-salo"
]


# Заполнение базы данных продуктами при первом запуске
def populate_products_db():
    conn = sqlite3.connect("bot.db")
    cursor = conn.cursor()

    # Очищаем таблицу перед заполнением
    cursor.execute("DELETE FROM products")

    # Заполняем таблицу продуктами
    for category, products in products_db.items():
        for product_id, product in products.items():
            cursor.execute("""
            INSERT OR REPLACE INTO products (product_id, name, price, description, category)
            VALUES (?, ?, ?, ?, ?)
            """, (
                product_id,
                product['name'],
                product['price'],
                product['description'],
                category
            ))

    conn.commit()
    conn.close()


# Вызываем заполнение базы данных при старте
populate_products_db()


# ===================== ОБРАБОТЧИКИ КОМАНД =====================

@dp.message(F.text == "/start")
async def send_welcome(message: types.Message):
    Database.add_user(message.from_user)
    await message.answer(
        "Добро пожаловать в магазин домашних полуфабрикатов!\n"
        "Выберите действие:",
        reply_markup=make_main_keyboard()
    )


@dp.message(F.text == "/admin")
async def admin_panel(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:  # Изменено здесь
        await message.answer("У вас нет прав доступа.")
        return

    await message.answer("Админ-панель:", reply_markup=make_admin_keyboard())


# ===================== АДМИН-ПАНЕЛЬ =====================

@dp.message(F.text == "Выйти из админ-панели")
async def exit_admin_panel(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("У вас нет прав доступа.")
        return

    await state.clear()
    await message.answer(
        "Вы вышли из админ-панели.",
        reply_markup=make_main_keyboard()
    )


@dp.message(F.text == "Сделать рассылку")
async def start_broadcast(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("У вас нет прав доступа.")
        return

    await message.answer(
        "Выберите тип рассылки:",
        reply_markup=make_broadcast_keyboard()
    )


@dp.message(F.text == "Напоминание о боте")
async def send_reminder_broadcast(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("У вас нет прав доступа.")
        return

    users = Database.get_all_users()
    if not users:
        await message.answer("Нет пользователей для рассылки.")
        return

    await message.answer(f"Начинаю рассылку напоминания для {len(users)} пользователей...")

    success = 0
    fail = 0
    broadcast_text = (
        "🍴 Напоминаем о нашем боте с домашними полуфабрикатами!\n\n"
        "У нас вы можете заказать:\n"
        "- Вкусные пельмени\n"
        "- Сочные хинкали\n"
        "- Аппетитные котлеты\n"
        "- И многое другое!\n\n"
        "Используйте команду /start чтобы начать покупки!"
    )

    for user_id, username, full_name in users:
        try:
            await bot.send_message(
                chat_id=user_id,
                text=broadcast_text
            )
            success += 1
        except Exception as e:
            logger.error(f"Ошибка при отправке сообщения пользователю {user_id}: {e}")
            fail += 1
        await asyncio.sleep(0.1)  # Задержка чтобы не превысить лимиты Telegram

    await message.answer(
        f"Рассылка завершена!\n"
        f"Успешно: {success}\n"
        f"Не удалось: {fail}"
    )


@dp.message(F.text == "Своё сообщение")
async def request_custom_broadcast(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("У вас нет прав доступа.")
        return

    await message.answer(
        "Введите сообщение для рассылки:",
        reply_markup=ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="Отменить рассылку")]],
            resize_keyboard=True
        )
    )
    await state.set_state(AdminStates.waiting_for_broadcast_message)


@dp.message(AdminStates.waiting_for_broadcast_message, F.text == "Отменить рассылку")
async def cancel_broadcast(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Рассылка отменена.",
        reply_markup=make_admin_keyboard()
    )


@dp.message(AdminStates.waiting_for_broadcast_message)
async def process_broadcast_message(message: types.Message, state: FSMContext):
    users = Database.get_all_users()
    if not users:
        await message.answer("Нет пользователей для рассылки.")
        await state.clear()
        return

    await message.answer(f"Начинаю рассылку вашего сообщения для {len(users)} пользователей...")

    success = 0
    fail = 0
    broadcast_text = message.text

    for user_id, username, full_name in users:
        try:
            await bot.send_message(
                chat_id=user_id,
                text=broadcast_text
            )
            success += 1
        except Exception as e:
            logger.error(f"Ошибка при отправке сообщения пользователю {user_id}: {e}")
            fail += 1
        await asyncio.sleep(0.1)  # Задержка чтобы не превысить лимиты Telegram

    await message.answer(
        f"Рассылка завершена!\n"
        f"Успешно: {success}\n"
        f"Не удалось: {fail}",
        reply_markup=make_admin_keyboard()
    )
    await state.clear()


@dp.message(F.text == "Список всех продуктов")
async def list_all_products(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("У вас нет прав доступа.")
        return

    # Получаем все продукты из базы данных
    products = Database.get_all_products()

    if not products:
        await message.answer("В базе данных нет продуктов.")
        return

    # Группируем продукты по категориям
    products_by_category = {}
    for product_id, name, price, description, category in products:
        if category not in products_by_category:
            products_by_category[category] = []
        products_by_category[category].append((product_id, name, price))

    # Отправляем продукты по категориям в отдельных сообщениях
    for category, category_products in products_by_category.items():
        text = f"📋 {get_category_name(category)}:\n\n"

        for product_id, name, price in category_products:
            product_line = f"{name} - {price} руб (ID: {product_id})\n"

            # Если сообщение становится слишком длинным, отправляем текущее и начинаем новое
            if len(text) + len(product_line) > 4000:
                await message.answer(text)
                text = f"📋 {get_category_name(category)} (продолжение):\n\n"

            text += product_line

        # Отправляем оставшуюся часть категории
        await message.answer(text)


@dp.message(F.text == "Изменить цену продукта")
async def start_change_price(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("У вас нет прав доступа.")
        return

    # Создаем клавиатуру с категориями для выбора
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=get_category_name("grill_products"),
                              callback_data="change_price_category_grill_products")],
        [InlineKeyboardButton(text=get_category_name("meat_products"),
                              callback_data="change_price_category_meat_products")],
        [InlineKeyboardButton(text=get_category_name("meat_semifinished"),
                              callback_data="change_price_category_meat_semifinished")],
        [InlineKeyboardButton(text=get_category_name("dough_semifinished"),
                              callback_data="change_price_category_dough_semifinished")],
        [InlineKeyboardButton(text=get_category_name("culinary_semifinished"),
                              callback_data="change_price_category_culinary_semifinished")]
    ])

    await message.answer("Выберите категорию продукта:", reply_markup=keyboard)
    await state.set_state(AdminStates.waiting_for_product_select)


@dp.callback_query(F.data.startswith("change_price_category_"), AdminStates.waiting_for_product_select)
async def select_product_to_change_price(callback_query: types.CallbackQuery, state: FSMContext):
    category_key = callback_query.data.replace("change_price_category_", "")

    # Особый случай для категории "Мясо" - показываем подкатегории
    if category_key == "meat_products":
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=get_category_name("pork_products"),
                                  callback_data="change_price_category_pork_products")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="cancel_change_price")]
        ])
        await callback_query.message.edit_text(
            "Выберите подкатегорию мяса:",
            reply_markup=keyboard
        )
        return

    products = products_db.get(category_key, {})

    if not products:
        await callback_query.answer("Категория не найдена")
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[])

    # Добавляем кнопки для каждого продукта
    for product_id, product in products.items():
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(
                text=f"{product['name']} - {product['price']} руб",
                callback_data=f"select_product_{category_key}_{product_id}"
            )
        ])

    keyboard.inline_keyboard.append([
        InlineKeyboardButton(text="⬅️ Назад", callback_data="cancel_change_price")
    ])

    await callback_query.message.edit_text(
        f"Выберите продукт для изменения цены:",
        reply_markup=keyboard
    )

    @dp.callback_query(F.data == "cancel_change_price")
    async def cancel_change_price_general(callback_query: types.CallbackQuery, state: FSMContext):
        await state.clear()
        await callback_query.message.answer(
            "Изменение цены отменено.",
            reply_markup=make_admin_keyboard()
        )
        await callback_query.answer()


@dp.callback_query(F.data.startswith("select_product_"), AdminStates.waiting_for_product_select)
async def ask_new_price(callback_query: types.CallbackQuery, state: FSMContext):
    parts = callback_query.data.split('_')
    if len(parts) < 4:
        await callback_query.answer("Неверный формат данных")
        return

    category_key = f"{parts[2]}_{parts[3]}"
    product_id = '_'.join(parts[4:])

    product = products_db.get(category_key, {}).get(product_id)
    if not product:
        await callback_query.answer("Продукт не найден")
        return

    await state.update_data(category_key=category_key, product_id=product_id)
    await callback_query.message.answer(
        f"Текущая цена {product['name']}: {product['price']} руб\n"
        "Введите новую цену в рублях:"
    )
    await state.set_state(AdminStates.waiting_for_new_price)


@dp.message(AdminStates.waiting_for_new_price)
async def process_new_price(message: types.Message, state: FSMContext):
    try:
        new_price = int(message.text)
        if new_price <= 0:
            raise ValueError("Цена должна быть положительной")

        data = await state.get_data()
        category_key = data.get("category_key")
        product_id = data.get("product_id")

        if category_key not in products_db or product_id not in products_db[category_key]:
            await message.answer("Ошибка: продукт не найден")
            await state.clear()
            return

        # Обновляем цену в базе данных
        products_db[category_key][product_id]["price"] = new_price
        Database.update_product_price(product_id, new_price)

        await message.answer(
            f"Цена продукта {products_db[category_key][product_id]['name']} успешно изменена на {new_price} руб",
            reply_markup=make_admin_keyboard()
        )
        await state.clear()

    except ValueError:
        await message.answer("Пожалуйста, введите корректную цену (целое число больше нуля)")


@dp.callback_query(F.data == "cancel_change_price", AdminStates.waiting_for_product_select)
async def cancel_change_price(callback_query: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await callback_query.message.answer(  # Используем answer вместо edit_text
        "Изменение цены отменено.",
        reply_markup=make_admin_keyboard()
    )
    await callback_query.answer()  # Подтверждаем обработку callback


# ===================== КАТАЛОГ И КОРЗИНА =====================

@dp.message(F.text == "🥟 Все полуфабрикаты")
async def show_categories(message: types.Message):
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=get_category_name("meat_semifinished"), callback_data="category_meat_semifinished")],
        [InlineKeyboardButton(text=get_category_name("dough_semifinished"), callback_data="category_dough_semifinished")],
        [InlineKeyboardButton(text=get_category_name("culinary_semifinished"), callback_data="category_culinary_semifinished")]
    ])
    await message.answer("Выберите категорию:", reply_markup=keyboard)

@dp.message(F.text == "🍖 Мясо")
async def show_meat_categories(message: types.Message):
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=get_category_name("pork_products"), callback_data="category_pork_products")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_main")]
    ])
    await message.answer("Выберите категорию мяса:", reply_markup=keyboard)

@dp.message(F.text == "🍢 Мангал")
async def show_grill_products(message: types.Message):
    # Показываем продукты мангала напрямую
    category_key = "grill_products"
    products = products_db.get(category_key, {})

    if not products:
        await message.answer("Продукты для мангала не найдены")
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[])

    # Первые 10 продуктов
    product_items = list(products.items())
    for product_id, product in product_items[:10]:
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(
                text=f"{product['name']} - {product['price']} руб",
                callback_data=f"product_{category_key}_{product_id}"
            )
        ])

    # Кнопка "Ещё..." если продуктов больше 10
    if len(product_items) > 10:
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(
                text="Ещё...",
                callback_data=f"more_products_{category_key}_2"
            )
        ])

    # Кнопка возврата
    keyboard.inline_keyboard.append([
        InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_main")
    ])

    await message.answer(
        f"Продукты для мангала:",
        reply_markup=keyboard
    )

@dp.callback_query(F.data == "back_to_main")
async def back_to_main_menu(callback_query: types.CallbackQuery):
    await callback_query.message.answer(
        "Главное меню:",
        reply_markup=make_main_keyboard()
    )
    await callback_query.message.delete()

@dp.callback_query(F.data.startswith("category_"))
async def show_products_in_category(callback_query: types.CallbackQuery):
    try:
        category_key = callback_query.data.replace("category_", "")

        # Особый случай для категории "Мясо" - показываем подкатегории
        if category_key == "meat_products":
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text=get_category_name("pork_products"), callback_data="category_pork_products")],
                [InlineKeyboardButton(text="⬅️ Назад к категориям", callback_data="back_to_categories")]
            ])
            await callback_query.message.edit_text(
                "Выберите подкатегорию мяса:",
                reply_markup=keyboard
            )
            return

        products = products_db.get(category_key, {})

        if not products:
            await callback_query.answer("Категория не найдена")
            return

        keyboard = InlineKeyboardMarkup(inline_keyboard=[])

        # Первые 10 продуктов
        product_items = list(products.items())
        for product_id, product in product_items[:10]:
            keyboard.inline_keyboard.append([
                InlineKeyboardButton(
                    text=f"{product['name']} - {product['price']} руб",
                    callback_data=f"product_{category_key}_{product_id}"
                )
            ])

        # Кнопка "Ещё..." если продуктов больше 10
        if len(product_items) > 10:
            keyboard.inline_keyboard.append([
                InlineKeyboardButton(
                    text="Ещё...",
                    callback_data=f"more_products_{category_key}_2"
                )
            ])

        # Кнопка возврата
        back_text = "⬅️ Назад к категориям"
        back_callback = "back_to_categories"

        if category_key == "pork_products":
            back_text = "⬅️ Назад к мясу"
            back_callback = "back_from_pork_products"

        keyboard.inline_keyboard.append([
            InlineKeyboardButton(text=back_text, callback_data=back_callback)
        ])

        await callback_query.message.edit_text(
            f"Продукты в категории: {get_category_name(category_key)}",
            reply_markup=keyboard
        )

    except Exception as e:
        logger.error(f"Ошибка в show_products_in_category: {e}")
        await callback_query.answer("Произошла ошибка, попробуйте ещё раз")


@dp.callback_query(F.data == "back_from_pork_products")
async def back_from_pork_subcategory(callback_query: types.CallbackQuery):
    # Возврат к категории мяса
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=get_category_name("pork_products"), callback_data="category_pork_products")],
        [InlineKeyboardButton(text="⬅️ Назад к категориям", callback_data="back_to_categories")]
    ])
    await callback_query.message.edit_text(
        "Выберите подкатегорию мяса:",
        reply_markup=keyboard
    )


@dp.callback_query(F.data == "back_to_categories")
async def back_to_categories(callback_query: types.CallbackQuery):
    await callback_query.message.edit_text(
        "Выберите категорию:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=get_category_name("dough_semifinished"),
                                  callback_data="category_dough_semifinished")],
            [InlineKeyboardButton(text=get_category_name("meat_semifinished"),
                                  callback_data="category_meat_semifinished")],
            [InlineKeyboardButton(text=get_category_name("culinary_semifinished"),
                                  callback_data="category_culinary_semifinished")],
            [InlineKeyboardButton(text=get_category_name("pork_products"),
                                  callback_data="category_pork_products")],
            [InlineKeyboardButton(text=get_category_name("grill_products"),
                                  callback_data="category_grill_products")]
        ])
    )

@dp.callback_query(F.data.startswith("more_products_"))
async def show_more_products(callback_query: types.CallbackQuery):
    try:
        # Разбираем callback_data: more_products_dough_semifinished_1
        parts = callback_query.data.split('_')
        if len(parts) < 4:
            await callback_query.answer("Неверный формат данных")
            return

        # Получаем категорию (dough_semifinished)
        category_parts = parts[2:-1]
        category_key = '_'.join(category_parts)

        # Получаем номер страницы (последний элемент)
        page = int(parts[-1])

        products = products_db.get(category_key, {})

        if not products:
            await callback_query.answer("Категория не найдена")
            return

        keyboard = InlineKeyboardMarkup(inline_keyboard=[])
        product_items = list(products.items())

        # Количество продуктов на странице
        items_per_page = 10
        start_index = (page - 1) * items_per_page
        end_index = start_index + items_per_page

        # Добавляем продукты текущей страницы
        for product_id, product in product_items[start_index:end_index]:
            keyboard.inline_keyboard.append([
                InlineKeyboardButton(
                    text=f"{product['name']} - {product['price']} руб",
                    callback_data=f"product_{category_key}_{product_id}"
                )
            ])

        # Добавляем кнопки навигации
        nav_buttons = []

        # Кнопка "Назад" если не первая страница
        if page > 1:
            nav_buttons.append(
                InlineKeyboardButton(
                    text="◀ Назад",
                    callback_data=f"more_products_{category_key}_{page - 1}"
                )
            )

        # Кнопка "Вперед" если есть еще продукты
        if end_index < len(product_items):
            nav_buttons.append(
                InlineKeyboardButton(
                    text="Вперёд ▶",
                    callback_data=f"more_products_{category_key}_{page + 1}"
                )
            )

        if nav_buttons:
            keyboard.inline_keyboard.append(nav_buttons)

        # Кнопка возврата к категориям
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(
                text="⬅️ Назад к категориям",
                callback_data="back_to_categories"
            )
        ])

        await callback_query.message.edit_text(
            f"Продукты в категории: {get_category_name(category_key)} (Страница {page})",
            reply_markup=keyboard
        )

    except Exception as e:
        logger.error(f"Ошибка в show_more_products: {e}")
        await callback_query.answer("Произошла ошибка, попробуйте ещё раз")


@dp.callback_query(F.data == "back_to_categories")
async def back_to_categories(callback_query: types.CallbackQuery):
    await callback_query.message.answer(
        "Выберите категорию:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=get_category_name("dough_semifinished"),
                                  callback_data="category_dough_semifinished")],
            [InlineKeyboardButton(text=get_category_name("meat_semifinished"),
                                  callback_data="category_meat_semifinished")],
            [InlineKeyboardButton(text=get_category_name("culinary_semifinished"),
                                  callback_data="category_culinary_semifinished")],
            [InlineKeyboardButton(text=get_category_name("pork_products"),
                                  callback_data="category_pork_products")],
            [InlineKeyboardButton(text=get_category_name("grill_products"),
                                  callback_data="category_grill_products")]
        ])
    )


@dp.callback_query(F.data.startswith("product_"))
async def show_product(callback_query: types.CallbackQuery):
    try:
        parts = callback_query.data.split('_')
        if len(parts) < 3:
            await callback_query.answer("Неверный формат данных")
            return

        category_key = f"{parts[1]}_{parts[2]}"
        product_id = '_'.join(parts[3:])

        product = products_db.get(category_key, {}).get(product_id)
        if not product:
            await callback_query.answer("Продукт не найден")
            return

        # Определяем единицу измерения (кг или шт)
        unit = "шт" if product_id in piece_products else "кг"

        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить в корзину", callback_data=f"add_{category_key}_{product_id}")],
            [InlineKeyboardButton(text="⬅️ Назад к списку", callback_data=f"category_{category_key}")]
        ])

        await callback_query.message.edit_text(
            f"🍽 <b>{product['name']}</b>\n\n{product['description']}\n\n💰 Цена: {product['price']} руб/{unit}",
            parse_mode="HTML",
            reply_markup=keyboard
        )
    except Exception as e:
        logger.error(f"Ошибка в show_product: {e}")
        await callback_query.answer("Произошла ошибка, попробуйте ещё раз")


# Добавляем новое состояние для выбора количества
class ProductQuantityStates(StatesGroup):
    waiting_for_quantity = State()


class EditCartStates(StatesGroup):
    editing_item = State()


@dp.callback_query(F.data.startswith("add_"))
async def ask_quantity(callback_query: types.CallbackQuery, state: FSMContext):
    try:
        # Парсим данные из callback
        parts = callback_query.data.split('_')
        category_key = f"{parts[1]}_{parts[2]}"
        product_id = '_'.join(parts[3:])

        # Получаем продукт
        product = products_db.get(category_key, {}).get(product_id)
        if not product:
            await callback_query.answer("Товар не найден")
            return

        # Проверяем, является ли продукт поштучным
        is_piece_product = product_id in piece_products

        # Сохраняем информацию о продукте в состоянии
        await state.update_data(
            category_key=category_key,
            product_id=product_id,
            product_name=product['name'],
            product_price=product['price'],
            is_piece_product=is_piece_product
        )

        # Создаем клавиатуру для выбора количества
        unit = "шт" if is_piece_product else "кг"
        quantity_keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="➖", callback_data="decrease_quantity"),
                InlineKeyboardButton(text=f"1 {unit}", callback_data="quantity_1"),
                InlineKeyboardButton(text="➕", callback_data="increase_quantity")
            ],
            [
                InlineKeyboardButton(text="✅ Подтвердить", callback_data="confirm_quantity"),
                InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_quantity")
            ]
        ])

        # Сохраняем начальное количество
        await state.update_data(quantity=1)

        await callback_query.message.edit_text(
            f"Выберите количество для {product['name']}:\n\n"
            f"Количество: 1 {unit}\n"
            f"Сумма: {product['price']} руб",
            reply_markup=quantity_keyboard
        )
        await state.set_state(ProductQuantityStates.waiting_for_quantity)

    except Exception as e:
        logger.error(f"Ошибка в ask_quantity: {e}")
        await callback_query.answer("Произошла ошибка")


async def update_quantity_message(callback_query: types.CallbackQuery, data: dict, quantity: int):
    product_name = data.get('product_name')
    product_price = data.get('product_price')
    is_piece_product = data.get('is_piece_product', False)

    unit = "шт" if is_piece_product else "кг"
    total = product_price * quantity

    quantity_keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="➖", callback_data="decrease_quantity"),
            InlineKeyboardButton(text=f"{quantity} {unit}", callback_data=f"quantity_{quantity}"),
            InlineKeyboardButton(text="➕", callback_data="increase_quantity")
        ],
        [
            InlineKeyboardButton(text="✅ Подтвердить", callback_data="confirm_quantity"),
            InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_quantity")
        ]
    ])

    await callback_query.message.edit_text(
        f"Выберите количество для {product_name}:\n\n"
        f"Количество: {quantity} {unit}\n"
        f"Цена за {unit}: {product_price} руб\n"
        f"Сумма: {total} руб",
        reply_markup=quantity_keyboard
    )


@dp.callback_query(ProductQuantityStates.waiting_for_quantity, F.data == "increase_quantity")
async def increase_quantity(callback_query: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    current_quantity = data.get('quantity', 1)
    is_piece_product = data.get('is_piece_product', False)
    new_quantity = current_quantity + 1

    # Для поштучных товаров ограничение 50 штук, для весовых - 20 кг
    max_quantity = 50 if is_piece_product else 20

    if new_quantity > max_quantity:
        unit = "шт" if is_piece_product else "кг"
        await callback_query.answer(f"Максимальное количество - {max_quantity} {unit}")
        return

    await state.update_data(quantity=new_quantity)
    await update_quantity_message(callback_query, data, new_quantity)


@dp.callback_query(ProductQuantityStates.waiting_for_quantity, F.data == "decrease_quantity")
async def decrease_quantity(callback_query: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    current_quantity = data.get('quantity', 1)
    new_quantity = current_quantity - 1

    if new_quantity < 1:  # Минимум 1 единица (шт или кг)
        await callback_query.answer("Минимальное количество - 1")
        return

    await state.update_data(quantity=new_quantity)
    await update_quantity_message(callback_query, data, new_quantity)


@dp.callback_query(ProductQuantityStates.waiting_for_quantity, F.data.startswith("quantity_"))
async def set_specific_quantity(callback_query: types.CallbackQuery, state: FSMContext):
    try:
        quantity = int(callback_query.data.split('_')[1])
        data = await state.get_data()
        is_piece_product = data.get('is_piece_product', False)

        # Проверяем ограничения в зависимости от типа товара
        max_quantity = 50 if is_piece_product else 20
        if quantity < 1 or quantity > max_quantity:
            unit = "шт" if is_piece_product else "кг"
            await callback_query.answer(f"Количество должно быть от 1 до {max_quantity} {unit}")
            return

        await state.update_data(quantity=quantity)
        await update_quantity_message(callback_query, data, quantity)

    except (ValueError, IndexError):
        await callback_query.answer("Ошибка при установке количества")


@dp.callback_query(ProductQuantityStates.waiting_for_quantity, F.data == "confirm_quantity")
async def confirm_quantity(callback_query: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    category_key = data.get('category_key')
    product_id = data.get('product_id')
    quantity = data.get('quantity', 1)
    is_piece_product = data.get('is_piece_product', False)

    # Получаем продукт
    product = products_db.get(category_key, {}).get(product_id)
    if not product:
        await callback_query.answer("Товар не найден")
        await state.clear()
        return

    # Добавляем в корзину с указанием количества
    user_id = callback_query.from_user.id
    if user_id not in user_carts:
        user_carts[user_id] = []

    # Добавляем товар с информацией о количестве
    cart_item = {
        'id': product_id,
        'name': product['name'],
        'price': product['price'],
        'quantity': quantity,
        'total': product['price'] * quantity,
        'unit': 'шт' if is_piece_product else 'кг'
    }
    user_carts[user_id].append(cart_item)

    # Уведомление о добавлении
    unit = "шт" if is_piece_product else "кг"
    await callback_query.answer(f"✅ {product['name']} ({quantity} {unit}) добавлен в корзину")

    # Создаем кнопку "Назад" к категории
    back_button = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(
                text="⬅️ Назад к списку товаров",
                callback_data=f"category_{category_key}"
            )
        ]]
    )

    # Отправляем новое сообщение с подтверждением
    await callback_query.message.answer(
        f"Товар {product['name']} ({quantity} {unit}) успешно добавлен в корзину!",
        reply_markup=back_button
    )

    await state.clear()


@dp.callback_query(ProductQuantityStates.waiting_for_quantity, F.data == "cancel_quantity")
async def cancel_quantity(callback_query: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    category_key = data.get('category_key')

    await callback_query.message.edit_text(
        "Добавление товара отменено.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="⬅️ Назад к списку", callback_data=f"category_{category_key}")
        ]])
    )
    await state.clear()


@dp.message(F.text == "🛒 Корзина")
async def show_cart(message: types.Message):
    user_id = message.from_user.id

    if user_id not in user_carts or not user_carts[user_id]:
        await message.answer("Ваша корзина пуста!")
        return

    cart_text = "🛒 Ваша корзина:\n\n"
    total = 0

    for i, item in enumerate(user_carts[user_id], 1):
        unit = item.get('unit', 'кг')
        cart_text += f"{i}. {item['name']}\n"
        cart_text += f"   {item['quantity']} {unit} × {item['price']} руб = {item['total']} руб\n\n"
        total += item['total']

    cart_text += f"💰 Итого: {total} руб"

    # Создаем inline-клавиатуру с кнопками
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📦 Оформить заказ", callback_data="buy_del")],
        [InlineKeyboardButton(text="🗑️ Очистить корзину", callback_data="clear_cart")],
        [InlineKeyboardButton(text="✏️ Редактировать корзину", callback_data="edit_cart")]
    ])

    await message.answer(cart_text, reply_markup=keyboard)


# Добавляем обработчик для редактирования корзины
# Добавьте этот код ПОСЛЕ функции show_cart

@dp.callback_query(F.data == "edit_cart")
async def edit_cart(callback_query: types.CallbackQuery):
    user_id = callback_query.from_user.id

    if user_id not in user_carts or not user_carts[user_id]:
        await callback_query.answer("Корзина пуста!")
        return

    # Создаем клавиатуру для редактирования каждого товара
    keyboard = InlineKeyboardMarkup(inline_keyboard=[])

    for i, item in enumerate(user_carts[user_id]):
        unit = item.get('unit', 'кг')
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(
                text=f"✏️ {item['name']} ({item['quantity']} {unit})",
                callback_data=f"edit_item_{i}"
            )
        ])

    keyboard.inline_keyboard.append([
        InlineKeyboardButton(text="⬅️ Назад к корзине", callback_data="back_to_cart")
    ])

    await callback_query.message.edit_text(
        "Выберите товар для редактирования:",
        reply_markup=keyboard
    )


@dp.callback_query(F.data == "back_to_cart")
async def back_to_cart(callback_query: types.CallbackQuery, state: FSMContext):
    await state.clear()
    user_id = callback_query.from_user.id

    if user_id not in user_carts or not user_carts[user_id]:
        await callback_query.message.edit_text("Ваша корзина пуста!")
        return

    cart_text = "🛒 Ваша корзина:\n\n"
    total = 0

    for i, item in enumerate(user_carts[user_id], 1):
        unit = item.get('unit', 'кг')
        cart_text += f"{i}. {item['name']}\n"
        cart_text += f"   {item['quantity']} {unit} × {item['price']} руб = {item['total']} руб\n\n"
        total += item['total']

    cart_text += f"💰 Итого: {total} руб"

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📦 Оформить заказ", callback_data="buy_del")],
        [InlineKeyboardButton(text="🗑️ Очистить корзину", callback_data="clear_cart")],
        [InlineKeyboardButton(text="✏️ Редактировать корзину", callback_data="edit_cart")]
    ])

    await callback_query.message.edit_text(cart_text, reply_markup=keyboard)


@dp.callback_query(F.data.startswith("edit_item_"))
async def edit_cart_item(callback_query: types.CallbackQuery, state: FSMContext):
    try:
        item_index = int(callback_query.data.split('_')[2])
        user_id = callback_query.from_user.id

        if user_id not in user_carts or item_index >= len(user_carts[user_id]):
            await callback_query.answer("Товар не найден")
            return

        item = user_carts[user_id][item_index]
        is_piece_product = item['id'] in piece_products
        unit = "шт" if is_piece_product else "кг"

        await state.update_data(
            item_index=item_index,
            current_quantity=item['quantity'],
            is_piece_product=is_piece_product,
            unit=unit
        )

        # Создаем клавиатуру для редактирования количества
        quantity_keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="➖", callback_data="edit_decrease"),
                InlineKeyboardButton(text=f"{item['quantity']} {unit}",
                                     callback_data=f"edit_quantity_{item['quantity']}"),
                InlineKeyboardButton(text="➕", callback_data="edit_increase")
            ],
            [
                InlineKeyboardButton(text="✅ Сохранить", callback_data="edit_save"),
                InlineKeyboardButton(text="🗑️ Удалить", callback_data="edit_delete"),
                InlineKeyboardButton(text="❌ Отмена", callback_data="edit_cancel")
            ]
        ])

        await callback_query.message.edit_text(
            f"Редактирование: {item['name']}\n\n"
            f"Текущее количество: {item['quantity']} {unit}\n"
            f"Цена за {unit}: {item['price']} руб\n"
            f"Текущая сумма: {item['total']} руб",
            reply_markup=quantity_keyboard
        )

        await state.set_state(EditCartStates.editing_item)

    except (ValueError, IndexError):
        await callback_query.answer("Ошибка при редактировании")


@dp.callback_query(EditCartStates.editing_item, F.data == "edit_increase")
async def edit_increase_quantity(callback_query: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    current_quantity = data.get('current_quantity', 1)
    is_piece_product = data.get('is_piece_product', False)
    new_quantity = current_quantity + 1

    # Для поштучных товаров ограничение 50 штук, для весовых - 20 кг
    max_quantity = 50 if is_piece_product else 20

    if new_quantity > max_quantity:
        unit = "шт" if is_piece_product else "кг"
        await callback_query.answer(f"Максимальное количество - {max_quantity} {unit}")
        return

    await state.update_data(current_quantity=new_quantity)
    await update_edit_quantity_message(callback_query, data, new_quantity)


@dp.callback_query(EditCartStates.editing_item, F.data == "edit_decrease")
async def edit_decrease_quantity(callback_query: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    current_quantity = data.get('current_quantity', 1)
    new_quantity = current_quantity - 1

    if new_quantity < 1:
        await callback_query.answer("Минимальное количество - 1")
        return

    await state.update_data(current_quantity=new_quantity)
    await update_edit_quantity_message(callback_query, data, new_quantity)


async def update_edit_quantity_message(callback_query: types.CallbackQuery, data: dict, quantity: int):
    user_id = callback_query.from_user.id
    item_index = data.get('item_index')
    is_piece_product = data.get('is_piece_product', False)
    unit = "шт" if is_piece_product else "кг"

    if user_id not in user_carts or item_index >= len(user_carts[user_id]):
        await callback_query.answer("Товар не найден")
        return

    item = user_carts[user_id][item_index]
    total = item['price'] * quantity

    quantity_keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="➖", callback_data="edit_decrease"),
            InlineKeyboardButton(text=f"{quantity} {unit}", callback_data=f"edit_quantity_{quantity}"),
            InlineKeyboardButton(text="➕", callback_data="edit_increase")
        ],
        [
            InlineKeyboardButton(text="✅ Сохранить", callback_data="edit_save"),
            InlineKeyboardButton(text="🗑️ Удалить", callback_data="edit_delete"),
            InlineKeyboardButton(text="❌ Отмена", callback_data="edit_cancel")
        ]
    ])

    await callback_query.message.edit_text(
        f"Редактирование: {item['name']}\n\n"
        f"Текущее количество: {quantity} {unit}\n"
        f"Цена за {unit}: {item['price']} руб\n"
        f"Сумма: {total} руб",
        reply_markup=quantity_keyboard
    )


@dp.callback_query(EditCartStates.editing_item, F.data.startswith("edit_quantity_"))
async def edit_set_specific_quantity(callback_query: types.CallbackQuery, state: FSMContext):
    try:
        quantity = int(callback_query.data.split('_')[2])
        data = await state.get_data()
        is_piece_product = data.get('is_piece_product', False)

        # Проверяем ограничения в зависимости от типа товара
        max_quantity = 50 if is_piece_product else 20
        if quantity < 1 or quantity > max_quantity:
            unit = "шт" if is_piece_product else "кг"
            await callback_query.answer(f"Количество должно быть от 1 до {max_quantity} {unit}")
            return

        await state.update_data(current_quantity=quantity)
        await update_edit_quantity_message(callback_query, data, quantity)

    except (ValueError, IndexError):
        await callback_query.answer("Ошибка при установке количества")


@dp.callback_query(EditCartStates.editing_item, F.data == "edit_save")
async def edit_save_quantity(callback_query: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    user_id = callback_query.from_user.id
    item_index = data.get('item_index')
    new_quantity = data.get('current_quantity', 1)

    if user_id not in user_carts or item_index >= len(user_carts[user_id]):
        await callback_query.answer("Товар не найден")
        await state.clear()
        return

    # Обновляем количество и общую сумму
    user_carts[user_id][item_index]['quantity'] = new_quantity
    user_carts[user_id][item_index]['total'] = user_carts[user_id][item_index]['price'] * new_quantity

    await callback_query.answer("✅ Количество обновлено")
    await state.clear()

    # Возвращаемся к редактированию корзины
    await edit_cart(callback_query)


@dp.callback_query(EditCartStates.editing_item, F.data == "edit_delete")
async def edit_delete_item(callback_query: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    user_id = callback_query.from_user.id
    item_index = data.get('item_index')

    if user_id not in user_carts or item_index >= len(user_carts[user_id]):
        await callback_query.answer("Товар не найден")
        await state.clear()
        return

    # Удаляем товар из корзины
    deleted_item = user_carts[user_id].pop(item_index)

    await callback_query.answer(f"🗑️ {deleted_item['name']} удален из корзины")
    await state.clear()

    # Если корзина пуста, возвращаемся в главное меню
    if not user_carts[user_id]:
        await callback_query.message.edit_text(
            "Ваша корзина пуста!",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="⬅️ В главное меню", callback_data="back_to_main_menu")
            ]])
        )
    else:
        # Возвращаемся к редактированию корзины
        await edit_cart(callback_query)


@dp.callback_query(EditCartStates.editing_item, F.data == "edit_cancel")
async def edit_cancel(callback_query: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await callback_query.answer("Редактирование отменено")

    # Возвращаемся к редактированию корзины
    await edit_cart(callback_query)


@dp.callback_query(F.data == "back_to_main_menu")
async def back_to_main_menu_from_edit(callback_query: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await callback_query.message.answer(
        "Главное меню:",
        reply_markup=make_main_keyboard()
    )


@dp.callback_query(F.data == "clear_cart")
async def clear_cart(callback_query: types.CallbackQuery):
    user_id = callback_query.from_user.id
    if user_id in user_carts:
        user_carts[user_id] = []
    await callback_query.message.edit_text("Ваша корзина очищена!")


# Обновляем обработчики оформления заказа для работы с количеством
@dp.callback_query(F.data == "buy_del")
async def start_checkout_from_cart(callback_query: types.CallbackQuery, state: FSMContext):
    user_id = callback_query.from_user.id

    if user_id not in user_carts or not user_carts[user_id]:
        await callback_query.answer("Ваша корзина пуста!", show_alert=True)
        return

    await state.clear()
    await state.set_state(OrderStates.waiting_for_name)
    await callback_query.message.answer(
        "Введите ваше имя:",
        reply_markup=ReplyKeyboardRemove()
    )



# ===================== ОФОРМЛЕНИЕ ЗАКАЗА =====================

@dp.message(F.text == "📦 Оформить заказ")
async def start_checkout(message: types.Message, state: FSMContext):
    await state.clear()  # Очищаем предыдущие данные
    await state.set_state(OrderStates.waiting_for_name)
    await message.answer(
        "Введите ваше имя:",
        reply_markup=ReplyKeyboardRemove()  # Удаляем клавиатуру
    )


@dp.message(OrderStates.waiting_for_name)
async def process_name(message: types.Message, state: FSMContext):
    await state.update_data(customer_name=message.text)
    await state.set_state(OrderStates.waiting_for_phone)
    await message.answer("Введите ваш телефон:")


@dp.message(OrderStates.waiting_for_phone)
async def process_phone(message: types.Message, state: FSMContext):
    await state.update_data(customer_phone=message.text)
    await state.set_state(OrderStates.waiting_for_address)
    await message.answer("Введите адрес доставки:")


@dp.message(OrderStates.waiting_for_address)
async def process_address(message: types.Message, state: FSMContext):
    await state.update_data(customer_address=message.text)
    await state.set_state(OrderStates.waiting_for_confirmation)

    data = await state.get_data()
    confirm_kb = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="✅ Да, все верно")],
            [KeyboardButton(text="❌ Отменить")]
        ],
        resize_keyboard=True
    )

    await message.answer(
        f"Проверьте данные:\n"
        f"Имя: {data['customer_name']}\n"
        f"Телефон: {data['customer_phone']}\n"
        f"Адрес: {message.text}\n\n"
        f"Все верно?",
        reply_markup=confirm_kb
    )


@dp.message(F.text == "✅ Да, все верно", OrderStates.waiting_for_confirmation)
async def confirm_data(message: types.Message, state: FSMContext):
    user_id = message.from_user.id

    if user_id not in user_carts or not user_carts[user_id]:
        await message.answer("Ваша корзина пуста!")
        return

    # Формируем предварительный просмотр заказа с правильными единицами
    order_preview = "📋 Предварительный просмотр заказа:\n\n"
    total_rub = 0

    for item in user_carts[user_id]:
        unit = item.get('unit', 'кг')
        order_preview += f"- {item['name']}: {item['quantity']} {unit} × {item['price']} руб = {item['total']} руб\n"
        total_rub += item['total']

    order_preview += f"\n💰 Итого: {total_rub} руб"

    payment_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="💳 Перевод на карту", callback_data="payment_online"),
                InlineKeyboardButton(text="💰 Наличные", callback_data="payment_cash")
            ]
        ]
    )

    await message.answer(
        f"{order_preview}\n\nВыберите способ оплаты:",
        reply_markup=payment_kb
    )
    await state.set_state(OrderStates.waiting_for_payment)


@dp.message(F.text == "❌ Отменить")
async def cancel_checkout_from_any_state(message: types.Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state and current_state.startswith("OrderStates"):
        await state.clear()
        await message.answer(
            "Оформление заказа отменено.",
            reply_markup=make_main_keyboard()
        )


@dp.callback_query(F.data.startswith("payment_"), OrderStates.waiting_for_payment)
async def process_payment(callback_query: types.CallbackQuery, state: FSMContext):
    logger.info(f"Обработка выбора способа оплаты пользователем {callback_query.from_user.id}")
    payment_method = callback_query.data.split('_')[1]
    user_id = callback_query.from_user.id

    if user_id not in user_carts or not user_carts[user_id]:
        await callback_query.answer("Ваша корзина пуста!", show_alert=True)
        return

    # Получаем данные о пользователе
    data = await state.get_data()
    name = data.get('customer_name', 'Не указано')
    phone = data.get('customer_phone', 'Не указан')
    address = data.get('customer_address', 'Не указан')

    await state.update_data(payment_method=payment_method)
    total_rub = sum(item['total'] for item in user_carts[user_id])

    # Формируем детали заказа с правильными единицами измерения
    order_details = "🛒 Ваш заказ:\n"
    for item in user_carts[user_id]:
        unit = item.get('unit', 'кг')  # Получаем единицу измерения
        order_details += f"- {item['name']}: {item['quantity']} {unit} × {item['price']} руб = {item['total']} руб\n"

    order_details += (
            f"\n💰 Итого: {total_rub} руб\n\n" +
            f"👤 Имя: {name}\n" +
            f"📱 Телефон: {phone}\n" +
            f"🏠 Адрес: {address}\n\n" +
            f"💳 Способ оплаты: {'Перевод на карту' if payment_method == 'online' else 'Наличными'}"
    )

    confirm_keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Подтвердить", callback_data="confirm_order"),
            InlineKeyboardButton(text="❌ Отказаться", callback_data="cancel_order")
        ]
    ])

    try:
        await callback_query.message.delete()
    except Exception as e:
        logger.error(f"Не удалось удалить сообщение: {e}")

    await callback_query.message.answer(
        f"{order_details}\n\nВы хотите оформить этот заказ?",
        reply_markup=confirm_keyboard
    )


@dp.callback_query(F.data == "confirm_order", OrderStates.waiting_for_payment)
async def confirm_order(callback_query: types.CallbackQuery, state: FSMContext):
    user_id = callback_query.from_user.id
    data = await state.get_data()
    payment_method = data.get("payment_method")
    name = data.get('customer_name', 'Не указано')
    phone = data.get('customer_phone', 'Не указан')
    address = data.get('customer_address', 'Не указан')

    if user_id not in user_carts or not user_carts[user_id]:
        await callback_query.answer("Ваша корзина пуста!", show_alert=True)
        return

    # Расчет общей суммы
    total_rub = sum(item['total'] for item in user_carts[user_id])
    total_kop = int(round(total_rub * 100))

    if total_kop < 100:
        await callback_query.answer("Минимальная сумма заказа 1 рубль", show_alert=True)
        return
    elif total_kop > 10000000:
        await callback_query.answer("Максимальная сумма заказа 100 000 рублей", show_alert=True)
        return

    # Формируем детали заказа с правильными единицами измерения
    order_details = "🛒 Состав заказа:\n"
    for item in user_carts[user_id]:
        unit = item.get('unit', 'кг')  # Получаем единицу измерения
        order_details += f"- {item['name']}: {item['quantity']} {unit} × {item['price']} руб = {item['total']} руб\n"

    order_details += f"\n💰 Итого: {total_rub} руб\n\n" + \
                     f"👤 Имя: {name}\n" + \
                     f"📱 Телефон: {phone}\n" + \
                     f"🏠 Адрес: {address}"

    # Логирование и уведомления
    log_order(callback_query.from_user, order_details)
    await notify_managers(
        user=callback_query.from_user,
        order_details=order_details,
        payment_method="Перевод на карту" if payment_method == "online" else "Наличными",
        customer_name=name,
        customer_phone=phone,
        customer_address=address
    )

    # Очищаем корзину после успешного оформления
    user_carts[user_id] = []

    await callback_query.message.answer(
        "✅ Заказ оформлен! Менеджер свяжется с вами для уточнения деталей.",
        reply_markup=make_main_keyboard()
    )
    await state.clear()


@dp.callback_query(F.data == "cancel_order", OrderStates.waiting_for_payment)
async def cancel_order(callback_query: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await callback_query.message.answer(
        "Оформление заказа отменено.",
        reply_markup=make_main_keyboard()
    )


# ===================== УТИЛИТЫ =====================

async def notify_managers(user: types.User, order_details: str, payment_method: str,
                          customer_name: str, customer_phone: str, customer_address: str):
    notification_text = (
        "🛎 *Новый заказ!*\n\n"
        f"🆔 TG ID: {user.id} (@{user.username if user.username else 'нет'})\n"
        f"💳 Способ оплаты: {payment_method}\n\n"
        f"📦 *Состав заказа:*\n{order_details}\n\n"
        "⚠️ Требуется обработать заказ!"
    )

    # Создаем клавиатуру только если у пользователя есть username
    keyboard = None
    if user.username:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text="📞 Связаться с клиентом",
                url=f"https://t.me/{user.username}"
            )]
        ])
    else:
        notification_text += f"\n\nДля связи используйте ID: {user.id}"

    for chat_id in MANAGER_CHAT_IDS:
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=notification_text,
                parse_mode="Markdown",
                reply_markup=keyboard
            )
        except Exception as e:
            logging.error(f"Ошибка при отправке уведомления менеджеру {chat_id}: {e}")


def log_order(user: types.User, order_details: str):
    with open("orders_log.txt", "a", encoding="utf-8") as f:
        f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"Клиент: {user.full_name} (ID: {user.id})\n")
        f.write(f"{order_details}\n")
        f.write("-" * 50 + "\n")

# ===================== ОТЛАДОЧНЫЕ ОБРАБОТЧИКИ =====================

@dp.message(Command("state"))
async def debug_state(message: types.Message, state: FSMContext):
    current_state = await state.get_state()
    data = await state.get_data()

    state_name = "None" if current_state is None else current_state.split(":")[1]

    debug_info = (
        f"🔹 Текущее состояние: {state_name}\n"
        f"🔹 Данные состояния:\n"
    )

    for key, value in data.items():
        debug_info += f"   - {key}: {value}\n"

    await message.answer(debug_info)

# ===================== ЗАПУСК БОТА =====================

async def main():
    await dp.start_polling(bot)


if __name__ == '__main__':
    asyncio.run(main())