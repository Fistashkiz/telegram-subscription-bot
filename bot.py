"""
bot.py

Демо Telegram-бот для продажи подписок через Telegram Stars (XTR).

Что умеет:
  /start    — приветствие и список планов
  /plans    — показать доступные тарифы с кнопками оплаты
  /status   — проверить статус своей подписки
  /cancel   — отметить подписку как отменённую (доступ сохраняется до конца оплаченного периода)

После успешной оплаты бот:
  1. Сохраняет подписку в базе (database.py)
  2. Присылает пригласительную ссылку в закрытый канал
  3. Отправляет приветственное сообщение с условиями подписки

Это демо-проект для портфолио — логика полностью рабочая,
но для продакшена рекомендуется заменить JSON-хранилище на нормальную БД
и добавить обработку отмены подписки на стороне Telegram (см. README.md).
"""

import logging

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Update,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
    PreCheckoutQueryHandler,
    MessageHandler,
    filters,
)

import config
import database

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


# ---------- Команды ----------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    text = (
        f"Привет, {user.first_name}!\n\n"
        "Это демо-бот подписки на закрытый контент.\n"
        "Оплата проходит через Telegram Stars — без банковских карт, прямо внутри Telegram.\n\n"
        "Посмотреть тарифы: /plans\n"
        "Проверить статус подписки: /status"
    )
    await update.message.reply_text(text)


async def plans(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    keyboard = []
    for plan_id, plan in config.PLANS.items():
        label = f"{plan['title']} — {plan['price_stars']} ⭐ / {plan['duration_days']} дн."
        keyboard.append([InlineKeyboardButton(label, callback_data=f"buy:{plan_id}")])

    await update.message.reply_text(
        "Выберите тариф:",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    sub = database.get_subscription(user_id)

    if not sub:
        await update.message.reply_text(
            "У вас пока нет подписки. Посмотреть тарифы: /plans"
        )
        return

    state = "активна" if database.is_active(user_id) else "истекла или отменена"
    text = (
        f"Тариф: {sub['plan']}\n"
        f"Статус: {state}\n"
        f"Действует до: {sub['expires_at'][:10]}"
    )
    await update.message.reply_text(text)


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if not database.get_subscription(user_id):
        await update.message.reply_text("Активной подписки не найдено.")
        return

    database.cancel_subscription(user_id)
    await update.message.reply_text(
        "Подписка отменена. Доступ сохранится до конца уже оплаченного периода."
    )


# ---------- Оплата ----------

async def buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Обрабатывает нажатие на кнопку тарифа и отправляет инвойс в Stars."""
    query = update.callback_query
    await query.answer()

    plan_id = query.data.split(":", 1)[1]
    plan = config.PLANS.get(plan_id)
    if not plan:
        await query.message.reply_text("Этот тариф больше не доступен.")
        return

    prices = [LabeledPrice(label=plan["title"], amount=plan["price_stars"])]

    await context.bot.send_invoice(
        chat_id=query.message.chat_id,
        title=f"Подписка «{plan['title']}»",
        description=plan["description"],
        payload=f"sub:{plan_id}",
        provider_token="",  # для Stars токен провайдера не нужен
        currency="XTR",
        prices=prices,
    )


async def precheckout_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Telegram спрашивает подтверждение перед списанием звёзд — отвечаем OK,
    если план существует и всё в порядке."""
    query = update.pre_checkout_query
    plan_id = query.invoice_payload.split(":", 1)[1] if ":" in query.invoice_payload else None

    if plan_id not in config.PLANS:
        await query.answer(ok=False, error_message="Тариф не найден. Попробуйте /plans ещё раз.")
        return

    await query.answer(ok=True)


async def successful_payment_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Срабатывает сразу после того, как Telegram подтвердил списание звёзд."""
    payment = update.message.successful_payment
    plan_id = payment.invoice_payload.split(":", 1)[1]
    plan = config.PLANS[plan_id]

    user = update.effective_user
    database.add_subscription(
        user_id=user.id,
        username=user.username or user.first_name,
        plan=plan["title"],
        days=plan["duration_days"],
        charge_id=payment.telegram_payment_charge_id,
    )

    await update.message.reply_text(
        f"Оплата получена — спасибо! Тариф «{plan['title']}» активен на {plan['duration_days']} дней.\n\n"
        "Сейчас вышлю ссылку для входа в закрытый канал."
    )

    await send_channel_invite(update, context)


async def send_channel_invite(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Создаёт одноразовую пригласительную ссылку в закрытый канал и отправляет её пользователю.
    Бот должен быть администратором канала с правом 'Invite Users'."""
    try:
        invite_link = await context.bot.create_chat_invite_link(
            chat_id=config.PRIVATE_CHANNEL_ID,
            member_limit=1,
            name=f"sub-{update.effective_user.id}",
        )
        await update.message.reply_text(
            f"Ваша ссылка для входа (одноразовая):\n{invite_link.invite_link}"
        )
    except Exception as exc:
        logger.error("Не удалось создать инвайт-ссылку: %s", exc)
        await update.message.reply_text(
            "Оплата прошла успешно, но не удалось автоматически создать ссылку на канал. "
            "Свяжитесь с поддержкой, мы выдадим доступ вручную."
        )


# ---------- Запуск ----------

def main() -> None:
    if config.BOT_TOKEN == "PASTE_YOUR_BOT_TOKEN_HERE":
        raise RuntimeError(
            "Укажите BOT_TOKEN в переменной окружения или в config.py перед запуском."
        )

    app = Application.builder().token(config.BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("plans", plans))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CallbackQueryHandler(buy_callback, pattern=r"^buy:"))
    app.add_handler(PreCheckoutQueryHandler(precheckout_callback))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment_callback))

    logger.info("Бот запущен. Ожидание сообщений...")
    app.run_polling()


if __name__ == "__main__":
    main()
