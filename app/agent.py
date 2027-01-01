"""The Saatchi agent: one turn = load memory -> assemble context -> Gemini with tools -> save memory."""
import json

from google import genai
from google.genai import types

from . import address_check, booking_requests, bookings, config, language, same_service
from .context import ContextAssembler
from .knowledge import KnowledgeStore
from .memory import CustomerMemory
from .phone import normalize_phone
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


def not_finished_text(lang: str, passed: bool, worker_name: str) -> str:
    return _NOT_FINISHED[lang][PASSED if passed else NOT_PASSED].format(worker=worker_name)


class SaatchiAgent:
    def __init__(self, pass_to_worker=None):
        """pass_to_worker(name, sender, message) sends a message to the worker and returns True only if that worked."""
        self.pass_to_worker = pass_to_worker
        if not config.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY is missing. Add it to the .env file.")
        self.client = genai.Client(api_key=config.GEMINI_API_KEY)
        self.worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
        self.memory = CustomerMemory()
        self.assembler = ContextAssembler(self.worker, KnowledgeStore())
        self.new_jobs = []  # job IDs booked in the last turn
        self.buttons = ""  # Telegram buttons for the last reply
        self.tools = [types.Tool(function_declarations=DECLARATIONS)]

    def _not_finished(self, record: dict, message: str, sender: str, runner: ToolRunner) -> str:
        """The answer when the AI model gave none."""
        passed = False
        try:
            passed = bool(self.pass_to_worker and self.pass_to_worker(record.get("name") or "", sender, message))
        except Exception as e:
            print("Passing the message to the worker failed:", type(e).__name__)
        return not_finished_text(runner.lang, passed, self.worker["name"])

    def handle_message(self, raw_phone: str, message: str, sender: str = "") -> str:
        """sender: how the worker can recognise or reach the customer, e.g. 'Meena (@meena)' or a phone number."""
        self.new_jobs, self.buttons = [], ""
        phone = normalize_phone(raw_phone)
        record = self.memory.load(phone)
        bookings.sync_jobs(record)
        for check in (address_check, same_service):
            answer = check.typed_answer(record, message)
            if answer:
                return self._by_code(record, message, lambda runner: self._answer(runner, check, answer))
        request = booking_requests.parse(message)
        if request:
            return self._by_code(record, message, lambda runner: runner.run(request, {}) and runner.replies[-1])
        lang = language.of_customer(record, message)
        system, recent = self.assembler.build(record, message)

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
        runner = ToolRunner(self.worker, record, lang)
        self.new_jobs = runner.booked
        reply, failed = "", False
        for _ in range(MAX_TOOL_ROUNDS):
            try:
                resp = self.client.models.generate_content(model=config.GEMINI_MODEL, contents=contents, config=cfg)
            except Exception as e:  # e.g. the Gemini limit is reached (429), or no connection
                print("AI model failed:", type(e).__name__, getattr(e, "code", ""))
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
                print(f"  [tool] {call.name}({dict(call.args or {})}) -> {result}")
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
        elif not reply:
            reply = self._not_finished(record, message, sender, runner)

        CustomerMemory.add_turn(record, "user", message)
        CustomerMemory.add_turn(record, "assistant", reply)
        try:
            self.memory.save(record)
        except Exception as e:
            if by_model or (runner.buttons and len(runner.replies) == 1):
                raise  # a question that is not saved could never be answered
            print("Saving the chat failed:", type(e).__name__)  # sync_jobs() corrects the memory next time
        self.buttons = runner.buttons
        return reply

    def booking_tap(self, raw_phone: str, check, answer: str, check_id: str) -> tuple[bool, str]:
        """A tap on a button of address_check or same_service (check). (False, short note) when that question is closed."""
        self.new_jobs, self.buttons = [], ""
        record = self.memory.load(normalize_phone(raw_phone))
        bookings.sync_jobs(record)
        lang = language.of_customer(record)
        asked = check.current(record)
        closed = address_check.CONFIRMED if check is address_check else same_service.ADD
        known = check is address_check or answer == same_service.ADD or answer in (asked or {}).get("jobs", [])
        if not asked or asked["id"] != check_id or asked["status"] == closed or not known:
            return False, address_check.TEXTS[lang]["old"]
        texts = check.TEXTS[lang]
        return True, self._by_code(record, texts.get(answer) or f"{texts[same_service.MOVE]}: {answer}",
                                   lambda runner: self._answer(runner, check, answer))

    @staticmethod
    def _answer(runner: ToolRunner, check, answer: str) -> str:
        return (runner.answer_address if check is address_check else runner.answer_service)(answer)

    def _by_code(self, record: dict, message: str, act) -> str:
        """A turn without the AI model. act(runner) does the work and returns the reply."""
        runner = ToolRunner(self.worker, record, language.of_customer(record, message))
        reply = act(runner)
        self.new_jobs = runner.booked
        CustomerMemory.add_turn(record, "user", message)
        CustomerMemory.add_turn(record, "assistant", reply)
        try:
            self.memory.save(record)
        except Exception as e:
            if not runner.booked and not runner.changed:
                raise
            print("Saving the chat failed:", type(e).__name__)
        self.buttons = runner.buttons
        return reply
