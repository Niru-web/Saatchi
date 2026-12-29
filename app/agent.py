"""The Saatchi agent: one turn = load memory -> assemble context -> Gemini with tools -> save memory."""
import json

from google import genai
from google.genai import types

from . import config
from .context import ContextAssembler
from .knowledge import KnowledgeStore
from .memory import CustomerMemory
from .phone import normalize_phone
from .tools import DECLARATIONS, ToolRunner

MAX_TOOL_ROUNDS = 5


class SaatchiAgent:
    def __init__(self):
        if not config.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY is missing. Add it to the .env file.")
        self.client = genai.Client(api_key=config.GEMINI_API_KEY)
        self.worker = json.loads((config.DATA_DIR / "worker.json").read_text(encoding="utf-8"))
        self.memory = CustomerMemory()
        self.assembler = ContextAssembler(self.worker, KnowledgeStore())
        self.tools = [types.Tool(function_declarations=DECLARATIONS)]

    def handle_message(self, raw_phone: str, message: str) -> str:
        phone = normalize_phone(raw_phone)
        record = self.memory.load(phone)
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
        runner = ToolRunner(self.worker, record)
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
                result = runner.run(call.name, dict(call.args or {}))
                print(f"  [tool] {call.name}({dict(call.args or {})}) -> {result}")
                parts.append(types.Part.from_function_response(name=call.name, response={"result": result}))
            contents.append(types.Content(role="user", parts=parts))

        if not reply:
            reply = f"Sorry, I could not finish that. I have passed your message to {self.worker['name']}."

        CustomerMemory.add_turn(record, "user", message)
        CustomerMemory.add_turn(record, "assistant", reply)
        self.memory.save(record)
        return reply
