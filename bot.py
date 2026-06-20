import os
import io
import re
import time
import requests
import telebot
import pandas as pd
from agent import analyze

if os.path.exists(".env"):
    for line in open(".env"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k, v)

token = os.environ.get("TELEGRAM_BOT_TOKEN")
if not token:
    raise SystemExit("Не задан TELEGRAM_BOT_TOKEN (см. .env.example)")

bot = telebot.TeleBot(token)
api_url = f"https://api.telegram.org/bot{token}"


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def md_to_html(text):
    out = esc(text)
    lines = []
    for line in out.split("\n"):
        m = re.match(r"^\s*#{1,6}\s+(.*)$", line)
        lines.append(f"<b>{m.group(1)}</b>" if m else line)
    out = "\n".join(lines)
    out = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)
    out = re.sub(r"`([^`]+?)`", r"<code>\1</code>", out)
    return out


def strip_md(text):
    out = re.sub(r"^\s*#{1,6}\s+", "", text, flags=re.M)
    out = re.sub(r"\*\*(.+?)\*\*", r"\1", out)
    out = re.sub(r"`([^`]+?)`", r"\1", out)
    return out


def stream_report(chat_id, text, chunk=80, delay=0.25):
    plain = strip_md(text)
    ok = True
    shown = 0
    while shown < len(plain) and ok:
        shown = min(shown + chunk, len(plain))
        try:
            resp = requests.post(f"{api_url}/sendMessageDraft",
                                 json={"chat_id": chat_id, "draft_id": 1,
                                       "text": plain[:shown]}, timeout=20)
            ok = resp.json().get("ok", False)
        except Exception:
            ok = False
        if ok:
            time.sleep(delay)
    try:
        bot.send_message(chat_id, md_to_html(text), parse_mode="HTML")
    except Exception:
        bot.send_message(chat_id, plain)


@bot.message_handler(commands=["start", "help"])
def start(message):
    bot.reply_to(message,
                 "Привет! Пришли мне таблицу файлом (CSV или Excel).\n"
                 "В подписи к файлу можешь написать, на что обратить внимание.\n"
                 "Я проанализирую данные и пришлю отчёт с графиками.")


@bot.message_handler(content_types=["document"])
def handle_file(message):
    name = message.document.file_name.lower()
    if not name.endswith((".csv", ".xlsx", ".xls")):
        bot.reply_to(message, "Поддерживаю только CSV и Excel (.csv, .xlsx, .xls).")
        return

    bot.reply_to(message, "Получил файл, анализирую... это займёт несколько секунд.")
    file_info = bot.get_file(message.document.file_id)
    data = bot.download_file(file_info.file_path)

    try:
        if name.endswith(".csv"):
            df = pd.read_csv(io.BytesIO(data))
        else:
            df = pd.read_excel(io.BytesIO(data))
    except Exception as e:
        bot.reply_to(message, f"Не смог прочитать файл: {e}")
        return

    if len(df) == 0:
        bot.reply_to(message, "Таблица пустая.")
        return

    instruction = message.caption or ""
    step = [0]

    def on_step(code, result):
        step[0] += 1
        html = (f"🔧 <b>Шаг {step[0]}</b>: агент написал и выполнил код\n"
                f'<pre><code class="language-python">{esc(code[:1200])}</code></pre>\n'
                f"→ результат:\n<pre>{esc(result[:500])}</pre>")
        try:
            bot.send_message(message.chat.id, html, parse_mode="HTML")
        except Exception:
            bot.send_message(message.chat.id,
                             f"🔧 Шаг {step[0]}:\n{code[:1200]}\n→ {result[:500]}")

    try:
        report, charts = analyze(df, instruction, on_step=on_step)
    except Exception as e:
        bot.reply_to(message, f"Ошибка анализа: {e}")
        return

    bot.send_message(message.chat.id, "📊 Итоговый отчёт:")
    if len(report) <= 4096:
        stream_report(message.chat.id, report)
    else:
        for i in range(0, len(report), 4000):
            bot.send_message(message.chat.id, report[i:i + 4000])
    for img in charts:
        bot.send_photo(message.chat.id, img)


@bot.message_handler(func=lambda m: True)
def other(message):
    bot.reply_to(message, "Пришли таблицу файлом (CSV или Excel), и я её проанализирую.")


print("Бот запущен.")
bot.infinity_polling()
