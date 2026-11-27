import asyncio
import logging
import os
import traceback
from datetime import datetime
from datetime import time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardRemove, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, RetryAfter, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    PicklePersistence,
    filters,
)

import admins
import config
import state
import store
import texts
from botfilters import TextEquals
from config import ADMIN_CHAT_IDS, BOT_TOKEN, SUPER_ADMIN_CHAT_ID, TIMEZONE
from keyboards import inline_keyboard, menu_markup, reply_keyboard
from models import row_from_user_data
from texts import get_list, get_options, get_text
from validators import normalize_name, normalize_phone

logger = logging.getLogger(__name__)

(ENTER_NAME, ENTER_PHONE, ENTER_SEX, ENTER_UNI, ENTER_COURSE, ENTER_VISITED, SPECIFY_VISITED, ENTER_HOW_COME,
 ENTER_ENGLISH_LEVEL, ENTER_RELIGIOUS, EXIT_CONVERSATION, SPAM_MESSAGE) = range(12)

#: Conversation state, so a restart does not drop in-progress registrations.
PERSISTENCE_PATH = Path("data/conversations.pickle")
#: Telegram rejects messages over 4096 characters.
MAX_MESSAGE_LENGTH = 3500
#: Report broadcast progress every N recipients rather than once per recipient.
BROADCAST_PROGRESS_EVERY = 25
#: Pause between broadcast sends, to stay under Telegram's rate limit.
BROADCAST_DELAY_SECONDS = 0.5
#: Callback data for an event button is this prefix plus the option's stable id,
#: so reordering the list cannot repoint a keyboard already sitting in a chat.
EVENT_CALLBACK_PREFIX = 'ev:'
EVENT_CALLBACK_PATTERN = r'^(next|ev:[0-9a-f]+)$'
#: How often to check whether the configuration has been edited.
CONFIG_POLL_SECONDS = 15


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
    if state.registration_is_closed():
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
    """Store the name, then ask for a phone number.

    A rejected name re-asks from this same state. It used to call ask_name,
    which clears user_data and re-checks the registration sheet, so every typo
    restarted the conversation and cost a network round trip.
    """
    if context.user_data.get('name') is None:
        name = normalize_name(update.message.text)
        if name is None:
            await context.bot.send_message(chat_id=update.effective_chat.id,
                                           text=get_text('ASK_NAME'),
                                           parse_mode=ParseMode.HTML)
            return ENTER_PHONE
        context.user_data['name'] = name
        await context.bot.send_message(chat_id=update.effective_chat.id,
                                 text=get_text('RESTART_REGISTRATION_INFO').format(name.split()[0]))
    await update.message.reply_text(get_text('ASK_PHONE'))
    return ENTER_SEX


async def ask_sex(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Store the phone number, then ask for sex.

    A rejected number says *why* and re-asks from this same state. The old code
    silently re-asked, leaving people retyping the same format; it also stored
    the invalid number first so that re-entering ask_phone would skip the name
    branch, which only worked by side effect.
    """
    phone = normalize_phone(update.message.text)
    if phone is None:
        await update.message.reply_text(get_text('INVALID_PHONE'))
        await update.message.reply_text(get_text('ASK_PHONE'))
        return ENTER_SEX
    context.user_data['phone'] = phone
    context.user_data['nickname'] = update.message.from_user.username or ''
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
    if context.user_data['visited'] != get_text('YES'):
        return await ask_how_come(update, context)
    options = get_options('OUR_EVENTS')
    keyboard = inline_keyboard(
        [label for _, label in options],
        [f'{EVENT_CALLBACK_PREFIX}{option_id}' for option_id, _ in options],
        2,
    )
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
                    new_text = button.text[:-2] if words[-1] == '✅' else button.text + ' ✅'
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


async def specified_visited_typed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Accept a typed answer in the event-picker state.

    That state only had a CallbackQueryHandler, so anyone who typed instead of
    tapping got silence with no way forward short of /restart_registration.
    """
    typed = (update.message.text or '').strip()
    if typed:
        context.user_data['specified_visited'] = typed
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
        if SUPER_ADMIN_CHAT_ID:
            await context.bot.send_message(
                chat_id=SUPER_ADMIN_CHAT_ID,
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


def is_admin(chat_id: int) -> bool:
    """Admins from .env, plus anyone granted access in the config UI.

    The granted list is read from the store per call, so a grant or a
    revocation reaches the bot without a restart -- the same way a text edit
    does, except it cannot wait 15 seconds for the next poll.
    """
    return chat_id in ADMIN_CHAT_IDS or chat_id in admins.granted_ids()


async def spam_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_chat.id):
        logger.warning("ignoring /spam_message from non-admin %s", update.effective_chat.id)
        return ConversationHandler.END
    students = store.spam_recipients()
    if not students:
        await context.bot.send_message(chat_id=update.effective_chat.id,
                                       text='The broadcast list is empty.')
        return ConversationHandler.END
    receivers = ''
    for chat_id, name in students:
        receivers = receivers + f"{chat_id} - {name}\n"
        if len(receivers) > MAX_MESSAGE_LENGTH:
            await context.bot.send_message(chat_id=update.effective_chat.id,
                                     text=get_text('MESSAGE_TO_SPAM').format(len(students), receivers))
            receivers = ''
    if receivers:
        await context.bot.send_message(chat_id=update.effective_chat.id,
                                 text=get_text('MESSAGE_TO_SPAM').format(len(students), receivers))
    return SPAM_MESSAGE


async def _copy_with_retry(bot, chat_id: int, from_chat_id: int, message_id: int) -> None:
    """Copy one message, honouring Telegram's own flood-control delay.

    RetryAfter was not caught before, so a large broadcast simply dropped the
    messages that tripped the rate limit.
    """
    for _attempt in range(3):
        try:
            await bot.copy_message(chat_id=chat_id, from_chat_id=from_chat_id,
                                   message_id=message_id)
            return
        except RetryAfter as exc:
            delay = float(getattr(exc, 'retry_after', 5)) + 0.5
            logger.warning("rate limited; waiting %.1fs before retrying %s", delay, chat_id)
            await asyncio.sleep(delay)
    raise RetryAfter(0)


async def ask_spam_message_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    recipients = store.spam_recipients()
    current_chat_id = update.effective_chat.id
    message = update.message

    sent = 0
    problems = []

    try:
        for index, (chat_id, name) in enumerate(recipients, start=1):
            try:
                await _copy_with_retry(context.bot, int(chat_id), current_chat_id,
                                       message.message_id)
                sent += 1
            except Forbidden as exc:
                problems.append(f'{name}: blocked the bot'
                                if "bot was blocked" in str(exc).lower()
                                else f'{name}: permission error ({exc})')
            except BadRequest as exc:
                problems.append(f'{name}: has never messaged the bot'
                                if "chat not found" in str(exc).lower()
                                else f'{name}: bad request ({exc})')
            except RetryAfter:
                problems.append(f'{name}: still rate limited after 3 attempts')
            except (TelegramError, ValueError) as exc:
                problems.append(f'{name}: {exc}')

            # A progress line per recipient doubled the message volume and the
            # rate-limit pressure; report periodically instead.
            if index % BROADCAST_PROGRESS_EVERY == 0:
                await context.bot.send_message(
                    chat_id=current_chat_id,
                    text=f'progress: {index}/{len(recipients)} processed, {sent} delivered')
            await asyncio.sleep(BROADCAST_DELAY_SECONDS)

        summary = f'done: {sent}/{len(recipients)} delivered'
        if problems:
            summary += f', {len(problems)} failed'
        await context.bot.send_message(chat_id=current_chat_id, text=summary)
        for chunk in _chunk_lines(problems, MAX_MESSAGE_LENGTH):
            await context.bot.send_message(chat_id=current_chat_id, text=chunk)

    except Exception:
        logger.exception("broadcast aborted")
        await report_error(context.bot, current_chat_id,
                           'Broadcast aborted; details are in the bot log.')
    return ConversationHandler.END


def _chunk_lines(lines, limit: int):
    """Group lines into messages under Telegram's length limit."""
    buffer = ''
    for line in lines:
        if len(buffer) + len(line) + 1 > limit:
            if buffer:
                yield buffer
            buffer = line
        else:
            buffer = f'{buffer}\n{line}' if buffer else line
    if buffer:
        yield buffer


async def report_error(bot, chat_id, msg):
    """Tell the super admin, and the acting admin if that is someone else.

    This used to call time.sleep(1), which blocks the event loop and so stalled
    the entire bot for every error reported during a broadcast.
    """
    logger.warning("%s", msg)
    if SUPER_ADMIN_CHAT_ID:
        await bot.send_message(chat_id=SUPER_ADMIN_CHAT_ID, text=msg)
        if chat_id != SUPER_ADMIN_CHAT_ID:
            await asyncio.sleep(1)
            await bot.send_message(chat_id=chat_id, text=msg)
    elif chat_id:
        await bot.send_message(chat_id=chat_id, text=msg)


async def show_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('MENU'),
                                   reply_markup=menu_markup())


async def send_location(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id,
                                   text=get_text('LOCATION'), parse_mode=ParseMode.HTML)


async def send_schedule(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('SCHEDULE'))


async def send_interview(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('INTERVIEW'))


async def send_tutor_time(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('TUTOR_TIME'), reply_markup=None)


async def send_about_us(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id,
                                   text=get_text('ABOUT_US'), parse_mode=ParseMode.HTML)


async def send_connect(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('GOT_QUESTIONS'))


async def close_registration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_chat.id):
        return
    state.set_registration_closed(True)
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('REGISTRATION_CLOSED'))


async def open_registration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_chat.id):
        return
    state.set_registration_closed(False)
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('REGISTRATION_OPENED'))


async def restart_bot(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_chat.id):
        return
    await context.bot.send_message(chat_id=update.effective_chat.id, text=get_text('RESTART_BOT'))
    # Stop polling and the job queue cleanly, then exit; the container's restart
    # policy brings the bot back. os.execv replaced the process mid-poll, leaving
    # the Telegram long-poll connection abandoned.
    logger.info("restart requested by %s; shutting down", update.effective_chat.id)
    context.application.create_task(_shutdown(context.application))


async def _shutdown(application) -> None:
    await asyncio.sleep(1)  # let the acknowledgement reach Telegram first
    application.stop_running()


async def reload_config_if_changed(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Pick up configuration edits without a restart.

    The bot polls the store's version counter rather than being signalled, so
    neither container needs to know the other is running.
    """
    try:
        if texts.refresh_if_stale():
            logger.info("configuration reloaded after an edit")
    except Exception:
        logger.exception("could not reload the configuration")


async def send_daily_reminder(context: ContextTypes.DEFAULT_TYPE):
    if not SUPER_ADMIN_CHAT_ID:
        return
    message = "🌞 Good morning! Bot is running normally!"
    await context.bot.send_message(chat_id=SUPER_ADMIN_CHAT_ID, text=message,
                                   parse_mode=ParseMode.HTML)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Last-resort handler so a failure is neither silent nor fatal.

    Without this registered, an exception raised in any handler went only to
    the logs and the user was left staring at an unanswered message.
    """
    logger.exception("unhandled error while processing an update", exc_info=context.error)
    chat = getattr(getattr(update, 'effective_chat', None), 'id', None)
    if chat:
        try:
            await context.bot.send_message(chat_id=chat, text=get_text('UNEXPECTED_ERROR'))
        except TelegramError:
            logger.warning("could not notify chat %s about the error", chat)
    if SUPER_ADMIN_CHAT_ID and chat != SUPER_ADMIN_CHAT_ID:
        try:
            await context.bot.send_message(
                chat_id=SUPER_ADMIN_CHAT_ID,
                text=f'Error while handling an update from {chat}:\n'
                     f'{"".join(traceback.format_exception_only(type(context.error), context.error)).strip()}')
        except TelegramError:
            logger.warning("could not notify the super admin about the error")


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


def local_time(hour: int, minute: int) -> dtime:
    """A timezone-aware time for the job queue.

    This used to convert to UTC using *today's* offset, so a job scheduled in
    winter fired an hour off all summer. A tz-aware time lets the scheduler
    resolve the offset per run, which is what makes it DST-correct. The old
    default was also "Europe/Kiev", a deprecated alias for "Europe/Kyiv".
    """
    return dtime(hour, minute, tzinfo=ZoneInfo(TIMEZONE))


MENU_HANDLERS = (
    ('LOCATION_BUTTON', send_location),
    ('SCHEDULE_BUTTON', send_schedule),
    ('INTERVIEW_BUTTON', send_interview),
    ('TUTOR_TIME_BUTTON', send_tutor_time),
    ('ABOUT_US_BUTTON', send_about_us),
    ('GOT_QUESTIONS_BUTTON', send_connect),
)


def configure_logging() -> None:
    """Set up logging, and silence libraries that leak or spam.

    httpx logs the full URL of every request at INFO, and python-telegram-bot
    puts the bot token in the URL path -- so the token was being written in
    clear text to the container log on every single getUpdates poll, several
    times a minute. apscheduler is merely noisy.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )
    for noisy in ("httpx", "httpcore", "apscheduler", "googleapiclient.discovery_cache"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def main():
    configure_logging()
    logger.info("starting up")

    try:
        config.validate()
    except config.ConfigError as exc:
        logger.error("%s", exc)
        raise SystemExit(2) from exc

    os.makedirs('data', exist_ok=True)

    # Mirror the spreadsheet locally before serving anything. The old sequence
    # printed "ready" even when all three of these had failed.
    if not store.refresh_texts():
        logger.error(
            "no texts available from the spreadsheet or the local cache; "
            "every message would render as a [KEY] placeholder"
        )
        raise SystemExit(1)
    store.backup()
    store.sync_cache()

    logger.info('registration is %s',
                'closed' if state.registration_is_closed() else 'open')
    logger.info('admins: %s', sorted(ADMIN_CHAT_IDS))
    granted = sorted(admins.granted_ids())
    if granted:
        logger.info('admins granted in the config UI: %s', granted)
    logger.info('ready')

    # Persist conversation state: a restart used to drop every in-progress
    # registration mid-flow, and /restart_bot makes restarts routine.
    persistence = PicklePersistence(filepath=str(PERSISTENCE_PATH))
    application = Application.builder().token(BOT_TOKEN).persistence(persistence).build()

    job_queue = application.job_queue

    if job_queue:
        job_queue.run_daily(send_daily_reminder, time=local_time(9, 0), days=tuple(range(7)))
        job_queue.run_daily(send_daily_reminder, time=local_time(21, 0), days=tuple(range(7)))
        job_queue.run_repeating(
            reload_config_if_changed,
            interval=CONFIG_POLL_SECONDS,
            first=CONFIG_POLL_SECONDS,
            name="reload_config_if_changed",
        )
        logger.info("daily heartbeats scheduled for 09:00 and 21:00 %s", TIMEZONE)
        logger.info("watching for configuration edits every %ds", CONFIG_POLL_SECONDS)
    else:
        logger.warning("no job queue available; daily heartbeats are disabled")

    application.add_handler(CommandHandler('start', start_command))
    application.add_handler(CommandHandler('menu', show_menu))
    for text_key, handler in MENU_HANDLERS:
        application.add_handler(MessageHandler(TextEquals(text_key), handler))

    send_spam_conversation_handler = ConversationHandler(
        entry_points=[CommandHandler('spam_message', spam_message)],
        states={
            SPAM_MESSAGE: [MessageHandler(filters.ALL & (~ filters.COMMAND), ask_spam_message_text)],
        },
        fallbacks=[CommandHandler('cancel', cancel_conversation)],
        per_message=False
    )

    register_conversation_handler = ConversationHandler(
        entry_points=[MessageHandler(TextEquals('REGISTRATION_BUTTON'), ask_name)],
        states={
            ENTER_PHONE: [MessageHandler(filters.TEXT & (~ filters.COMMAND), ask_phone)],
            ENTER_SEX: [MessageHandler(filters.TEXT & (~ filters.COMMAND), ask_sex)],
            ENTER_UNI: [MessageHandler(filters.TEXT & (~ filters.COMMAND), ask_uni)],
            ENTER_COURSE: [MessageHandler(filters.TEXT & (~ filters.COMMAND), ask_course)],
            ENTER_VISITED: [MessageHandler(filters.TEXT & (~ filters.COMMAND), ask_visited)],
            SPECIFY_VISITED: [MessageHandler(filters.TEXT & (~ filters.COMMAND), specify_visited)],
            ENTER_HOW_COME: [
                CallbackQueryHandler(button_how_come, pattern=EVENT_CALLBACK_PATTERN),
                MessageHandler(filters.TEXT & (~ filters.COMMAND), specified_visited_typed),
            ],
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
    application.add_error_handler(on_error)

    application.run_polling()


if __name__ == '__main__':
    main()
