# Saatchi - 24/7 AI admin agent for contract workers

Saatchi answers a worker's customers on WhatsApp, day and night. It remembers each customer by phone number,
answers from the worker's own price list and policies, gives quotes, books jobs on the worker's calendar
and passes anything unusual to the worker.

## How one message flows

```
WhatsApp (Twilio) -> FastAPI webhook -> Context assembler -> Gemini agent -> tools -> reply
                                          |-- customer memory (keyed by E.164 phone)
                                          |-- knowledge store (services, prices, policies, FAQ)
                                          |-- recent conversation turns
```

## Project layout

| Path | What it does |
| --- | --- |
| `app/phone.py` | Normalises phone numbers to E.164 (`+919876543210`) |
| `app/memory.py` | Customer memory: profile, jobs, notes, preferences, open tickets, recent turns (MongoDB or local JSON) |
| `app/knowledge.py` | Knowledge store: searches `data/knowledge/*.md` |
| `app/context.py` | Context assembler: system rules + memory + retrieved docs + recent turns |
| `app/tools.py` | Agent tools: free slots, booking, quotes, profile updates, escalation to worker |
| `app/calendar_tool.py` | Worker calendar (local JSON now, Google Calendar next) |
| `app/agent.py` | Gemini function-calling loop for one turn |
| `app/main.py` | FastAPI server with the Twilio WhatsApp webhook |
| `chat.py` | Talk to the agent in your terminal |
| `data/worker.json` | The worker's profile, hours and rate card |

## Setup (Windows)

```
cd project\saatchi
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Open `.env` and paste your Gemini API key from https://aistudio.google.com/apikey

## Run

Offline checks (no API key needed):
```
python test_offline.py
```

Chat in the terminal:
```
python chat.py
```

WhatsApp server:
```
uvicorn app.main:app --reload --port 8000
```
Expose it with `ngrok http 8000`, then in the Twilio Console (Messaging > Try it out > WhatsApp sandbox)
set "When a message comes in" to `https://<your-ngrok-url>/webhook/whatsapp` (POST).

## Next steps

- Send escalations and a daily summary to the worker on WhatsApp
- Google Calendar API instead of the local calendar
- Voice notes: speech-to-text for Tamil
- Invoices with UPI payment links, reminders, ratings and the public profile page
- MongoDB Atlas Vector Search for the knowledge store
