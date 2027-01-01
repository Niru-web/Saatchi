"""The Saatchi agent: one turn = load memory -> assemble context -> Gemini with tools -> save memory."""
import json

from google import genai
from google.genai import types

from . import bookings, config, language
from .context import ContextAssembler
from .knowledge import KnowledgeStore
from .memory import CustomerMemory
from .phone import normalize_phone
from .tools import DECLARATIONS, ToolRunner

MAX_TOOL_ROUNDS = 5

_NOT_FINISHED = {
    language.ENGLISH: "Sorry, I could not finish that. I have passed your message to {worker}.",
    language.TANGLISH: "Sorry, ennaala adha mudikka mudiyala. Unga message-a {worker}-kitta solliten.",
    language.TAMIL: "மன்னிக்கவும், என்னால் அதை முடிக்க முடியவில்லை. உங்கள் செய்தியை {worker} அவர்களிடம் சொல்லிவிட்டேன்.",
    language.HINDI: "माफ़ कीजिए, मैं यह पूरा नहीं कर सका। मैंने आपका संदेश {worker} को भेज दिया है।",
}


class SaatchiAgent:
    def __init__(self):
        if not config.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY is missing. Add it to the .env file.")
        self.client = genai.Client(api_key=config.GEMINI_API_KEY)
        self.worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
        self.memory = CustomerMemory()
        self.assembler = ContextAssembler(self.worker, KnowledgeStore())
        self.new_jobs = []  # job IDs booked in the last turn
        self.tools = [types.Tool(function_declarations=DECLARATIONS)]

    def handle_message(self, raw_phone: str, message: str) -> str:
        self.new_jobs = []
        phone = normalize_phone(raw_phone)
        record = self.memory.load(phone)
        bookings.sync_jobs(record)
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
        reply = ""
        for _ in range(MAX_TOOL_ROUNDS):
            resp = self.client.models.generate_content(model=config.GEMINI_MODEL, contents=contents, config=cfg)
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
                    break
                print(f"  [tool] {call.name}({dict(call.args or {})}) -> {result}")
                parts.append(types.Part.from_function_response(name=call.name, response={"result": result}))
            if runner.replies:
                # A booking was changed: the answer comes from the calendar, not from the model
                reply = "\n\n".join(runner.replies)
                break
            contents.append(types.Content(role="user", parts=parts))

        if not reply:
            reply = _NOT_FINISHED[lang].format(worker=self.worker["name"])

        if not runner.replies:
            reply = bookings.checked_reply(reply, phone, lang)

        CustomerMemory.add_turn(record, "user", message)
        CustomerMemory.add_turn(record, "assistant", reply)
        try:
            self.memory.save(record)
        except Exception as e:
            if not runner.replies:
                raise
            print("Saving the chat failed:", type(e).__name__)  # sync_jobs() corrects the memory next time
        return reply
