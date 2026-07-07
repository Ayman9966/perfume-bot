import asyncio
import random
import string
import logging
import json
import os
from datetime import datetime, timedelta

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

# For Render health check server
from aiohttp import web

# ============ CONFIG ============
TOKEN = os.environ.get("BOT_TOKEN", "")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))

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

def get_welcome_inline_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛍️ شوف المنتجات", url="https://d-perfu.vercel.app/"), InlineKeyboardButton(text="📝 سجل دلوقتي", callback_data="register")],
        [InlineKeyboardButton(text="📞 تواصل معنا", callback_data="contact")],
    ])

def get_links_inline_kb(code):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📋 نسخ الكود", callback_data="copy_code:" + code), InlineKeyboardButton(text="🔗 نسخ لينك التسويق", callback_data="copy_ref:" + code)],
        [InlineKeyboardButton(text="📊 فتح لوحة التحكم", url=PARTNER_BASE + code), InlineKeyboardButton(text="💰 طلب سحب", callback_data="withdraw_request")],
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

# ============ DAILY BACKUP TASK ============
async def daily_backup_task():
    while True:
        now = datetime.now()
        next_midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        wait_seconds = (next_midnight - now).total_seconds()
        await asyncio.sleep(wait_seconds)
        try:
            backup_file = create_backup()
            if os.path.exists(backup_file):
                document = FSInputFile(backup_file)
                await bot.send_document(
                    ADMIN_ID, 
                    document=document, 
                    caption=f"📦 نسخة احتياطية تلقائية جديدة!\n📅 التاريخ: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
                )
        except Exception as e:
            logging.error("Backup error: " + str(e))

# ============ REFRESH MAIN MESSAGE TASK ============
async def refresh_main_message_after_24h(user_id):
    await asyncio.sleep(86400)
    user = users.get(user_id)
    if not user:
        return
    old_msg_id = user.get("main_msg_id")
    if old_msg_id:
        try:
            await bot.delete_message(user_id, old_msg_id)
        except Exception as e:
            logging.error(f"Failed to delete old main message: {e}")
    
    partner_url = PARTNER_BASE + user["code"]
    referral_url = REFERRAL_BASE + user["code"]
    main_msg = (
        f"👋 مرحبا بك مجددا {user['name']}!\n\n"
        f"👤 بياناتك:\n• الاسم: {user['name']}\n• الموبايل: {user['phone']}\n• الكود: {user['code']}\n\n"
        f"🔗 لينك التسويق:\n{referral_url}\n\n📊 لوحة التحكم:\n{partner_url}"
    )
    try:
        sent_msg = await bot.send_message(user_id, main_msg, reply_markup=get_links_inline_kb(user["code"]))
        users[user_id]["main_msg_id"] = sent_msg.message_id
        save_data()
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
            f"👋 مرحبا بك مجددا {user['name']}!\n\n"
            f"👤 بياناتك:\n• الاسم: {user['name']}\n• الموبايل: {user['phone']}\n• الكود: {user['code']}\n\n"
            f"🔗 لينك التسويق:\n{referral_url}\n\n📊 لوحة التحكم:\n{partner_url}"
        )
        sent_msg = await message.answer(welcome_back, reply_markup=get_links_inline_kb(user["code"]))
        users[chat_id]["main_msg_id"] = sent_msg.message_id
        save_data()
        return

    welcome_text = (
        "هلا بيك في D-Perfu! العطور مش بس براند، معانا استثمار.\n\n"
        "نظام الافلييت بتاعنا معمول مخصوص عشانك! من غير اي راس مال، هتقدر تكسب فلوس من كل عملية شراء بتتم من خلالك.\n\n"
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
    await callback.answer()
    try:
        await bot.delete_message(callback.from_user.id, callback.message.message_id)
    except Exception:
        pass

    bot_msg = await bot.send_message(
        callback.from_user.id,
        "📞 تواصل مع الدعم\n\nاكتب لنا المشكلة او الاستفسار اللي عندك:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ الغاء", callback_data="back_to_main_delete")]])
    )
    await state.update_data(support_msg_id=bot_msg.message_id)
    await state.set_state(SupportTicket.waiting_issue)

@dp.message(SupportTicket.waiting_issue)
async def process_support_issue(message: types.Message, state: FSMContext):
    issue_text = message.text.strip()
    if len(issue_text) < 3:
        await message.answer("لو سمحت اكتب تفاصيل اكتر:")
        return

    try: await bot.delete_message(message.chat.id, message.message_id)
    except Exception: pass

    data = await state.get_data()
    if 'support_msg_id' in data:
        try: await bot.delete_message(message.chat.id, data['support_msg_id'])
        except Exception: pass

    await state.update_data(issue=issue_text)
    bot_msg = await bot.send_message(
        message.chat.id,
        "📱 دلوقتي ارسل رقم واتسابك علشان نقدر نتواصل معاك:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ الغاء", callback_data="back_to_main_delete")]])
    )
    await state.update_data(support_msg_id=bot_msg.message_id)
    await state.set_state(SupportTicket.waiting_whatsapp)

@dp.message(SupportTicket.waiting_whatsapp)
async def process_support_whatsapp(message: types.Message, state: FSMContext):
    whatsapp = message.text.strip()
    if not whatsapp.replace("+", "").replace(" ", "").isdigit() or len(whatsapp) < 8:
        await message.answer("رقم واتساب مش صحيح، جرب تاني:")
        return

    try: await bot.delete_message(message.chat.id, message.message_id)
    except Exception: pass

    data = await state.get_data()
    issue_text = data.get('issue', 'لا يوجد تفاصيل')

    if 'support_msg_id' in data:
        try: await bot.delete_message(message.chat.id, data['support_msg_id'])
        except Exception: pass

    confirm_msg = await bot.send_message(message.chat.id, "✅ تم استلام طلبك بنجاح! هنرد عليك في أقرب وقت.")
    
    user = users.get(message.chat.id)
    admin_text = f"🎫 تيكت دعم جديد!\n\n👤 المستخدم: {user['name'] if user else 'Unknown'}\n📋 المشكلة: {issue_text}\n📱 واتساب: {whatsapp}"
    try: await bot.send_message(ADMIN_ID, admin_text)
    except Exception as e: logging.error(f"Admin support alert failed: {e}")

    await asyncio.sleep(5)
    try: await bot.delete_message(message.chat.id, confirm_msg.message_id)
    except Exception: pass
    await state.clear()

@dp.callback_query(F.data == "back_to_main_delete")
async def cb_back_to_main_delete(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    try: await bot.delete_message(callback.from_user.id, callback.message.message_id)
    except Exception: pass
    await state.clear()

@dp.callback_query(F.data == "show_links")
async def cb_show_links(callback: types.CallbackQuery):
    chat_id = callback.from_user.id
    if chat_id not in users:
        await callback.answer("لازم تسجل الاول!", show_alert=True)
        return
    await callback.answer()
    user = users[chat_id]
    links_text = f"📦 روابطك في D-Perfu\n\n🔑 الكود: {user['code']}\n🔗 اللينك: {REFERRAL_BASE + user['code']}"
    await callback.message.answer(links_text, reply_markup=get_links_inline_kb(user["code"]))

@dp.callback_query(F.data == "withdraw_request")
async def cb_withdraw_request(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    if callback.from_user.id not in users:
        await callback.answer("لازم تسجل الاول!", show_alert=True)
        return
    sent_msg = await bot.send_message(callback.from_user.id, "💰 طلب سحب\n\nاختار طريقة الدفع:", reply_markup=get_payment_inline_kb())
    await state.update_data(withdraw_msg_id=sent_msg.message_id)
    await state.set_state(Withdrawal.choose_method)

# ============ REGISTRATION LOGIC ============
@dp.message(Registration.waiting_name)
async def process_name(message: types.Message, state: FSMContext):
    name = message.text.strip()
    if len(name) < 2:
        await message.answer("الاسم قصير جدا، جرب تاني:")
        return
    data = await state.get_data()
    try: await bot.delete_message(message.chat.id, data["bot_name_msg_id"])
    except Exception: pass
    
    await state.update_data(name=name)
    await message.delete()
    bot_msg = await message.answer(f"تمام {name}!\n\nدلوقتي ارسل رقم موبايلك للتواصل:")
    await state.update_data(bot_phone_msg_id=bot_msg.message_id)
    await state.set_state(Registration.waiting_phone)

@dp.message(Registration.waiting_phone)
async def process_phone(message: types.Message, state: FSMContext):
    phone = message.text.strip()
    if not phone.replace("+", "").replace(" ", "").isdigit() or len(phone) < 8:
        await message.answer("رقم الموبايل مش صحيح، جرب تاني:")
        return
    data = await state.get_data()
    try:
        await bot.delete_message(message.chat.id, data["bot_phone_msg_id"])
    except Exception: pass
    
    await message.delete()
    chat_id = message.chat.id
    code = generate_code(chat_id)
    users[chat_id] = {
        'name': data["name"],
        'phone': phone,
        'code': code,
        'registered_at': datetime.now().strftime('%Y-%m-%d %H:%M'),
        'main_msg_id': None,
    }
    save_data()
    
    progress_msg = await message.answer("جاري انشاء حسابك...\n\n[----------] 0%")
    for i in range(1, 6):
        await asyncio.sleep(0.5)
        bar_text = f"جاري انشاء حسابك...\n\n[{'='*i}{'-'*(10-i)}] {i*20}%"
        await progress_msg.edit_text(bar_text)
    await progress_msg.delete()

    success_text = f"✅ تم تسجيل حسابك بنجاح!\n\n🎁 كودك الفريد: {code}\n🔗 لينك التسويق: {REFERRAL_BASE + code}"
    sent_msg = await message.answer(success_text, reply_markup=get_links_inline_kb(code))
    users[chat_id]["main_msg_id"] = sent_msg.message_id
    save_data()
    await state.clear()

# ============ WITHDRAWAL PROCESS ============
@dp.callback_query(F.data.startswith("withdraw:"))
async def choose_payment_method(callback: types.CallbackQuery, state: FSMContext):
    method = callback.data.split(":")[1]
    method_name = "Vodafone Cash" if method == "wallet" else "Instapay"
    await callback.answer()
    await state.update_data(method=method, method_name=method_name)
    data = await state.get_data()
    
    await bot.edit_message_text(
        chat_id=callback.from_user.id,
        message_id=data.get("withdraw_msg_id"),
        text=f"💸 {method_name}\n\nاكتب رقم المحفظة أو الحساب للاستلام:",
        reply_markup=None
    )
    await state.set_state(Withdrawal.enter_account)

@dp.message(Withdrawal.enter_account)
async def process_account_number(message: types.Message, state: FSMContext):
    account = message.text.strip()
    if len(account) < 5:
        await message.answer("الرقم قصير جدا، جرب تاني:")
        return
    data = await state.get_data()
    user = users[message.chat.id]
    try: await message.delete()
    except Exception: pass
    
    request_id = f"WD{message.chat.id}{int(asyncio.get_event_loop().time())}"
    withdrawal_requests[request_id] = {
        "user_id": message.chat.id,
        "user_name": user["name"],
        "method": data["method_name"],
        "account": account,
        "status": "pending",
        "requested_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "user_message_id": data.get("withdraw_msg_id")
    }
    save_data()

    await bot.edit_message_text(
        chat_id=message.chat.id,
        message_id=data.get("withdraw_msg_id"),
        text="✅ تم إرسال طلب السحب بنجاح! سيتم مراجعته وتحويله قريباً."
    )
    
    admin_text = f"💰 طلب سحب جديد!\n👤 {user['name']}\n📱 {data['method_name']}: {account}"
    await bot.send_message(ADMIN_ID, admin_text, reply_markup=get_admin_action_inline_kb(request_id))
    await state.clear()

# ============ ADMIN ACTIONS ============
@dp.callback_query(F.data.startswith("approve:"))
async def approve_withdrawal(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID: return
    req_id = callback.data.split(":")[1]
    req = withdrawal_requests.get(req_id)
    if not req or req["status"] == "completed": return
    
    req["status"] = "completed"
    save_data()
    await callback.message.edit_text(f"✅ تم تأكيد التحويل لـ {req['user_name']}")
    try: await bot.send_message(req["user_id"], f"✅ تم تحويل أموالك بنجاح على {req['method']} ({req['account']})")
    except Exception: pass

@dp.callback_query(F.data.startswith("reject:"))
async def reject_withdrawal(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID: return
    req_id = callback.data.split(":")[1]
    req = withdrawal_requests.get(req_id)
    if not req: return
    
    req["status"] = "rejected"
    save_data()
    await callback.message.edit_text(f"❌ تم رفض طلب {req['user_name']}")
    try: await bot.send_message(req["user_id"], "❌ تم رفض طلب السحب الخاص بك. تواصل مع الدعم للاستفسار.")
    except Exception: pass

# ============ BROADCAST SYSTEM ============
@dp.message(Command("broadcast"))
async def cmd_broadcast(message: types.Message, state: FSMContext):
    if message.chat.id != ADMIN_ID: return
    await message.answer("ارسل الرسالة (نص، صورة، إلخ) لإرسالها للكل:")
    await state.set_state(Broadcast.waiting_message)

@dp.message(Broadcast.waiting_message)
async def process_broadcast(message: types.Message, state: FSMContext):
    await state.clear()
    if not users: return
    
    sent_count = 0
    await message.answer(f"جاري الإرسال لـ {len(users)} مستخدم...")
    for user_id in users.keys():
        try:
            sent_msg = await message.copy_to(user_id)
            if user_id not in broadcast_messages: broadcast_messages[user_id] = []
            broadcast_messages[user_id].append(sent_msg.message_id)
            sent_count += 1
            await asyncio.sleep(0.05)
        except Exception: pass
    save_data()
    await message.answer(f"📢 تم البث بنجاح لـ {sent_count} مستخدم.\nللتراجع ومسح الرسائل أرسل: /broadcastclear")

# ============ BROADCAST CLEAR ============
@dp.message(Command("broadcastclear"))
async def cmd_broadcast_clear(message: types.Message, state: FSMContext):
    if message.chat.id != ADMIN_ID: return
    total_broadcasts = sum(len(msgs) for msgs in broadcast_messages.values())
    if total_broadcasts == 0:
        await message.answer("مفيش رسايل بث لمسحها!")
        return
    confirm_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="نعم، امسح", callback_data="confirm_clear_broadcast"), 
         InlineKeyboardButton(text="لا، الغي", callback_data="cancel_clear_broadcast")],
    ])
    await message.answer(f"⚠️ هل أنت متأكد من مسح {total_broadcasts} رسالة من عند كل المستخدمين؟", reply_markup=confirm_kb)
    await state.set_state(BroadcastDelete.waiting_confirm)

@dp.callback_query(F.data == "confirm_clear_broadcast", BroadcastDelete.waiting_confirm)
async def confirm_broadcast_clear(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("🔄 جاري سحب ومسح الرسائل من شات المستخدمين...")
    
    deleted_count = 0
    for user_id, msg_ids in list(broadcast_messages.items()):
        for msg_id in msg_ids:
            try:
                await bot.delete_message(chat_id=user_id, message_id=msg_id)
                deleted_count += 1
            except Exception: pass
    
    broadcast_messages.clear()
    save_data()
    await callback.message.answer(f"🗑️ تم حذف {deleted_count} رسالة بنجاح من عند المستخدمين.")

@dp.callback_query(F.data == "cancel_clear_broadcast", BroadcastDelete.waiting_confirm)
async def cancel_broadcast_clear(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("❌ تم إلغاء عملية المسح.")

# ============ WEB SERVER FOR HEALTH CHECK (RENDER) ============
async def handle_health_check(request):
    return web.Response(text="Bot is running fine!", status=200)

async def start_web_server():
    app = web.Application()
    app.router.add_get('/', handle_health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()
    logging.info(f"Health check web server started on port {port}")

# ============ MAIN RUNNER ============
async def main():
    # Start Web Server for Render
    asyncio.create_task(start_web_server())
    # Start Background Daily Backup Task
    asyncio.create_task(daily_backup_task())
    # Start Bot Polling
    logging.info("Bot polling starting...")
    await dp.start_polling(bot)

if __name__ == '__main__':
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logging.info("Bot stopped.")
