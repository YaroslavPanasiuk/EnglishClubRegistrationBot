import asyncio
from datetime import datetime, time as dtime
import logging
import os
import re
import sys
import time
import traceback

import pytz

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardRemove, Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, MessageHandler, filters, CallbackQueryHandler, \
    ConversationHandler, ContextTypes
from telegram.error import BadRequest, Forbidden

import store
from config import ADMIN_IDS, BOT_TOKEN, SUPER_ADMIN_ID
from keyboards import exact_match, inline_keyboard, menu_markup, reply_keyboard
from models import row_from_user_data
from texts import get_list, get_text

logger = logging.getLogger(__name__)

(ENTER_NAME, ENTER_PHONE, ENTER_SEX, ENTER_UNI, ENTER_COURSE, ENTER_VISITED, SPECIFY_VISITED, ENTER_HOW_COME,
 ENTER_ENGLISH_LEVEL, ENTER_RELIGIOUS, EXIT_CONVERSATION, SPAM_MESSAGE) = range(12)
REGISTRATION_IS_CLOSED = False


def get_default_visited_text(sex: str) -> str:
    if sex == get_text('FEMALE'):
        return get_text('DEFAULT_FEMALE_VISITED')
    return get_text('DEFAULT_MALE_VISITED')


def get_ask_how_come_text(sex: str) -> str:
    if sex == get_text('FEMALE'):
        return get_text('ASK_HOW_COME_FEMALE')
    return get_text('ASK_HOW_COME_MALE')


def get_visited_text(sex: str) -> str:
    if sex == get_text('FEMALE'):
        return get_text('ASK_VISITED_FEMALE')
    return get_text('ASK_VISITED_MALE')


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(
        chat_id=update.effective_chat.id, text=get_text('INTRODUCTION'), parse_mode=ParseMode.HTML,
        reply_markup=reply_keyboard([get_text('REGISTRATION_BUTTON')], one_time_keyboard=True,
                                    resize_keyboard=True))


async def ask_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if REGISTRATION_IS_CLOSED:
        await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('REGISTRAION_IS_STOPPED'),
                                 reply_markup=menu_markup())
        return ConversationHandler.END
    if store.find_student(update.effective_chat.id) is not None:
        await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('INVALID_REGISTRATION'),
                                 reply_markup=menu_markup())
        return ConversationHandler.END
    context.user_data.clear()
    context.user_data['id'] = update.effective_chat.id
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('ASK_NAME'),
                             parse_mode=ParseMode.HTML, reply_markup=ReplyKeyboardRemove())
    return ENTER_PHONE


async def ask_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get('phone') is None:
        name = update.message.text.split()
        if len(name) < 2 or re.search('\\w', name[1]) is None:
            return await ask_name(update, context)
        name = update.message.text
        context.user_data['name'] = name
        await context.bot.send_message(chat_id=update.effective_chat.id,
                                 text=get_text('RESTART_REGISTRATION_INFO').format(name.split()[0]))
    await update.message.reply_text(get_text('ASK_PHONE'))
    return ENTER_SEX


async def ask_sex(update: Update, context: ContextTypes.DEFAULT_TYPE):
    phone = update.message.text
    context.user_data['phone'] = phone
    if not (len(phone) == 12 and phone.isdigit()):
        return await ask_phone(update, context)
    context.user_data['nickname'] = update.message.from_user.username
    await context.bot.send_message(
        chat_id=update.effective_chat.id, text=get_text('ASK_SEX'),
        reply_markup=reply_keyboard([get_text('MALE'), get_text('FEMALE')], 2,
                                    one_time_keyboard=True, resize_keyboard=True))
    return ENTER_UNI


async def ask_uni(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['sex'] = update.message.text
    await context.bot.send_message(
        chat_id=update.effective_chat.id, text=get_text('ASK_UNI'),
        reply_markup=reply_keyboard(get_list('UNIVERSITIES'), one_time_keyboard=True))
    return ENTER_COURSE


async def ask_course(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['uni'] = update.message.text
    await context.bot.send_message(
        chat_id=update.effective_chat.id, text=get_text('ASK_COURSE'),
        reply_markup=reply_keyboard(get_list('COURSES'), 3, one_time_keyboard=True))
    return ENTER_VISITED


async def ask_visited(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['course'] = update.message.text
    await context.bot.send_message(
        chat_id=update.effective_chat.id, text=get_visited_text(context.user_data['sex']),
        reply_markup=reply_keyboard([get_text('YES'), get_text('NO')], 2,
                                    one_time_keyboard=True, resize_keyboard=True))
    return SPECIFY_VISITED


async def specify_visited(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['visited'] = update.message.text
    context.user_data['specified_visited'] = get_default_visited_text(context.user_data['sex'])
    if not (context.user_data['visited'] == get_text('YES')):
        return await ask_how_come(update, context)
    button_names = get_list('OUR_EVENTS')
    keyboard = inline_keyboard(button_names, range(len(button_names)), 2)
    buttons = list(keyboard.inline_keyboard)
    buttons.append([InlineKeyboardButton(text=get_text('INPUT_EVENTS'), callback_data='next')])
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('SPECIFY_VISITED'),
                             reply_markup=InlineKeyboardMarkup(buttons))
    return ENTER_HOW_COME


async def button_how_come(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    answer = query.data

    if answer != 'next':
        # Get the current markup
        markup = query.message.reply_markup
        result = ''

        # Create a new keyboard with updated buttons
        new_keyboard = []
        for row in markup.inline_keyboard:
            new_row = []
            for button in row:
                if button.callback_data == answer:
                    # Toggle the checkmark for the clicked button
                    words = button.text.split()
                    if words[-1] == '✅':
                        new_text = button.text[:-2]
                    else:
                        new_text = button.text + ' ✅'
                    new_button = InlineKeyboardButton(text=new_text, callback_data=button.callback_data)
                else:
                    new_button = button

                new_row.append(new_button)

                # Check if this button has a checkmark for the result
                button_words = new_button.text.split()
                if button_words[-1] == '✅':
                    result = result + new_button.text[:-2] + '; '

            new_keyboard.append(new_row)

        sex = context.user_data['sex']
        context.user_data['specified_visited'] = get_default_visited_text(sex) if result == '' else result

        # Update the message with the new keyboard
        await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup(new_keyboard))
    else:
        # User clicked "next"
        await query.edit_message_text(
            text=query.message.text + get_text('SPECIFY_VISITED_ANSWER').format(context.user_data["specified_visited"]),
            reply_markup=None
        )
        return await ask_how_come(update, context)


async def ask_how_come(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(
        chat_id=update.effective_chat.id, text=get_ask_how_come_text(context.user_data['sex']),
        reply_markup=reply_keyboard(get_list('ADVERTISEMENTS'), 2,
                                    one_time_keyboard=True, resize_keyboard=True))
    return ENTER_ENGLISH_LEVEL


async def ask_english_level(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['how_come'] = update.message.text
    await context.bot.send_message(
        chat_id=update.effective_chat.id, text=get_text('ASK_ENGLISH_LEVEL'),
        reply_markup=reply_keyboard(get_list('ENGLISH_LEVELS'), one_time_keyboard=True))
    return ENTER_RELIGIOUS


async def ask_religious(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['english_level'] = update.message.text
    await context.bot.send_message(
        chat_id=update.effective_chat.id, text=get_text('ASK_RELIGIOUS'),
        reply_markup=reply_keyboard(get_list('ATTITUDES'), one_time_keyboard=True, resize_keyboard=True))
    return EXIT_CONVERSATION


async def exit_conversation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['religious'] = update.message.text
    context.user_data['registration_time'] = str(datetime.now().strftime("%d.%m.%Y %H:%M"))
    await update.message.reply_text(get_text('END_REGISTRATION'))
    try:
        store.register(row_from_user_data(context.user_data))
    except Exception:
        logger.exception("registration failed for chat %s", update.effective_chat.id)
        await context.bot.send_message(chat_id=int(SUPER_ADMIN_ID), text=traceback.format_exc())
        await context.bot.send_message(
            chat_id=int(SUPER_ADMIN_ID),
            text=f'failed to register chat id {context.user_data.get("id")}; '
                 f'details are in the bot log')
    finally:
        await show_menu(update, context)
    return ConversationHandler.END


async def cancel_conversation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text='successfully canceled')
    return ConversationHandler.END


async def finish_conversation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(
        chat_id=update.effective_chat.id, text=get_text('RESTART_REGISTRATION'),
        reply_markup=reply_keyboard([get_text('REGISTRATION_BUTTON')], one_time_keyboard=True,
                                    resize_keyboard=True))
    store.unregister(update.effective_chat.id)
    return ConversationHandler.END


def is_admin(id: int) -> bool:
    admins = ADMIN_IDS.split(" ")
    for i in range(len(admins)):
        if int(admins[i]) == id:
            return True
    return False


async def spam_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_chat.id):
        logger.warning("ignoring /spam_message from non-admin %s", update.effective_chat.id)
        return ConversationHandler.END
    students = store.spam_recipients()
    receivers = ''
    for chat_id, name in students:
        receivers = receivers + f"{chat_id} - {name}\n"
        if len(receivers) > 3500:
            await context.bot.send_message(chat_id=update.effective_chat.id,
                                     text=get_text('MESSAGE_TO_SPAM').format(len(students), receivers))
            receivers = ''
    await context.bot.send_message(chat_id=update.effective_chat.id,
                             text=get_text('MESSAGE_TO_SPAM').format(len(students), receivers))
    return SPAM_MESSAGE


async def ask_spam_message_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    students = store.spam_recipients()
    current_chat_id = update.effective_chat.id
    message = update.message

    try:
        for chat_id, name in students:
            try:
                await context.bot.copy_message(
                    chat_id=int(chat_id),
                    from_chat_id=current_chat_id,
                    message_id=message.message_id
                )

                await asyncio.sleep(0.05)
                await context.bot.send_message(
                    chat_id=current_chat_id,
                    text=f'sent to {name}, id = {chat_id}'
                )
                await asyncio.sleep(0.5)

            except Forbidden as e:
                error_msg = f'{name} has blocked me' if "bot was blocked" in str(e).lower() else f'Permission error with {name}: {e}'
                await report_error(context.bot, current_chat_id, error_msg)

            except BadRequest as e:
                error_msg = f'{name} has not yet contacted me' if "chat not found" in str(e).lower() else f'Bad request for {name}: {e}'
                await report_error(context.bot, current_chat_id, error_msg)

            except Exception as e:
                await report_error(context.bot, current_chat_id, f'Error sending to {name}: {e}')

        await context.bot.send_message(chat_id=current_chat_id, text='sentAll')

    except Exception as e:
        await context.bot.send_message(chat_id=int(SUPER_ADMIN_ID), text=traceback.format_exc())
        if current_chat_id != int(SUPER_ADMIN_ID):
            await context.bot.send_message(chat_id=update.effective_chat.id, text=f"Error: {str(e)}")
    return ConversationHandler.END


async def report_error(bot, chat_id, msg):
    await bot.send_message(chat_id=int(SUPER_ADMIN_ID), text=msg)
    if chat_id != int(SUPER_ADMIN_ID):
        time.sleep(1)
        await bot.send_message(chat_id=chat_id, text=msg)


async def show_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('MENU'),
                                   reply_markup=menu_markup())


async def send_location(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('LOCATION'), parse_mode=ParseMode.HTML)


async def send_schedule(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('SCHEDULE'))


async def send_interview(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('INTERVIEW'))


async def send_tutor_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('TUTOR_TIME'), reply_markup=None)


async def send_about_us(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('ABOUT_US'), parse_mode=ParseMode.HTML)


async def send_connect(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('GOT_QUESTIONS'))


async def close_registration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_chat.id):
        return
    global REGISTRATION_IS_CLOSED
    REGISTRATION_IS_CLOSED = True
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('REGISTRATION_CLOSED'))


async def open_registration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_chat.id):
        return
    global REGISTRATION_IS_CLOSED
    REGISTRATION_IS_CLOSED = False
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('REGISTRATION_OPENED'))


async def restart_bot(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_chat.id):
        return
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('RESTART_BOT'))
    os.execv(sys.executable, [sys.executable] + sys.argv)


async def send_daily_reminder(context: ContextTypes.DEFAULT_TYPE):
    message = "🌞 Good morning! Bot is running normally!"
    await context.bot.send_message(chat_id=int(SUPER_ADMIN_ID), text=message, parse_mode=ParseMode.HTML)


async def list_scheduled_jobs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_chat.id):
        await update.message.reply_text("Only admins can use this command.")
        return

    job_queue = context.application.job_queue
    if job_queue and job_queue.jobs():
        message = "📋 Scheduled Jobs:\n"
        for i, job in enumerate(job_queue.jobs()):
            message += f"{i+1}. {job.name} - Next run: {job.next_t}\n"
        await update.message.reply_text(message)
    else:
        await update.message.reply_text("No scheduled jobs running.")


def get_utc_time(hour: int, minute: int, timezone_str: str = "Europe/Kiev"):
    """Convert local time to UTC"""
    local_tz = pytz.timezone(timezone_str)
    local_time = dtime(hour, minute)
    naive_dt = datetime.combine(datetime.now(), local_time)
    local_dt = local_tz.localize(naive_dt)
    utc_time = local_dt.astimezone(pytz.UTC).time()
    return utc_time


MENU_HANDLERS = (
    ('LOCATION_BUTTON', send_location),
    ('SCHEDULE_BUTTON', send_schedule),
    ('INTERVIEW_BUTTON', send_interview),
    ('TUTOR_TIME_BUTTON', send_tutor_time),
    ('ABOUT_US_BUTTON', send_about_us),
    ('GOT_QUESTIONS_BUTTON', send_connect),
)


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )
    logger.info("starting up")
    # Ensure data directory exists
    os.makedirs('data', exist_ok=True)

    # Mirror the spreadsheet locally before serving anything.
    store.refresh_texts()
    store.backup()
    store.sync_cache()

    logger.info('ready')

    application = Application.builder().token(BOT_TOKEN).build()

    job_queue = application.job_queue

    if job_queue:
        job_queue.run_daily(send_daily_reminder, time=get_utc_time(9, 0), days=tuple(range(7)))
        job_queue.run_daily(send_daily_reminder, time=get_utc_time(21, 0), days=tuple(range(7)))

        logger.info("scheduled messages initialized")

    application.add_handler(CommandHandler('start', start_command))
    application.add_handler(CommandHandler('menu', show_menu))
    for text_key, handler in MENU_HANDLERS:
        application.add_handler(MessageHandler(filters.Regex(exact_match(text_key)), handler))

    send_spam_conversation_handler = ConversationHandler(
        entry_points=[CommandHandler('spam_message', spam_message)],
        states={
            SPAM_MESSAGE: [MessageHandler(filters.ALL & (~ filters.COMMAND), ask_spam_message_text)],
        },
        fallbacks=[CommandHandler('cancel', cancel_conversation)],
        per_message=False
    )

    register_conversation_handler = ConversationHandler(
        entry_points=[MessageHandler(filters.Regex(exact_match('REGISTRATION_BUTTON')), ask_name)],
        states={
            ENTER_PHONE: [MessageHandler(filters.TEXT & (~ filters.COMMAND), ask_phone)],
            ENTER_SEX: [MessageHandler(filters.TEXT & (~ filters.COMMAND), ask_sex)],
            ENTER_UNI: [MessageHandler(filters.TEXT & (~ filters.COMMAND), ask_uni)],
            ENTER_COURSE: [MessageHandler(filters.TEXT & (~ filters.COMMAND), ask_course)],
            ENTER_VISITED: [MessageHandler(filters.TEXT & (~ filters.COMMAND), ask_visited)],
            SPECIFY_VISITED: [MessageHandler(filters.TEXT & (~ filters.COMMAND), specify_visited)],
            ENTER_HOW_COME: [CallbackQueryHandler(button_how_come, pattern='next|\\d')],
            ENTER_ENGLISH_LEVEL: [MessageHandler(filters.TEXT & (~ filters.COMMAND), ask_english_level)],
            ENTER_RELIGIOUS: [MessageHandler(filters.TEXT & (~ filters.COMMAND), ask_religious)],
            EXIT_CONVERSATION: [MessageHandler(filters.TEXT & (~ filters.COMMAND), exit_conversation)]
        },
        fallbacks=[CommandHandler('restart_registration', finish_conversation)],
        per_message=False
    )

    application.add_handler(register_conversation_handler)
    application.add_handler(CommandHandler('restart_registration', finish_conversation))
    application.add_handler(CommandHandler('close_registration', close_registration))
    application.add_handler(CommandHandler('open_registration', open_registration))
    application.add_handler(CommandHandler('restart_bot', restart_bot))
    application.add_handler(send_spam_conversation_handler)
    application.add_handler(CommandHandler('list_jobs', list_scheduled_jobs))

    application.run_polling()


if __name__ == '__main__':
    main()
