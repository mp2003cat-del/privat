import asyncio
import logging
from datetime import datetime, timedelta
import aiosqlite
from aiogram import Bot, Dispatcher, types, F
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

# --- НАСТРОЙКИ ---
TOKEN = "8780983704:AAFzzWNG_ZHO3xi0t_17Cur-FB89zcIu_jQS"
ADMIN_ID = 8002231512
PROXY_URL = 'http://proxy.example.com:8080' # Замените на реальный URL вашего прокси

logging.basicConfig(level=logging.INFO)
session = AiohttpSession(proxy=PROXY_URL)
bot = Bot(token=TOKEN, session=session)
dp = Dispatcher()

# --- СОСТОЯНИЯ (FSM) ---
class AdminStates(StatesGroup):
    topup_id = State()
    topup_amount = State()
    promo_name = State()
    promo_reward = State()
    promo_limit = State()

class UserStates(StatesGroup):
    sending_skin = State()

# --- БАЗА ДАННЫХ ---
async def init_db():
    async with aiosqlite.connect("bot_data.db") as db:
        await db.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, balance INTEGER DEFAULT 0, expiry_date TEXT DEFAULT NULL)")
        await db.execute("CREATE TABLE IF NOT EXISTS promos (code TEXT PRIMARY KEY, reward INTEGER, remaining_uses INTEGER)")
        await db.commit()

async def get_user(user_id):
    async with aiosqlite.connect("bot_data.db") as db:
        async with db.execute("SELECT balance, expiry_date FROM users WHERE user_id = ?", (user_id,)) as cursor:
            row = await cursor.fetchone()
            if row: return row
            await db.execute("INSERT INTO users (user_id) VALUES (?)", (user_id,))
            await db.commit()
            return (0, None)

# --- ГЛАВНОЕ МЕНЮ ---
def main_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="💰 Баланс", callback_data="balance")
    kb.button(text="💎 Купить приват", callback_data="buy_private")
    kb.button(text="🎨 Предложить скин", callback_data="offer_skin")
    kb.button(text="ℹ️ Информация", callback_data="info")
    kb.adjust(2)
    return kb.as_markup()

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await get_user(message.from_user.id)
    await message.answer("👋 Добро пожаловать! Выберите раздел в меню:", reply_markup=main_kb())

# --- 1) БАЛАНС ---
@dp.callback_query(F.data == "balance")
async def call_balance(call: types.CallbackQuery):
    balance, expiry = await get_user(call.from_user.id)
    status = f"✅ До {datetime.fromisoformat(expiry).strftime('%d.%m %H:%M')}" if expiry else "❌ Не активен"
    text = f"👤 ID: `{call.from_user.id}`\n💰 Баланс: **{balance} G**\n💎 Приват: {status}\n\nЧтобы пополнить, используйте промокод или обратитесь к админу."
    await call.message.edit_text(text, parse_mode="Markdown", reply_markup=main_kb())

# --- 2) КУПИТЬ ПРИВАТ ---
@dp.callback_query(F.data == "buy_private")
async def buy_menu(call: types.CallbackQuery):
    kb = InlineKeyboardBuilder()
    tariffs = {99: 1, 189: 2, 339: 5, 599: 7, 1099: 14}
    for p, d in tariffs.items():
        kb.button(text=f"{d} дн. — {p} G", callback_data=f"pay_{p}_{d}")
    kb.adjust(1).button(text="⬅️ Назад", callback_data="back")
    await call.message.edit_text("🛒 Выберите срок подписки:", reply_markup=kb.as_markup())

@dp.callback_query(F.data.startswith("pay_"))
async def process_payment(call: types.CallbackQuery):
    _, price, days = call.data.split("_")
    price, days = int(price), int(days)
    balance, expiry = await get_user(call.from_user.id)
    
    if balance < price:
        await call.answer("❌ Недостаточно голды!", show_alert=True)
        return

    now = datetime.now()
    new_expiry = (datetime.fromisoformat(expiry) if expiry and datetime.fromisoformat(expiry) > now else now) + timedelta(days=days)

    async with aiosqlite.connect("bot_data.db") as db:
        await db.execute("UPDATE users SET balance = balance - ?, expiry_date = ? WHERE user_id = ?", (price, new_expiry.isoformat(), call.from_user.id))
        await db.commit()
    await call.message.edit_text(f"✅ Готово! Приват до: {new_expiry.strftime('%d.%m.%Y %H:%M')}", reply_markup=main_kb())

# --- 3) ПРЕДЛОЖИТЬ СКИН ---
@dp.callback_query(F.data == "offer_skin")
async def offer_skin(call: types.CallbackQuery, state: FSMContext):
    await state.set_state(UserStates.sending_skin)
    await call.message.answer("📸 Отправьте фото скина для буста:")

@dp.message(UserStates.sending_skin, F.photo)
async def skin_received(message: types.Message, state: FSMContext):
    await bot.send_photo(ADMIN_ID, message.photo[-1].file_id, caption=f"📥 Новый скин!\nОт: `{message.from_user.id}`", parse_mode="Markdown")
    await message.answer("✅ Скин отправлен администратору!", reply_markup=main_kb())
    await state.clear()

# --- 4) ИНФОРМАЦИЯ (Кнопка, которую ты искал) ---
@dp.callback_query(F.data == "info")
async def info_btn(call: types.CallbackQuery):
    text = (
        "ℹ️ **Информация о боте**\n\n"
        "Здесь ты можешь купить приватный доступ к нашему каналу.\n"
        "1. Пополни баланс у админа.\n"
        "2. Выбери срок подписки.\n"
        "3. Получи ссылку автоматически.\n\n"
        "По всем вопросам: @твой_ник"
    )
    await call.message.edit_text(text, parse_mode="Markdown", reply_markup=main_kb())

@dp.callback_query(F.data == "back")
async def back_to_menu(call: types.CallbackQuery):
    await call.message.edit_text("Главное меню:", reply_markup=main_kb())

# --- АДМИНКА И ПРОМОКОДЫ ---
@dp.message(Command("promo")) # Команда для юзеров: /promo КОД
async def use_promo(message: types.Message):
    code = message.text.replace("/promo ", "").strip().upper()
    async with aiosqlite.connect("bot_data.db") as db:
        async with db.execute("SELECT reward, remaining_uses FROM promos WHERE code = ?", (code,)) as cur:
            res = await cur.fetchone()
            if res and res[1] > 0:
                await db.execute("UPDATE promos SET remaining_uses = remaining_uses - 1 WHERE code = ?", (code,))
                await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (res[0], message.from_user.id))
                await db.commit()
                await message.answer(f"✅ Успех! Начислено {res[0]} G")
            else:
                await message.answer("❌ Код неверный или закончился.")

@dp.message(Command("admin"))
async def admin_panel(message: types.Message):
    if message.from_user.id != ADMIN_ID: return
    kb = InlineKeyboardBuilder().button(text="🎁 Создать промокод", callback_data="adm_promo").as_markup()
    await message.answer("🛠 Админ-панель", reply_markup=kb)

@dp.callback_query(F.data == "adm_promo")
async def adm_promo(call: types.CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.promo_name)
    await call.message.answer("Введите название кода (например: FREE100):")

@dp.message(AdminStates.promo_name)
async def adm_p_name(message: types.Message, state: FSMContext):
    await state.update_data(name=message.text.upper())
    await state.set_state(AdminStates.promo_reward)
    await message.answer("Сколько голды даст код?")

@dp.message(AdminStates.promo_reward)
async def adm_p_rew(message: types.Message, state: FSMContext):
    await state.update_data(reward=int(message.text))
    await state.set_state(AdminStates.promo_limit)
    await message.answer("Сколько человек могут его активировать?")

@dp.message(AdminStates.promo_limit)
async def adm_p_lim(message: types.Message, state: FSMContext):
    data = await state.get_data()
    async with aiosqlite.connect("bot_data.db") as db:
        await db.execute("INSERT INTO promos VALUES (?, ?, ?)", (data['name'], data['reward'], int(message.text)))
        await db.commit()
    await message.answer(f"✅ Промокод {data['name']} на {data['reward']} G создан!")
    await state.clear()

async def main():
    await init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
