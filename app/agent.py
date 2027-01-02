"""The Saatchi agent: one turn = load memory -> assemble context -> Gemini with tools -> save memory."""
import threading

from google import genai
from google.genai import types

from . import address_check, alerts, booking_requests, bookings, channels, config, contact_check, language, limits, same_person, same_service, workers
from .context import ContextAssembler
from .knowledge import for_worker
from .memory import CustomerMemory, customer_lock
from .tools import DECLARATIONS, ToolRunner

MAX_TOOL_ROUNDS = 5

# When the AI model gives no answer. PASSED is only for when the worker really got the message
PASSED, NOT_PASSED = "passed", "not_passed"
_NOT_FINISHED = {
    language.ENGLISH: {
        PASSED: "Sorry, I could not finish that. I have passed your message to {worker}.",
        NOT_PASSED: "Sorry, I could not finish that. Please send it again in a few minutes.",
    },
    language.TANGLISH: {
        PASSED: "Sorry, ennaala adha mudikka mudiyala. Unga message-a {worker}-kitta solliten.",
        NOT_PASSED: "Sorry, ennaala adha mudikka mudiyala. Konjam neram kazhichu thirumba anuppunga.",
    },
    language.TAMIL: {
        PASSED: "மன்னிக்கவும், என்னால் அதை முடிக்க முடியவில்லை. உங்கள் செய்தியை {worker} அவர்களிடம் சொல்லிவிட்டேன்.",
        NOT_PASSED: "மன்னிக்கவும், என்னால் அதை முடிக்க முடியவில்லை. சில நிமிடங்கள் கழித்து மீண்டும் அனுப்புங்கள்.",
    },
    language.HINDI: {
        PASSED: "माफ़ कीजिए, मैं यह पूरा नहीं कर सका। मैंने आपका संदेश {worker} को भेज दिया है।",
        NOT_PASSED: "माफ़ कीजिए, मैं यह पूरा नहीं कर सका। कृपया कुछ मिनट बाद फिर से भेजिए।",
    },
}


_ASKED = {  # the worker was asked, but the AI model then gave no answer
    language.ENGLISH: {"ask": "I have asked {worker} about this: {what}. The answer will come in this chat.",
                       "danger": "⚠️ If there is danger, stay away from it and call your local emergency number."},
    language.TANGLISH: {"ask": "{worker}-kitta idha kettuten: {what}. Badhil indha chat-la varum.",
                        "danger": "⚠️ Aabathu-na, kitta pogaadheenga, unga oor emergency number-ku call pannunga."},
    language.TAMIL: {"ask": "{worker} அவர்களிடம் இதைக் கேட்டிருக்கிறேன்: {what}. பதில் இந்த சாட்டில் வரும்.",
                     "danger": "⚠️ ஆபத்து என்றால், அருகில் போகாதீர்கள், உங்கள் ஊர் அவசர எண்ணை அழையுங்கள்."},
    language.HINDI: {"ask": "मैंने {worker} से इसके बारे में पूछा है: {what}. जवाब इसी चैट में आएगा।",
                     "danger": "⚠️ खतरा हो तो उससे दूर रहिए और अपने यहाँ के इमरजेंसी नंबर पर फ़ोन कीजिए।"},
}


def asked_text(lang: str, asked: list, worker_name: str) -> str:
    texts = _ASKED[lang]
    text = texts["ask"].format(worker=worker_name, what="; ".join(summary.strip(" .") for _, summary in asked))
    return text + (f"\n\n{texts['danger']}" if any(kind == "emergency" for kind, _ in asked) else "")


def not_finished_text(lang: str, passed: bool, worker_name: str) -> str:
    return _NOT_FINISHED[lang][PASSED if passed else NOT_PASSED].format(worker=worker_name)


class SaatchiAgent:
    """One agent can serve many customers at the same time, each request in its own thread."""

    def __init__(self, pass_to_worker=None):
        """pass_to_worker(name, sender, message, customer_id) sends a message to the worker and returns True only if that worked."""
        self.pass_to_worker = pass_to_worker
        if not config.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY is missing. Add it to the .env file.")
        self.client = genai.Client(api_key=config.GEMINI_API_KEY)
        self.memory = CustomerMemory()
        self._last = threading.local()
        self.tools = [types.Tool(function_declarations=DECLARATIONS)]

    @property
    def worker(self) -> dict:
        """The one this turn belongs to, see workers.acting_for()."""
        return workers.current()

    # What belongs to the last reply of this thread. Another customer's request runs in another thread and cannot change it
    @property
    def new_jobs(self) -> list[str]:
        """Job IDs booked in the last turn."""
        return getattr(self._last, "new_jobs", [])

    @new_jobs.setter
    def new_jobs(self, value: list[str]) -> None:
        self._last.new_jobs = value

    @property
    def buttons(self) -> str:
        """Telegram buttons for the last reply."""
        return getattr(self._last, "buttons", "")

    @buttons.setter
    def buttons(self, value: str) -> None:
        self._last.buttons = value

    @property
    def needs_contact(self) -> bool:
        """The customer was just asked for name and number, see contact_check.py."""
        return getattr(self._last, "needs_contact", False)

    @needs_contact.setter
    def needs_contact(self, value: bool) -> None:
        self._last.needs_contact = value

    def _load(self, customer_id: str) -> dict:
        """The customer's memory, with what the same person said and booked on another channel."""
        record = self.memory.load(customer_id)
        same_person.fill(record)
        bookings.sync_jobs(record)
        return record

    def _not_finished(self, record: dict, message: str, sender: str, runner: ToolRunner, pass_on) -> str:
        """The answer when the AI model gave none."""
        passed = False
        try:
            pass_on = pass_on or self.pass_to_worker
            if channels.of(record["_id"]) == channels.TELEGRAM:
                sender = ", ".join(filter(None, (sender, contact_check.worker_line(record))))
            passed = bool(pass_on and pass_on(record.get("name") or "", sender, message, record["_id"]))
        except Exception as e:
            print("Passing the message to the worker failed:", type(e).__name__)
        return not_finished_text(runner.lang, passed, self.worker["name"])

    def handle_message(self, raw_id: str, message: str, sender: str = "", pass_on=None) -> str:
        """pass_on: used instead of pass_to_worker. raw_id: see channels.customer_id(). sender: how the worker can recognise or reach the customer, e.g. 'Meena (@meena)' or a phone number."""
        phone = channels.customer_id(raw_id)
        with customer_lock(phone):
            return self._handle_message(phone, message, sender, pass_on)

    def _handle_message(self, phone: str, message: str, sender: str, pass_on) -> str:
        self.new_jobs, self.buttons, self.needs_contact = [], "", False
        record = self._load(phone)
        for check in (address_check, same_service):
            answer = check.typed_answer(record, message)
            if answer:
                return self._by_code(record, message, lambda runner: self._answer(runner, check, answer))
        number = contact_check.typed(record, message)
        if number:
            return self._give_phone(record, sender.partition(" (@")[0], number, False)
        request = booking_requests.parse(message)
        if request:
            return self._by_code(record, message, lambda runner: runner.run(request, {}) and runner.replies[-1])
        lang = language.of_customer(record, message)
        worker = self.worker
        system, recent = ContextAssembler(worker, for_worker(worker)).build(record, message)

        contents = [
            types.Content(role="user" if t["role"] == "user" else "model", parts=[types.Part(text=t["text"])])
            for t in recent
        ]
        contents.append(types.Content(role="user", parts=[types.Part(text=message)]))

        cfg = types.GenerateContentConfig(
            system_instruction=system,
            tools=self.tools,
            temperature=0.3,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        runner = ToolRunner(worker, record, lang)
        self.new_jobs = runner.booked
        reply, failed = "", False
        for n in range(MAX_TOOL_ROUNDS):
            if channels.of(phone) != channels.WEB:
                if not limits.model.telegram(first=n == 0):
                    print("This worker's share of the Gemini limit is used")
                    break
            elif not limits.model.web(first=n == 0):
                print("The website's share of the Gemini limit is used")
                break
            try:
                resp = self.client.models.generate_content(model=config.GEMINI_MODEL, contents=contents, config=cfg)
            except Exception as e:  # e.g. the Gemini limit is reached (429), or no connection
                print("AI model failed:", type(e).__name__, getattr(e, "code", ""))
                alerts.ai_failed(getattr(e, "code", None))
                break
            calls = resp.function_calls or []
            if not calls:
                reply = (resp.text or "").strip()
                break
            contents.append(resp.candidates[0].content)
            parts = []
            for call in calls:
                try:
                    result = runner.run(call.name, dict(call.args or {}))
                except Exception as e:
                    if not runner.replies:
                        raise
                    # An earlier call in this turn did change a booking, and the customer must hear that
                    print("Tool failed:", call.name, type(e).__name__)
                    failed = True
                    break
                print("  [tool]", call.name)  # not what is in it: logs are no place for names and addresses
                parts.append(types.Part.from_function_response(name=call.name, response={"result": result}))
            # After one cancel or move the model is asked again: it may send them one by one ("cancel both")
            if failed or runner.finished or runner.buttons or runner.booked:
                break
            contents.append(types.Content(role="user", parts=parts))
        if runner.replies:
            # A booking was changed or shown: the answer comes from the calendar, not from the model
            reply = "\n\n".join(runner.replies)

        by_model = bool(reply) and not runner.replies
        if by_model:
            reply = language.am_pm(bookings.checked_reply(reply, phone, lang))
        elif not reply and runner.asked:  # the worker has the request already: one alert is enough
            reply = asked_text(lang, runner.asked, self.worker["name"])
        elif not reply:
            reply = runner.waiting or self._not_finished(record, message, sender, runner, pass_on)

        told = by_model or bool(runner.asked) and not runner.replies
        if told and runner.needs_contact:  # the worker was asked something, and has nobody to call yet
            reply += "\n\n" + contact_check.call_text(record, lang, self.worker["name"])
        self._ask_number(runner, told)
        CustomerMemory.add_turn(record, "user", message)
        CustomerMemory.add_turn(record, "assistant", reply)
        try:
            self.memory.save(record)
        except Exception as e:
            if by_model or runner.needs_contact or (runner.buttons and len(runner.replies) == 1):
                raise  # a question that is not saved could never be answered
            print("Saving the chat failed:", type(e).__name__)  # sync_jobs() corrects the memory next time
        self.buttons, self.needs_contact = runner.buttons, runner.needs_contact
        return reply

    @staticmethod
    def _ask_number(runner: ToolRunner, asked: bool) -> None:
        """The button of Telegram that sends the number, under a reply that asks for it."""
        if runner.needs_contact and (asked or runner.finished) and not runner.buttons and channels.of(runner.phone) == channels.TELEGRAM:
            runner.buttons = contact_check.keyboard(runner.lang)

    def give_phone(self, raw_id: str, name: str, phone: str, verified: bool) -> str:
        """A customer of Telegram sent a number, or proved it on the website with a code. Goes on with the booking that waited for it."""
        customer_id = channels.customer_id(raw_id)
        with customer_lock(customer_id):
            self.new_jobs, self.buttons, self.needs_contact = [], "", False
            record = self._load(customer_id)
            return self._give_phone(record, name, phone, verified)

    def _give_phone(self, record: dict, name: str, phone: str, verified: bool) -> str:
        contact_check.give(record, record.get("name") or name, phone, verified)
        reply = self._by_code(record, "(sent the mobile number)", lambda runner: runner.answer_contact())
        if channels.of(record["_id"]) == channels.TELEGRAM:
            self.buttons = self.buttons or contact_check.NO_KEYBOARD
        return reply

    def booking_tap(self, raw_id: str, check, answer: str, check_id: str) -> tuple[bool, str]:
        """A tap on a button of address_check or same_service (check). (False, short note) when that question is closed."""
        phone = channels.customer_id(raw_id)
        with customer_lock(phone):
            return self._booking_tap(phone, check, answer, check_id)

    def _booking_tap(self, phone: str, check, answer: str, check_id: str) -> tuple[bool, str]:
        self.new_jobs, self.buttons, self.needs_contact = [], "", False
        record = self._load(phone)
        lang = language.of_customer(record)
        asked = check.current(record)
        closed = address_check.CONFIRMED if check is address_check else same_service.ADD
        known = check is address_check or answer == same_service.ADD or answer in (asked or {}).get("jobs", [])
        if not asked or asked["id"] != check_id or asked["status"] == closed or not known:
            return False, address_check.TEXTS[lang]["old"]
        texts = check.TEXTS[lang]
        return True, self._by_code(record, texts.get(answer) or f"{texts[same_service.MOVE]}: {answer}",
                                   lambda runner: self._answer(runner, check, answer))

    def book_items(self, raw_id: str, shown: str, *booking) -> str:
        """A booking put together on the website, without the AI model. booking: see ToolRunner.book_items()"""
        phone = channels.customer_id(raw_id)
        with customer_lock(phone):
            self.new_jobs, self.buttons, self.needs_contact = [], "", False
            record = self._load(phone)
            return self._by_code(record, shown, lambda runner: runner.book_items(*booking))

    def ticket_tap(self, raw_id: str, shown: str, *answer) -> str:
        """A button on a website ticket. answer: see ToolRunner.answer_ticket()"""
        phone = channels.customer_id(raw_id)
        with customer_lock(phone):
            self.new_jobs, self.buttons, self.needs_contact = [], "", False
            record = self._load(phone)
            return self._by_code(record, shown, lambda runner: runner.answer_ticket(*answer))

    def give_contact(self, raw_id: str, name: str, phone: str) -> tuple[str, str]:
        """Show the number back to the customer: (question, buttons). Not added to the turns, which the AI model reads."""
        customer_id = channels.customer_id(raw_id)
        with customer_lock(customer_id):
            self.new_jobs, self.buttons, self.needs_contact = [], "", False
            record = self.memory.load(customer_id)
            question = contact_check.ask(record, name, phone, language.of_customer(record))
            self.memory.save(record)
            return question

    def contact_tap(self, raw_id: str, answer: str, check_id: str) -> tuple[bool, str]:
        """(True, reply) when the number was confirmed."""
        customer_id = channels.customer_id(raw_id)
        with customer_lock(customer_id):
            self.new_jobs, self.buttons, self.needs_contact = [], "", False
            record = self._load(customer_id)
            lang = language.of_customer(record)
            check = contact_check.current(record)
            if not check or check["id"] != check_id or "phone" not in check:
                return False, address_check.TEXTS[lang]["old"]
            if answer != contact_check.YES:
                self.needs_contact = True
                return False, contact_check.TEXTS[lang]["again"]
            return True, self._by_code(record, contact_check.TEXTS[lang][answer], lambda runner: runner.answer_contact())

    @staticmethod
    def _answer(runner: ToolRunner, check, answer: str) -> str:
        return (runner.answer_address if check is address_check else runner.answer_service)(answer)

    def _by_code(self, record: dict, message: str, act) -> str:
        """A turn without the AI model. act(runner) does the work and returns the reply."""
        runner = ToolRunner(self.worker, record, language.of_customer(record, message))
        reply = act(runner)
        self._ask_number(runner, False)
        self.new_jobs = runner.booked
        CustomerMemory.add_turn(record, "user", message)
        CustomerMemory.add_turn(record, "assistant", reply)
        try:
            self.memory.save(record)
        except Exception as e:
            if not runner.booked and not runner.changed:
                raise
            print("Saving the chat failed:", type(e).__name__)
        self.buttons, self.needs_contact = runner.buttons, runner.needs_contact
        return reply
