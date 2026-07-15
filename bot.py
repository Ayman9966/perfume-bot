import asyncio
import random
import string
import logging
import json
import os
from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

# For Render health check server
import aiohttp
from aiohttp import web

# ============ CONFIG ============
# Read from environment variables (set these in Render dashboard)
TOKEN = os.environ.get("BOT_TOKEN", "")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))

# Validate required env vars
if not TOKEN:
    raise ValueError("BOT_TOKEN environment variable is required!")
if not ADMIN_ID:
    raise ValueError("ADMIN_ID environment variable is required!")

PARTNER_BASE = "https://d-perfu.vercel.app/partner/"
REFERRAL_BASE = "https://d-perfu.vercel.app/?ref="

BACKUP_FOLDER = "bot_backups"
DATA_FILE = "bot_data.json"

# ============ LOGGING ============
logging.basicConfig(level=logging.INFO)

# ============ BOT SETUP ============
bot = Bot(token=TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# ============ DATA STORAGE ============
users = {}
withdrawal_requests = {}
broadcast_messages = {}

# ============ BACKUP & RESTORE FUNCTIONS ============
def ensure_backup_folder():
    if not os.path.exists(BACKUP_FOLDER):
        os.makedirs(BACKUP_FOLDER)

def save_data():
    ensure_backup_folder()
    data = {
        'users': users,
        'withdrawal_requests': withdrawal_requests,
        'broadcast_messages': broadcast_messages,
    }
    with open(DATA_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def load_data():
    global users, withdrawal_requests, broadcast_messages
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            users = {int(k): v for k, v in data.get('users', {}).items()}
            withdrawal_requests = data.get('withdrawal_requests', {})
            broadcast_messages = {int(k): v for k, v in data.get('broadcast_messages', {}).items()}

def create_backup():
    ensure_backup_folder()
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    backup_file = os.path.join(BACKUP_FOLDER, f"backup_{timestamp}.json")
    data = {
        'users': users,
        'withdrawal_requests': withdrawal_requests,
        'broadcast_messages': broadcast_messages,
        'backup_time': timestamp
    }
    with open(backup_file, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return backup_file

def restore_backup(backup_file):
    global users, withdrawal_requests, broadcast_messages
    with open(backup_file, 'r', encoding='utf-8') as f:
        data = json.load(f)
        users = {int(k): v for k, v in data.get('users', {}).items()}
        withdrawal_requests = data.get('withdrawal_requests', {})
        broadcast_messages = {int(k): v for k, v in data.get('broadcast_messages', {}).items()}
    save_data()

load_data()

# ============ STATES ============
class Registration(StatesGroup):
    waiting_name = State()
    waiting_phone = State()

class Withdrawal(StatesGroup):
    choose_method = State()
    enter_account = State()

class Broadcast(StatesGroup):
    waiting_message = State()

class BroadcastDelete(StatesGroup):
    waiting_confirm = State()

class SupportTicket(StatesGroup):
    waiting_issue = State()
    waiting_whatsapp = State()

# ============ HELPER FUNCTIONS ============
def generate_code(chat_id):
    letters = ''.join(random.choices(string.ascii_uppercase, k=4))
    return f"{letters}{chat_id}"

def get_main_inline_kb(is_admin=False):
    kb = [
        [InlineKeyboardButton(text="📦 روابطي", callback_data="show_links")],
        [InlineKeyboardButton(text="💰 طلب سحب", callback_data="withdraw_request")],
        [InlineKeyboardButton(text="📞 تواصل معنا", callback_data="contact")],
    ]
    if is_admin:
        kb.append([InlineKeyboardButton(text="🔧 لوحة الأدمن", callback_data="admin_panel")])
    return InlineKeyboardMarkup(inline_keyboard=kb)

def get_admin_inline_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📋 طلبات السحب", callback_data="admin_withdrawals"), InlineKeyboardButton(text="📊 الإحصائيات", callback_data="admin_stats")],
        [InlineKeyboardButton(text="⬅️ رجوع", callback_data="back_to_main")],
    ])

def get_welcome_inline_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛍️ شوف المنتجات", url="https://d-perfu.vercel.app/"), InlineKeyboardButton(text="📝 سجل دلوقتي", callback_data="register")],
        [InlineKeyboardButton(text="📞 تواصل معنا", callback_data="contact")],
    ])

def get_links_inline_kb(code):
    partner_url = PARTNER_BASE + code
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📋 نسخ الكود", callback_data="copy_code:" + code), InlineKeyboardButton(text="🔗 نسخ لينك التسويق", callback_data="copy_ref:" + code)],
        [InlineKeyboardButton(text="📊 فتح لوحة التحكم", url=partner_url), InlineKeyboardButton(text="💰 طلب سحب", callback_data="withdraw_request")],
        [InlineKeyboardButton(text="📞 تواصل معنا", callback_data="contact")],
    ])

def get_success_inline_kb(code):
    partner_url = PARTNER_BASE + code
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📋 نسخ الكود", callback_data="copy_code:" + code), InlineKeyboardButton(text="🔗 نسخ لينك التسويق", callback_data="copy_ref:" + code)],
        [InlineKeyboardButton(text="📊 فتح لوحة التحكم", url=partner_url), InlineKeyboardButton(text="💰 طلب سحب", callback_data="withdraw_request")],
        [InlineKeyboardButton(text="📞 تواصل معنا", callback_data="contact")],
    ])

def get_payment_inline_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📱 Vodafone Cash / Wallet", callback_data="withdraw:wallet"), InlineKeyboardButton(text="💳 Instapay", callback_data="withdraw:instapay")],
        [InlineKeyboardButton(text="⬅️ رجوع", callback_data="back_to_main")],
    ])

def get_admin_action_inline_kb(request_id):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ تم التحويل", callback_data="approve:" + request_id), InlineKeyboardButton(text="❌ رفض", callback_data="reject:" + request_id)],
    ])

def get_back_inline_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ رجوع للقائمة", callback_data="back_to_main")],
    ])

# ============ DAILY BACKUP TASK ============
async def daily_backup_task():
    while True:
        now = datetime.now()
        next_midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        wait_seconds = (next_midnight - now).total_seconds()
        await asyncio.sleep(wait_seconds)
        try:
            backup_file = create_backup()
            # Send the actual backup file attached
            await bot.send_document(
                ADMIN_ID,
                document=types.FSInputFile(backup_file),
                caption="✅ Backup daily created!\nFile: " + backup_file
            )
            logging.info(f"Daily backup sent: {backup_file}")
        except Exception as e:
            logging.error("Backup error: " + str(e))

# ============ REFRESH MAIN MESSAGE TASK ============
async def refresh_main_message_after_24h(user_id):
    """After 24 hours, delete old main message and send fresh one at bottom of chat."""
    await asyncio.sleep(86400)  # 24 hours = 86400 seconds
    user = users.get(user_id)
    if not user:
        logging.error(f"User {user_id} not found for refresh")
        return
    old_msg_id = user.get("main_msg_id")
    if old_msg_id:
        try:
            await bot.delete_message(user_id, old_msg_id)
            logging.info(f"Deleted old main message {old_msg_id} for user {user_id}")
        except Exception as e:
            logging.error(f"Failed to delete old main message: {e}")
    partner_url = PARTNER_BASE + user["code"]
    referral_url = REFERRAL_BASE + user["code"]
    main_msg = (
        "👋 مرحبا بك مجددا " + user["name"] + "!\n\n"
        "👤 بياناتك:\n"
        "• الاسم: " + user["name"] + "\n"
        "• الموبايل: " + user["phone"] + "\n"
        "• الكود: " + user["code"] + "\n"
        "• تاريخ التسجيل: " + user.get("registered_at", "غير معروف") + "\n\n"
        "🎁 الكود الخاص بيك:\n"
        "🔑 " + user["code"] + "\n\n"
        "🔗 لينك التسويق (Referral):\n" + referral_url + "\n\n"
        "📊 لوحة التحكم:\n" + partner_url + "\n\n"
        "📖 شرح الروابط:\n\n"
        "🔑 الكود: هو معرفك الفريد اللي بيستخدم في تتبع مبيعاتك\n"
        "🔗 لينك التسويق: شارك اللينك ده مع اي حد - كل ما حد يشتري من خلاله بتاخد عمولتك\n"
        "📊 لوحة التحكم: شوف احصائياتك، مبيعاتك، والفلوس اللي كسبتها\n\n"
        "💡 نصيحة: انسخ اللينك وشاركه على فيسبوك، واتساب، او اي مكان!"
    )
    try:
        sent_msg = await bot.send_message(user_id, main_msg, reply_markup=get_links_inline_kb(user["code"]))
        users[user_id]["main_msg_id"] = sent_msg.message_id
        save_data()
        logging.info(f"Refreshed main message for user {user_id}")
    except Exception as e:
        logging.error(f"Failed to refresh main message: {e}")

# ============ WELCOME & INFO ============
@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    chat_id = message.chat.id

    if chat_id in users:
        user = users[chat_id]
        partner_url = PARTNER_BASE + user["code"]
        referral_url = REFERRAL_BASE + user["code"]

        welcome_back = (
            "👋 مرحبا بك مجددا " + user["name"] + "!\n\n"
            "👤 بياناتك:\n"
            "• الاسم: " + user["name"] + "\n"
            "• الموبايل: " + user["phone"] + "\n"
            "• الكود: " + user["code"] + "\n"
            "• تاريخ التسجيل: " + user.get("registered_at", "غير معروف") + "\n\n"
            "🎁 الكود الخاص بيك:\n"
            "🔑 " + user["code"] + "\n\n"
            "🔗 لينك التسويق (Referral):\n" + referral_url + "\n\n"
            "📊 لوحة التحكم:\n" + partner_url + "\n\n"
            "📖 شرح الروابط:\n\n"
            "🔑 الكود: هو معرفك الفريد اللي بيستخدم في تتبع مبيعاتك\n"
            "🔗 لينك التسويق: شارك اللينك ده مع اي حد - كل ما حد يشتري من خلاله بتاخد عمولتك\n"
            "📊 لوحة التحكم: شوف احصائياتك، مبيعاتك، والفلوس اللي كسبتها\n\n"
            "💡 نصيحة: انسخ اللينك وشاركه على فيسبوك، واتساب، او اي مكان!"
        )

        sent_msg = await message.answer(welcome_back, reply_markup=get_links_inline_kb(user["code"]))
        users[chat_id]["main_msg_id"] = sent_msg.message_id
        save_data()
        return

    welcome_text = (
        "هلا بيك في D-Perfu! العطور مش بس براند، العطور معانا استثمار.\n\n"
        "نظام الافلييت بتاعنا معمول مخصوص عشانك! من غير اي راس مال، هتقدر تكسب فلوس من كل عملية شراء بتتم من خلالك.\n\n"
        "الدنيا سهلة خالص:\n"
        "هتاخد لينك وكود خاص بيك لوحدك.\n"
        "هتشير اللينك مع صحابك ومعارفك وعلى السوشيال ميديا.\n"
        "اي حد يشتري.. عمولتك في جيبك، وتقدر تسحبها في اي وقت.\n\n"
        "اتفرج على المنتجات وشوف جودة عطورنا الاول من هنا:\n"
        "https://d-perfu.vercel.app/\n\n"
        "حابب تنضم لينا وتبدأ تكسب؟ كمل خطوات التسجيل تحت.."
    )

    await message.answer(welcome_text, reply_markup=get_welcome_inline_kb())

# ============ CALLBACK HANDLERS ============
@dp.callback_query(F.data == "register")
async def cb_register(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer("يلا نسجلك!")
    bot_msg = await callback.message.answer("يلا نسجلك!\n\nاول حاجة، اكتب اسمك الكامل:")
    await state.update_data(bot_name_msg_id=bot_msg.message_id)
    await state.set_state(Registration.waiting_name)

@dp.callback_query(F.data == "contact")
async def cb_contact(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer("تواصل معنا!")

    # Delete previous message if it was a support flow
    try:
        await bot.delete_message(callback.from_user.id, callback.message.message_id)
    except Exception:
        pass

    bot_msg = await bot.send_message(
        callback.from_user.id,
        "📞 تواصل مع الدعم\n\n"
        "اكتب لنا المشكلة او الاستفسار اللي عندك:\n"
        "(ممكن تكتب تفاصيل كاملة)",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ الغاء", callback_data="back_to_main_delete")]
        ])
    )
    await state.update_data(support_msg_id=bot_msg.message_id)
    await state.set_state(SupportTicket.waiting_issue)

@dp.message(SupportTicket.waiting_issue)
async def process_support_issue(message: types.Message, state: FSMContext):
    issue_text = message.text.strip()
    if len(issue_text) < 3:
        await message.answer("لو سمحت اكتب تفاصيل اكتر:")
        return

    # Delete user's message
    try:
        await bot.delete_message(message.chat.id, message.message_id)
    except Exception:
        pass

    data = await state.get_data()

    # Delete previous bot message
    if 'support_msg_id' in data:
        try:
            await bot.delete_message(message.chat.id, data['support_msg_id'])
        except Exception:
            pass

    await state.update_data(issue=issue_text)

    bot_msg = await bot.send_message(
        message.chat.id,
        "📱 تمام!\n\n"
        "دلوقتي ارسل رقم واتسابك علشان نقدر نتواصل معاك:\n"
        "(مثلا: 01234567890)",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ الغاء", callback_data="back_to_main_delete")]
        ])
    )
    await state.update_data(support_msg_id=bot_msg.message_id)
    await state.set_state(SupportTicket.waiting_whatsapp)

@dp.message(SupportTicket.waiting_whatsapp)
async def process_support_whatsapp(message: types.Message, state: FSMContext):
    whatsapp = message.text.strip()

    # Basic validation
    if not whatsapp.replace("+", "").replace(" ", "").isdigit() or len(whatsapp) < 8:
        await message.answer("رقم واتساب مش صحيح، جرب تاني:")
        return

    # Delete user's message
    try:
        await bot.delete_message(message.chat.id, message.message_id)
    except Exception:
        pass

    data = await state.get_data()
    issue_text = data.get('issue', 'لا يوجد تفاصيل')

    # Delete previous bot message
    if 'support_msg_id' in data:
        try:
            await bot.delete_message(message.chat.id, data['support_msg_id'])
        except Exception:
            pass

    # Send confirmation to user
    confirm_msg = await bot.send_message(
        message.chat.id,
        "✅ تم استلام طلبك بنجاح!\n\n"
        "📋 المشكلة: " + issue_text + "\n"
        "📱 واتساب: " + whatsapp + "\n\n"
        "هنرد عليك في اقرب وقت ان شاء الله 🙏"
    )

    # Send to admin
    user = users.get(message.chat.id)
    user_name = user['name'] if user else 'Unknown'
    user_phone = user['phone'] if user else 'N/A'

    admin_text = (
        "🎫 تيكت دعم جديد!\n\n"
        "👤 المستخدم: " + user_name + "\n"
        "📱 موبايل المسجل: " + user_phone + "\n"
        "🆔 ID: " + str(message.chat.id) + "\n\n"
        "📋 المشكلة:\n"
        "------------------------------\n"
        + issue_text + "\n"
        "------------------------------\n\n"
        "📱 واتساب للتواصل: " + whatsapp + "\n\n"
        "الوقت: " + datetime.now().strftime("%Y-%m-%d %H:%M")
    )

    try:
        await bot.send_message(ADMIN_ID, admin_text)
    except Exception as e:
        logging.error(f"Failed to send support ticket to admin: {e}")

    # Auto-delete confirmation after 5 seconds
    await asyncio.sleep(5)
    try:
        await bot.delete_message(message.chat.id, confirm_msg.message_id)
    except Exception:
        pass

    await state.clear()

@dp.callback_query(F.data == "back_to_main")
async def cb_back_to_main(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer("رجوع للقائمة")
    await state.clear()
    chat_id = callback.from_user.id
    try:
        await bot.delete_message(chat_id, callback.message.message_id)
    except Exception:
        pass

@dp.callback_query(F.data == "back_to_main_delete")
async def cb_back_to_main_delete(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer("رجوع للقائمة")
    chat_id = callback.from_user.id
    try:
        await bot.delete_message(chat_id, callback.message.message_id)
    except Exception:
        pass
    await state.clear()

@dp.callback_query(F.data == "show_links")
async def cb_show_links(callback: types.CallbackQuery):
    chat_id = callback.from_user.id
    if chat_id not in users:
        await callback.answer("لازم تسجل الاول!", show_alert=True)
        return
    await callback.answer("روابطك")
    user = users[chat_id]
    partner_url = PARTNER_BASE + user["code"]
    referral_url = REFERRAL_BASE + user["code"]
    links_text = (
        "📦 روابطك في D-Perfu\n\n"
        "👤 بياناتك:\n"
        "• الاسم: " + user["name"] + "\n"
        "• الموبايل: " + user["phone"] + "\n"
        "• الكود: " + user["code"] + "\n"
        "• تاريخ التسجيل: " + user.get("registered_at", "غير معروف") + "\n\n"
        "🎁 الكود الخاص بيك:\n"
        "🔑 " + user["code"] + "\n\n"
        "🔗 لينك التسويق (Referral):\n" + referral_url + "\n\n"
        "📊 لوحة التحكم:\n" + partner_url + "\n\n"
        "📖 شرح الروابط:\n\n"
        "🔑 الكود: هو معرفك الفريد اللي بيستخدم في تتبع مبيعاتك\n"
        "🔗 لينك التسويق: شارك اللينك ده مع اي حد - كل ما حد يشتري من خلاله بتاخد عمولتك\n"
        "📊 لوحة التحكم: شوف احصائياتك، مبيعاتك، والفلوس اللي كسبتها\n\n"
        "💡 نصيحة: انسخ اللينك وشاركه على فيسبوك، واتساب، او اي مكان!"
    )
    await callback.message.answer(links_text, reply_markup=get_links_inline_kb(user["code"]))

@dp.callback_query(F.data == "withdraw_request")
async def cb_withdraw_request(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer("طلب سحب")
    chat_id = callback.from_user.id
    if chat_id not in users:
        await callback.answer("لازم تسجل الاول!", show_alert=True)
        return
    sent_msg = await bot.send_message(
        chat_id,
        "💰 طلب سحب\n\nاختار طريقة الدفع:",
        reply_markup=get_payment_inline_kb()
    )
    await state.update_data(withdraw_msg_id=sent_msg.message_id)
    await state.set_state(Withdrawal.choose_method)

@dp.callback_query(F.data.startswith("copy_code:"))
async def cb_copy_code(callback: types.CallbackQuery):
    code = callback.data.split(":")[1]
    await callback.answer("الكود: " + code + " - انسخه من الرسالة!", show_alert=True)

@dp.callback_query(F.data.startswith("copy_ref:"))
async def cb_copy_ref(callback: types.CallbackQuery):
    code = callback.data.split(":")[1]
    url = REFERRAL_BASE + code
    await callback.answer("اللينك: " + url + " - انسخه من الرسالة!", show_alert=True)

# ============ REGISTRATION ============
@dp.message(Registration.waiting_name)
async def process_name(message: types.Message, state: FSMContext):
    name = message.text.strip()
    if len(name) < 2:
        await message.answer("الاسم قصير جدا، جرب تاني:")
        return
    data = await state.get_data()
    if 'bot_name_msg_id' in data:
        try:
            await bot.delete_message(message.chat.id, data["bot_name_msg_id"])
        except Exception:
            pass
    await state.update_data(name=name)
    await message.delete()
    msg = "تمام " + name + "!\n\nدلوقتي ارسل رقم موبايلك للتواصل:"
    bot_msg = await message.answer(msg)
    await state.update_data(bot_phone_msg_id=bot_msg.message_id)
    await state.set_state(Registration.waiting_phone)

@dp.message(Registration.waiting_phone)
async def process_phone(message: types.Message, state: FSMContext):
    phone = message.text.strip()
    if not phone.replace("+", "").replace(" ", "").isdigit() or len(phone) < 8:
        await message.answer("رقم الموبايل مش صحيح، جرب تاني:")
        return
    data = await state.get_data()
    if 'bot_phone_msg_id' in data:
        try:
            await bot.delete_message(message.chat.id, data["bot_phone_msg_id"])
        except Exception:
            pass
    if 'bot_name_msg_id' in data:
        try:
            await bot.delete_message(message.chat.id, data["bot_name_msg_id"])
        except Exception:
            pass
    await message.delete()
    name = data["name"]
    chat_id = message.chat.id
    code = generate_code(chat_id)
    users[chat_id] = {
        'name': name,
        'phone': phone,
        'code': code,
        'registered_at': datetime.now().strftime('%Y-%m-%d %H:%M'),
        'main_msg_id': None,
    }
    save_data()
    admin_notify = (
        "مسوق جديد سجل!\n\n"
        "الاسم: " + name + "\n"
        "الموبايل: " + phone + "\n"
        "الكود: " + code + "\n"
        "الوقت: " + datetime.now().strftime("%Y-%m-%d %H:%M") + "\n\n"
        "اجمالي المسجلين: " + str(len(users))
    )
    try:
        await bot.send_message(ADMIN_ID, admin_notify)
    except Exception:
        pass
    progress_msg = await message.answer("جاري انشاء حسابك...\n\n[----------] 0%")
    for i in range(1, 6):
        await asyncio.sleep(1)
        filled = "=" * i
        empty = "-" * (10 - i)
        percent = i * 20
        bar_text = "جاري انشاء حسابك...\n\n[" + filled + empty + "] " + str(percent) + "%"
        await progress_msg.edit_text(bar_text)
    await asyncio.sleep(0.5)
    await progress_msg.delete()
    partner_url = PARTNER_BASE + code
    referral_url = REFERRAL_BASE + code
    success_text = (
        "✅ تم تسجيل حسابك بنجاح في D-Perfu!\n\n"
        "👤 بياناتك:\n"
        "• الاسم: " + name + "\n"
        "• الموبايل: " + phone + "\n"
        "• تاريخ التسجيل: " + datetime.now().strftime("%Y-%m-%d %H:%M") + "\n\n"
        "🎁 الكود الخاص بيك:\n"
        "🔑 " + code + "\n\n"
        "🔗 لينك التسويق (Referral):\n" + referral_url + "\n\n"
        "📊 لوحة التحكم:\n" + partner_url + "\n\n"
        "📖 شرح الروابط:\n\n"
        "🔑 الكود:\n"
        "هو معرفك الفريد اللي بيستخدم في تتبع مبيعاتك.\n"
        "كل عميل بيستخدم الكود بتاعك، العمولة بتتسجل ليك.\n\n"
        "🔗 لينك التسويق:\n"
        "شارك اللينك ده مع اي حد - كل ما حد يشتري من خلاله بتاخد عمولتك.\n"
        "ممكن تشاركه على فيسبوك، واتساب، انستجرام، تيك توك، او اي مكان!\n\n"
        "📊 لوحة التحكم:\n"
        "شوف احصائياتك، مبيعاتك، والفلوس اللي كسبتها.\n"
        "تقدر تتابع كل حاجة من هناك.\n\n"
        "💡 نصائح للنجاح:\n"
        "• انسخ اللينك وشاركه مع صحابك ومعارفك\n"
        "• انشر على السوشيال ميديا (فيسبوك، انستجرام، تيك توك)\n"
        "• شارك الكود مع العملاء اللي بيشتروا مباشرة\n"
        "• كل ما حد يشتري من خلالك، عمولتك في جيبك!\n\n"
        "📞 للاستفسارات: اضغط تواصل معنا من القائمة"
    )
    sent_msg = await message.answer(success_text, reply_markup=get_success_inline_kb(code))
    users[chat_id]["main_msg_id"] = sent_msg.message_id
    save_data()
    await state.clear()

# ============ WITHDRAWAL SYSTEM ============
@dp.callback_query(F.data.startswith("withdraw:"))
async def choose_payment_method(callback: types.CallbackQuery, state: FSMContext):
    method = callback.data.split(":")[1]
    method_name = "Vodafone Cash / Wallet" if method == "wallet" else "Instapay"
    await callback.answer("اختارت: " + method_name)
    await state.update_data(method=method, method_name=method_name)
    data = await state.get_data()
    withdraw_msg_id = data.get("withdraw_msg_id")
    if withdraw_msg_id:
        try:
            await bot.edit_message_text(
                chat_id=callback.from_user.id,
                message_id=withdraw_msg_id,
                text=method_name + "\n\nاكتب رقم الموبايل او رقم الحساب اللي عايز تستلم عليه:",
                reply_markup=None
            )
        except Exception:
            pass
    else:
        await callback.message.answer(
            method_name + "\n\nاكتب رقم الموبايل او رقم الحساب اللي عايز تستلم عليه:"
        )
    await state.set_state(Withdrawal.enter_account)

@dp.message(Withdrawal.enter_account)
async def process_account_number(message: types.Message, state: FSMContext):
    account = message.text.strip()
    if len(account) < 5:
        await message.answer("الرقم قصير جدا، جرب تاني:")
        return
    data = await state.get_data()
    method = data["method"]
    method_name = data["method_name"]
    withdraw_msg_id = data.get("withdraw_msg_id")
    user = users[message.chat.id]
    try:
        await bot.delete_message(message.chat.id, message.message_id)
    except Exception:
        pass
    request_id = "WD" + str(message.chat.id) + str(int(asyncio.get_event_loop().time()))
    withdrawal_requests[request_id] = {
        "user_id": message.chat.id,
        "user_name": user["name"],
        "method": method_name,
        "account": account,
        "status": "pending",
        "requested_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "admin_message_id": None,
    }
    msg = (
        "✅ تم ارسال طلب السحب بنجاح!\n\n"
        "الطريقة: " + method_name + "\n"
        "الحساب: " + account + "\n\n"
        "هنراجع طلبك ونحولك الفلوس في اقرب وقت.\n"
        "هنبعتلك رسالة لما يتم التحويل"
    )
    if withdraw_msg_id:
        try:
            await bot.edit_message_text(
                chat_id=message.chat.id,
                message_id=withdraw_msg_id,
                text=msg,
                reply_markup=None
            )
            withdrawal_requests[request_id]["user_message_id"] = withdraw_msg_id
        except Exception:
            sent_msg = await message.answer(msg)
            withdrawal_requests[request_id]["user_message_id"] = sent_msg.message_id
    else:
        sent_msg = await message.answer(msg)
        withdrawal_requests[request_id]["user_message_id"] = sent_msg.message_id
    save_data()
    admin_text = (
        "طلب سحب جديد!\n\n"
        "الاسم: " + user["name"] + "\n"
        "الموبايل: " + user["phone"] + "\n"
        "الكود: " + user["code"] + "\n\n"
        "الطريقة: " + method_name + "\n"
        "الحساب: " + account + "\n\n"
        "الوقت: " + datetime.now().strftime("%Y-%m-%d %H:%M") + "\n\n"
        "اضغط تم التحويل لما تخلص التحويل"
    )
    await bot.send_message(
        ADMIN_ID,
        admin_text,
        reply_markup=get_admin_action_inline_kb(request_id)
    )
    await state.clear()

# ============ ADMIN APPROVAL ============
@dp.callback_query(F.data.startswith("approve:"))
async def approve_withdrawal(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("مش مسموح ليك!", show_alert=True)
        return
    request_id = callback.data.split(":")[1]
    if request_id not in withdrawal_requests:
        await callback.answer("الطلب مش موجود!", show_alert=True)
        return
    req = withdrawal_requests[request_id]
    if req["status"] == "completed":
        await callback.answer("تم التحويل قبل كده!", show_alert=True)
        return
    req["status"] = "completed"
    req["completed_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    try:
        if req.get("user_message_id"):
            await bot.delete_message(req["user_id"], req["user_message_id"])
    except Exception:
        pass
    completed_text = (
        "✅ تم التحويل!\n\n"
        "الاسم: " + req["user_name"] + "\n"
        "الطريقة: " + req["method"] + "\n"
        "الحساب: " + req["account"] + "\n\n"
        "تم التحويل بنجاح\n"
        "الوقت: " + req["completed_at"]
    )
    await callback.message.edit_text(completed_text)
    user_msg = (
        "✅ تم تحويل المبلغ!\n\n"
        "الطريقة: " + req["method"] + "\n"
        "الحساب: " + req["account"] + "\n\n"
        "شكرا ليك!"
    )
    try:
        await bot.send_message(req["user_id"], user_msg)
        logging.info(f"Sent approval notification to user {req['user_id']}")
    except Exception as e:
        logging.error(f"Failed to send approval notification: {e}")
    # Schedule main message refresh after 24 hours
    asyncio.create_task(refresh_main_message_after_24h(req["user_id"]))
    save_data()
    await callback.answer("تم التحويل واخطار المستخدم!")

@dp.callback_query(F.data.startswith("reject:"))
async def reject_withdrawal(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("مش مسموح ليك!", show_alert=True)
        return
    request_id = callback.data.split(":")[1]
    if request_id not in withdrawal_requests:
        await callback.answer("الطلب مش موجود!", show_alert=True)
        return
    req = withdrawal_requests[request_id]
    req["status"] = "rejected"
    try:
        if req.get("user_message_id"):
            await bot.delete_message(req["user_id"], req["user_message_id"])
    except Exception:
        pass
    rejected_text = (
        "❌ تم الرفض!\n\n"
        "الاسم: " + req["user_name"] + "\n"
        "الطريقة: " + req["method"] + "\n"
        "الحساب: " + req["account"] + "\n\n"
        "تم رفض الطلب"
    )
    await callback.message.edit_text(rejected_text)
    await bot.send_message(
        req["user_id"],
        "❌ تم رفض طلب السحب\n\n"
        "لو عندك استفسار، تواصل معانا من خلال تواصل معنا"
    )
    save_data()
    await callback.answer("تم الرفض واخطار المستخدم!")

# ============ BROADCAST COMMAND ============
@dp.message(Command("broadcast"))
async def cmd_broadcast(message: types.Message, state: FSMContext):
    if message.chat.id != ADMIN_ID:
        await message.answer("مش مسموح ليك!")
        return
    await message.answer(
        "ارسل الرسالة اللي عايز تبعتها لكل المستخدمين:\n\n"
        "ملاحظة: الرسالة ممكن تكون نص، صورة، فيديو، او اي حاجة."
    )
    await state.set_state(Broadcast.waiting_message)

@dp.message(Broadcast.waiting_message)
async def process_broadcast(message: types.Message, state: FSMContext):
    await state.clear()
    total_users = len(users)
    if total_users == 0:
        await message.answer("مفيش مستخدمين مسجلين!")
        return
    sent_count = 0
    failed_count = 0
    global broadcast_messages
    broadcast_messages = {}
    await message.answer("جاري الارسال...\nعدد المستخدمين: " + str(total_users))
    for user_id in users.keys():
        try:
            sent_msg = await message.copy_to(user_id)
            if user_id not in broadcast_messages:
                broadcast_messages[user_id] = []
            broadcast_messages[user_id].append(sent_msg.message_id)
            sent_count += 1
            await asyncio.sleep(0.1)
        except Exception:
            failed_count += 1
    save_data()
    result_text = (
        "تم الارسال!\n\n"
        "عدد المستخدمين: " + str(total_users) + "\n"
        "تم الارسال: " + str(sent_count) + "\n"
        "فشل: " + str(failed_count) + "\n\n"
        "للمسح: اكتب /broadcastclear"
    )
    await message.answer(result_text)

# ============ BROADCAST CLEAR COMMAND ============
@dp.message(Command("broadcastclear"))
async def cmd_broadcast_clear(message: types.Message, state: FSMContext):
    if message.chat.id != ADMIN_ID:
        await message.answer("مش مسموح ليك!")
        return
    total_users = len(users)
    total_broadcasts = sum(len(msgs) for msgs in broadcast_messages.values())
    if total_broadcasts == 0:
        await message.answer("مفيش رسايل بث لمسحها!")
        return
    confirm_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="نعم، امسح", callback_data="confirm_clear_broadcast"), InlineKeyboardButton(text="لا، الغي", callback_data="cancel_clear_broadcast")],
    ])
    await message.answer(
        "تحذير!\n\n"
        "هتمسح " + str(total_broadcasts) + " رسالة بث من شات " + str(total_users) + " مستخدم\n"
        "الرسايل هتتمسح من عند المستخدمين.\n\n"
        "متأكد؟",
        reply_markup=confirm_kb
    )
    await state.set_state(BroadcastDelete.waiting_confirm)

@dp.callback_query(F.data == "confirm_clear_broadcast", BroadcastDelete.waiting_confirm)
async def confirm_broadcast_clear(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    await callback.message.delete()
    await state.clear()
    deleted_count = 0
    failed_count = 0
    total_to_delete = sum(len(msgs) for msgs in broadcast_messages.values())
    status_msg = await callback.message.answer(
        "جاري المسح...\n0 / " + str(total_to_delete)
    )
    processed = 0
    users_to_clear = list(broadcast_messages.keys())
    for user_id in users_to_clear:
        msg_ids = broadcast_messages.get(user_id, [])
        for msg_id in msg_ids:
            try:
                await bot.delete_message(user_id, msg_id)
                deleted_count += 1
            except Exception:
                failed_count += 1
            processed += 1
            if processed % 10 == 0:
                try:
                    await status_msg.edit_text(
                        "جاري المسح...\n" + str(processed) + " / " + str(total_to_delete)
                    )
                except Exception:
                    pass
        await asyncio.sleep(0.1)
    broadcast_messages.clear()
    save_data()
    try:
        await status_msg.edit_text(
            "تم المسح!\n\n"
            "تم المسح: " + str(deleted_count) + "\n"
            "فشل: " + str(failed_count)
        )
    except Exception:
        await callback.message.answer(
            "تم المسح!\n\n"
            "تم المسح: " + str(deleted_count) + "\n"
            "فشل: " + str(failed_count)
        )

@dp.callback_query(F.data == "cancel_clear_broadcast", BroadcastDelete.waiting_confirm)
async def cancel_broadcast_clear(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer("تم الالغاء!")
    await callback.message.delete()
    await state.clear()
    await callback.message.answer("تم الالغاء.")

# ============ BACKUP & RESTORE COMMANDS ============
@dp.message(Command("backup"))
async def cmd_backup(message: types.Message):
    if message.chat.id != ADMIN_ID:
        await message.answer("مش مسموح ليك!")
        return
    try:
        backup_file = create_backup()
        with open(backup_file, "rb") as f:
            await bot.send_document(
                ADMIN_ID,
                document=types.FSInputFile(backup_file),
                caption="Backup created!\nFile: " + backup_file
            )
    except Exception as e:
        await message.answer("Error creating backup: " + str(e))

@dp.message(Command("restore"))
async def cmd_restore(message: types.Message):
    if message.chat.id != ADMIN_ID:
        await message.answer("مش مسموح ليك!")
        return
    await message.answer(
        "ابعت ملف الباك اب (backup_xxx.json) علشان نسترجع البيانات.\n\n"
        "تحذير: البيانات الحالية هتتستبدل!"
    )

@dp.message(F.document)
async def handle_document(message: types.Message):
    if message.chat.id != ADMIN_ID:
        return
    file_name = message.document.file_name
    if not file_name.startswith("backup_") or not file_name.endswith(".json"):
        await message.answer("الملف مش باك اب صحيح!")
        return
    try:
        file = await bot.get_file(message.document.file_id)
        download_path = os.path.join(BACKUP_FOLDER, file_name)
        await bot.download_file(file.file_path, download_path)
        restore_backup(download_path)
        await message.answer(
            "تم استرجاع البيانات بنجاح!\n\n"
            "عدد المستخدمين: " + str(len(users)) + "\n"
            "عدد طلبات السحب: " + str(len(withdrawal_requests))
        )
    except Exception as e:
        await message.answer("Error restoring backup: " + str(e))

# ============ ADMIN PANEL ============
@dp.callback_query(F.data == "admin_panel")
async def cb_admin_panel(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("مش مسموح ليك!", show_alert=True)
        return
    await callback.answer("لوحة الأدمن")
    total_users = len(users)
    total_requests = len(withdrawal_requests)
    pending_requests = sum(1 for r in withdrawal_requests.values() if r["status"] == "pending")
    total_broadcasts = sum(len(msgs) for msgs in broadcast_messages.values())
    admin_text = (
        "🔧 لوحة الأدمن\n\n"
        "عدد المسجلين: " + str(total_users) + "\n"
        "اجمالي طلبات السحب: " + str(total_requests) + "\n"
        "طلبات معلقة: " + str(pending_requests) + "\n"
        "رسايل بث قابلة للمسح: " + str(total_broadcasts) + "\n\n"
        "Commands:\n"
        "/broadcast - ارسال رسالة للكل\n"
        "/broadcastclear - مسح رسايل البث\n"
        "/backup - باك يدوي\n"
        "/restore - استرجاع باك اب"
    )
    await callback.message.answer(admin_text, reply_markup=get_admin_inline_kb())

@dp.callback_query(F.data == "admin_withdrawals")
async def cb_admin_withdrawals(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("مش مسموح ليك!", show_alert=True)
        return
    await callback.answer("طلبات السحب")
    pending = [r for r in withdrawal_requests.values() if r["status"] == "pending"]
    if not pending:
        await callback.message.answer("مفيش طلبات سحب معلقة حاليا!")
        return
    for req in pending:
        req_text = (
            "📋 طلب سحب معلق\n\n"
            "الاسم: " + req["user_name"] + "\n"
            "الطريقة: " + req["method"] + "\n"
            "الحساب: " + req["account"] + "\n"
            "الوقت: " + req["requested_at"]
        )
        req_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ تم التحويل", callback_data="approve:" + list(withdrawal_requests.keys())[list(withdrawal_requests.values()).index(req)]), InlineKeyboardButton(text="❌ رفض", callback_data="reject:" + list(withdrawal_requests.keys())[list(withdrawal_requests.values()).index(req)])],
        ])
        await callback.message.answer(req_text, reply_markup=req_kb)

@dp.callback_query(F.data == "admin_stats")
async def cb_admin_stats(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("مش مسموح ليك!", show_alert=True)
        return
    await callback.answer("الإحصائيات")
    total_users = len(users)
    total_requests = len(withdrawal_requests)
    pending_requests = sum(1 for r in withdrawal_requests.values() if r["status"] == "pending")
    completed_requests = sum(1 for r in withdrawal_requests.values() if r["status"] == "completed")
    stats_text = (
        "📊 احصائيات المنصة\n\n"
        "اجمالي المسجلين: " + str(total_users) + "\n"
        "اجمالي طلبات السحب: " + str(total_requests) + "\n"
        "طلبات معلقة: " + str(pending_requests) + "\n"
        "طلبات مكتملة: " + str(completed_requests)
    )
    await callback.message.answer(stats_text, reply_markup=get_back_inline_kb())


# ============ RENDER WEB SERVER (Health Check) ============
async def health_check(request):
    """Health check endpoint for Render"""
    return web.Response(text="Bot is running!", status=200)

async def start_web_server():
    """Start a simple web server to keep Render happy"""
    app = web.Application()
    app.router.add_get("/", health_check)
    app.router.add_get("/health", health_check)

    port = int(os.environ.get("PORT", 8080))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=port)
    await site.start()
    logging.info(f"Web server started on port {port}")
    return runner


# ============ MAIN ============
async def main():
    # Start web server first (Render requires this)
    web_runner = await start_web_server()

    # Delete webhook and start polling
    await bot.delete_webhook(drop_pending_updates=True)

    # Start background tasks
    asyncio.create_task(daily_backup_task())

    logging.info("Bot starting polling...")

    # Start polling (this blocks)
    await dp.start_polling(bot, allowed_updates=["message", "callback_query", "edited_message"])

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logging.info("Bot stopped by user")
    except Exception as e:
        logging.error(f"Fatal error: {e}")
