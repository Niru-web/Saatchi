"""Runs beside the bot and the reminders, so it can still speak when one of them stops: alerts and the daily backup."""
import time

from . import alerts, backup

CHECK_SECONDS = 60


def run_forever(send_file, admin_chat) -> None:
    """admin_chat() gives the Telegram account of the admin."""
    started = False
    while True:
        try:
            if not started:
                alerts.tell_if_it_was_down()
                started = True
            alerts.check()
            backup.send_due(send_file, admin_chat())
        except Exception as e:  # e.g. database not reachable
            print("Caretaker failed:", type(e).__name__)
        time.sleep(CHECK_SECONDS)
