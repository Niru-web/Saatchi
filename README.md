# Saatchi — 24/7 AI Admin Agent for Contract Workers

Saatchi is an end-to-end AI administrator for independent contract workers (electricians, plumbers, painters, technicians) on **Telegram** and **WhatsApp**. Built with **Python, FastAPI, and Google Gemini**, it handles the entire job lifecycle in Tamil, Tanglish, and English without requiring workers to install a separate app.

## Key Features
- **24/7 Multilingual Inquiry & Voice Agent:** Responds within seconds to text and **Tamil/Tanglish voice notes** using Gemini audio transcription.
- **Rate-Card Quoting & Grounded Catalog:** Calculates accurate labour estimates from `data/worker.json` and escalates complex/on-site jobs to the worker.
- **Smart Scheduling & Customer Memory:** Remembers repeat customers (name, address, job history), checks holidays/free slots, books jobs (`JOB-XXXX`), and sends instant worker alerts.
- **Verified Work Record & PDF/UPI Invoicing:** Workers log completion (`/done`), customers verify (`CONFIRM`), and Saatchi generates a **ReportLab PDF invoice** with an embedded **UPI payment QR code**.
- **Ratings & Public Worker QR Profile:** Collects post-payment 1–5 star ratings and displays verified job stats on the worker's page (`/ravi`), with a scannable QR code.

## Architecture Flow
`Telegram / WhatsApp -> Context Assembler (Customer Memory + Rate Card + History) -> Gemini Function-Calling Agent -> Tools (Quotes, Slots, Booking, Alerts) -> Post-Job Pipeline (Work Verification -> PDF + UPI QR -> Ratings -> Public Profile)`

## Quick Start (Windows)
```powershell
git clone https://github.com/Niru-web/Saatchi.git
cd Saatchi
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

## Customer language
`/start` greets the customer in English and Tamil with four buttons: English, தமிழ், Tanglish and हिन्दी. The choice is saved as `language` on the customer's record, and every later message to them uses it (`app/language.py`, `app/language_menu.py`). `/language` shows the buttons again. Without a choice, the bot answers in the language the customer writes in. A worker who joined in English or Hindi gets English messages, the others Tanglish (`workers.say`).

The invoice PDF is always in English, because ReportLab does not draw Tamil and Hindi letters correctly. A name, address or note saved in those letters is replaced with a general word on the PDF; the chat messages around it use the customer's language.

## Booking reminders
The Telegram bot reminds the customer between 6 PM and 10 PM the evening before a job, and again 1 hour before it (`app/reminders.py`). The worker gets one message with all of tomorrow's jobs in the same evening hours, and one for each job 1 hour before it, with the customer, the address and a Google Maps link. Render stops a free service after 15 minutes without visitors, so the app visits its own public URL every 10 minutes. That uses up to 744 of the 750 free instance hours a Render workspace gets each month, so keep only one free service in the workspace.

## One-tap worker approval
Work that needs a site visit, a quote above `auto_approve_limit` in `data/worker.json`, or an emergency goes to the worker's Telegram chat (`WORKER_CHAT_ID`) with **YES** and **NO** buttons. One tap sends the answer to the customer, and the agent remembers it for 14 days (`app/approvals.py`). Complaints and questions are sent without them.

A booking put together on the website for work without a price, or above the limit, waits for the same YES. The customer gives a name and number first, so the worker knows whom to call, and sees the time and address in the request. YES books exactly that and shows the ticket in the chat; when the time is gone by then, the customer is asked for another one. A YES is for one booking. A customer who asks the worker something in the website chat also sees the form for name and number.

## Address of a repeat booking
When a customer who has booked before books again, the bot shows the saved address and asks whether the work is there, with the buttons **Same address** and **Different address** (`app/address_check.py`). Nothing is booked until they answer; typing the answer works too. Every booking keeps its own address, and the newest one is shown the next time.

If a typed address seems to have no door number or no area, the bot asks for it once before booking (`app/address_form.py`). Without an answer to that, the address is used as it is.

## Questions about all bookings
"What are my bookings?" and "Cancel all my bookings" are answered by code from the live calendar, never from the chat history (`app/booking_requests.py`). Clear messages do not use the AI at all; for other wordings the AI calls a tool that does the same. After "cancel all" the customer gets a result for each booking: cancelled, too late and passed to the worker, or failed.

## Checks before a booking
- **Same work again:** if the customer already has an upcoming booking for the same work, the bot shows it and asks whether to add another one or move it (`app/same_service.py`).
- **Price:** a booking needs the quantity, and is made only after the customer has seen the total labour price from the rate card. Both are in the confirmation, which is written by code. Work that is not on the rate card is confirmed without a total.
- **Times** are written as 9:00 AM in every language.

## When the AI cannot answer
If the AI model gives no answer, for example because the Gemini limit is reached, the customer's name and message (or voice note) are sent to the worker. The customer is told that the message was passed on only if that send worked; otherwise they are asked to send it again in a few minutes.

## The worker answers a customer
Every customer message that reaches the worker on Telegram has a **Reply** button (`app/worker_reply.py`). After a tap, the worker's next text or voice note is shown back with the customer's name, contact and message, and goes out only after a tap on **Anuppu** (send). If the worker sends back a copy of the bot's own message, it is refused. A voice note is sent as the text Saatchi understood, which the worker sees first. The answer is saved together with its customer before it is shown, so it cannot go to anybody else. On the website it appears in the chat under the worker's name, and the worker is told that the customer sees it when they open the page. An unused tap ends after 1 hour; commands like `/done` still work meanwhile. On WhatsApp it arrives like any other message, within the 24 hours explained below.

**Translation** (`app/translate.py`): the worker and the customer can write in different languages. A customer's message that is passed on also shows a translation into the language the worker joined with, and the worker's answer is translated into the customer's language, which can be any. The worker sees the translation before sending and can send the answer untranslated. The customer gets the original under it. A translation in which a number differs from the original is not used, and when there is none the original goes out alone. Each one is one Gemini request. Messages over 1000 letters are not translated. Booking alerts and fixed texts are not part of this.

## Worker-only commands
`/done JOB-XXXX 700 notes`, `/notdone JOB-XXXX`, `/reject JOB-XXXX`, `/summary` and `PAID JOB-XXXX` work only from the account in `WORKER_CHAT_ID`, in its private chat with the bot. If `WORKER_CHAT_ID` is not set, they work for nobody. When a customer replies `PAID`, the worker is asked to check the payment; the job is marked paid, and the rating requested, only after the worker sends `PAID JOB-XXXX`.

`/done` works only for a real booking. Until the customer confirms it, sending it again corrects the amount; after that nothing is changed, so a worker cannot invent verified jobs or wipe out a rating. Jobs that the worker booked from their own Telegram account are not counted on the page. A booking from a second account of the worker cannot be recognised.

`/testjob JOB-XXXX` (sample worker only) marks a finished job as a test, and `/testjob JOB-XXXX undo` makes it real again. Nothing is deleted; the worker's page does not count test jobs or their ratings.

## Channels
A customer's ID says where they write from: Telegram, the website or WhatsApp (`app/channels.py`). Reminders, the worker's answers and payment messages go back on that channel. A booking first reserves its time on the day's document in one atomic step, so two servers or two channels cannot book the same time.

## Website chat
`/chat` is for customers without Telegram: prices, free times and booking, in four languages (`app/web.py`, `app/web_chat.py`, page files in `app/pages/`). It uses the same calendar, questions and rules as Telegram.

- **Home page:** `/` (`app/home.py`) is Saatchi's own page. It offers two choices, a worker who wants to join (the form on `/join`) and a customer who needs work done (uses their worker's link or QR), and tells one sample job. Its messages are not written by hand: `python make_story.py` runs the job through the product's code and saves them in `app/pages/story.json`, and a test fails when they differ. The pictures in `app/pages/img/` are screenshots of `/chat` and of the PDF invoice; take new ones when those change.
- **Example page:** `/ravi` (`app/worker_page.py`) is the page of the sample worker with the rate card, rules, areas and verified jobs. `/profile` leads there. `/health` answers with a short status for monitoring.
- **Find a worker:** `/find` (`app/find_page.py`) shows all active workers in sections by trade, with their prices and verified ratings, and a search over area, name and work. Only who confirmed a sign-up that says so is listed; a worker from before that confirms with `/myprofile`. The sample worker is marked.
- **Pages of the other workers:** each approved worker has `/<worker>`, with their own prices, rules, areas and reviews, `/<worker>/chat` and `/<worker>/qr.png`. `/w/<worker>` is the same page, for links and QR codes from before. Names in `RESERVED` (`app/workers.py`) belong to Saatchi: add the first part of every new page there. The bot sends the worker these links and the QR after approval and with `/link`. An unknown, waiting or stopped worker's page answers 404. `RENDER_EXTERNAL_URL` (set by Render) gives the address in these links.
- **Design:** a carbon-copy bill book. Pink is the customer's copy, yellow the worker's, and orange, where the two meet, is Saatchi. Texts in four languages, header and footer are in `app/site.py`, the look in `app/pages/site.css`; `/ravi` has its own look in `worker.css`. The Anek fonts (`app/pages/fonts/`, SIL Open Font License) are cut to the letters the pages need, and a page loads only those of its language.
- **Who is writing:** a long random ID in a secure cookie that page scripts cannot read. The database keeps only its hash. A phone number never opens a chat.
- **Ticket:** a confirmed booking has the buttons **Change time** and **Cancel booking** (`app/ticket.py`). Cancelling asks first. Both use the rules and messages of `app/bookings.py`, so less than 2 hours before the job the worker decides.
- **Address form:** door number, street and area are required; building, landmark and PIN code are optional (`app/address_form.py`). It is saved as one line. A returning customer first sees the saved address with **Same address** and **Different address**.
- **Name and mobile number** go only to the worker: the AI model does not get them, and a website customer's review on `/ravi` is shown without the name.
- **Name and mobile number** are asked before a booking, shown back to confirm, and marked "not verified" in the worker's alert (`app/contact_check.py`). They are not part of the chat history the AI reads.
- **"Price and booking"** on the page works without the AI, so a customer can finish a booking also when the Gemini limit is reached.
- **Limits** (`app/limits.py`, `app/web.py`): the website starts a Gemini request only while Telegram and the website together made fewer than 10 in the last minute, and at most 300 a day. Workers share this fairly: near the limit of a minute, a worker above their share gives way (the message goes to that worker instead), and half of the website's day is kept in equal parts for each worker. One customer can send 10 messages a minute and 100 a day. Above a limit the customer is told so, and the worker gets the message once there is a number to call.
- **After the job:** the customer reads the worker's update, answers CONFIRM, PAID and the rating in the chat, and downloads the invoice from a link that works only in their own browser. Reminders are in the chat when they open it.
- The worker's commands do not exist on the website.

## WhatsApp
Customers can write on WhatsApp too (`app/whatsapp.py`), through Meta's Cloud API. Workers stay on Telegram. Text, voice notes, buttons, booking, CONFIRM with the PDF invoice, PAID and ratings work as on Telegram.

- **Settings:** `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET` and `WHATSAPP_VERIFY_TOKEN`. Without all four it is off. In Meta's app dashboard the callback URL is `https://<app>/webhook/whatsapp`, and the webhook field `messages` must be on. `/health/whatsapp` shows which setting is missing, how many messages arrived since the start, and Meta's last error number.
- **Privacy page:** Meta delivers real messages only to a published app, which needs the address of a privacy page: `/privacy`.
- **One number for all workers:** the link `wa.me/<number>?text=Hi w_<worker>` makes the sender that worker's customer until they open another link. Somebody without a link is asked to open one, or to try the sample worker. `/link` shows workers their WhatsApp link once `WHATSAPP_NUMBER` is set; leave it empty while Meta's test number is used, because that one answers only the phones on its list.
- **Who is writing:** the phone number, or a user ID for people who hide it with a username. The worker sees the number, the AI model does not.
- **24 hours:** Meta allows free texts only within 24 hours of the customer's last message. Later messages (many reminders, the update after `/done`) need an approved template, whose name goes into `WHATSAPP_TEMPLATE`. Create it as a *Utility* template in English with this body: `Hello, this is a message about your booking with {{1}}: {{2}} Reply here if you have a question.` Without it such a message is not sent; for `/done` and for answers to customers the worker is told so.

## Cancel and reschedule
**Phone number** (`app/contact_check.py`): before the first booking a Telegram customer sends a mobile number with a button or types it, so the worker can call. The booking waits for it. The worker sees "not verified" unless Telegram says the number belongs to that account. The AI model does not get the number. Numbers are kept with the country code; one without it is read as a number of the worker's country.

**One customer on every channel** (`app/same_person.py`): with the same number on Telegram and WhatsApp, a customer is the same person for that worker: name, address, notes and bookings are known in both chats. Only a proven number counts: WhatsApp shows it, or Telegram confirms that it belongs to the account. A typed number never leads to anybody's data. For the website the customer sends `/webcode` on Telegram or WhatsApp and types the code in the website chat (`app/web_code.py`: ten minutes, once, one worker, few wrong tries). Every channel keeps its own record, so nothing in the database is moved. Reminders and the invoice go to the chat where the booking was made, and deleting a customer deletes all their chats with that worker. Limit: if a phone company gives an old number to somebody else, that person is taken for the old customer until the old data is deleted.

Customers can cancel or move their own booking in the chat, up to 2 hours before it starts (`app/bookings.py`). The old time becomes free, its reminders stop, and the worker gets a message. Later than that the booking stays, and the worker gets the request with **YES** and **NO** buttons: YES moves or cancels the booking if the new time is still free, and the customer is told the result. The confirmation is written by code after the database has changed, never by the AI model.

`/notdone JOB-XXXX` closes a past job that never happened. The booking is kept, the customer is not messaged, and it does not count as a verified job. It is refused for future jobs.

## The worker cannot come
The alert for a new booking and the worker's reminders have the button **Vara mudiyaadhu**; `/reject` lists all upcoming bookings (`app/worker_jobs.py`). The bot then offers to move the booking to the next free time, which is on the button, or to cancel it, until the job starts. Nothing changes before that second tap. The customer is told in their language. That message is saved in the same step as the change and is tried again until it is delivered; when it cannot arrive, the worker is asked to call.

## Work entry by voice
After a job the worker sends a voice note or a text such as "Meena veetla fan velai mudinjadhu, 700 rupees" (`app/work_entry.py`). The AI model suggests the job, the amount and a note. Code accepts only the worker's own open jobs of the last 14 days, and asks for a missing job or amount. The worker sees the entry and can correct it; it is saved, and the customer asked to confirm, only after a tap on **Sari**. From there it is the same as `/done`. Without an answer from the model, the amount is taken only when the message has exactly one number.

## Morning summary and leave
Every morning at 7 AM the worker gets the day's jobs (`app/worker_day.py`), followed by jobs from earlier days that were never closed with `/done`, customers who wrote in the last 24 hours and have no booking, requests that wait for a YES or NO, and payments that are still open. The worker can send `naalaiku leave` as text or voice to block a day (also `innaiku` and `naalai marunaal`), and `naalaiku leave cancel` to open it again. If jobs are already booked, the bot lists them and changes nothing until the worker taps a button: **Leave podu, jobs-a maathu** blocks the day and moves every job to the next day with room, at the same time when that is free, and tells the customers; **Leave mattum podu** only blocks the day. A job with no free time in the next 14 days stays booked, and the worker is told.

## Several workers
Each worker's customers, bookings, work records, messages and leave days are kept apart (`app/workers.py`, `app/storage.py`). Code reads and writes them only inside `workers.acting_for(worker_id)`; outside of it storage raises an error, so a forgotten worker never shows somebody else's data. Ravi, the sample worker, comes from `data/worker.json`, `WORKER_CHAT_ID` and `UPI_ID`, and his documents are stored as they always were. The documents of other workers carry their ID in `_w`, and their profiles are in the collection `workers`. Reminders, alerts and morning summaries run once for each active worker.

**Length of a job** (`workers.job_hours`): hours for one piece of work times the quantity, rounded up to whole hours and at most one working day. The usual hours are estimates in `workers.USUAL_HOURS`; a worker changes them with `/prices`, e.g. `Room painting - 900 - 6 hours`. Work that takes several days blocks only the first one.

**Joining on the website** (`app/join_page.py`): the form on `/join` asks for name, work (several are possible) and area. Prices, days, hours and UPI ID are optional. Tamil and Hindi letters are fine: `app/letters.py` writes them in English letters by sound, because invoices and links need those, and the worker can correct the spelling in Telegram. Work that is not in the list can be written, and stands under "Other work" on `/find`. The form is kept for one day, and nobody is told about it. Its last step is a link that opens the bot (`/start form_<code>`): that Telegram account sees everything again, and only its tap on "All correct, send" passes the request to the admin. So every worker has a Telegram account for the alerts, and nobody can sign up somebody else's.

**Joining on Telegram** (`app/signup.py`): a tradesperson sends `/join` to the bot and answers by button, text or voice, in English, Tamil, Tanglish or Hindi: country, name, work and area. Days, hours and the usual work of the trade are filled in, without prices, and can be changed in the summary or later with `/prices` and `/myprofile`. For work without a price the page says "Ask for the price", the AI model may not name one, and the worker gets each request with YES, NO and Reply. Code reads the answers; what it cannot read goes to the AI model, whose result passes the same checks. They see a summary, and nothing is saved as a worker before the admin taps **Serthuko**. The admin is the account in `ADMIN_CHAT_ID`, or `WORKER_CHAT_ID` when that is empty, and can stop a worker with `/workers`. Workers have `/link`, `/prices`, `/myprofile` and `/work`.

**Who a message is for** (`app/routing.py`): everybody writes to the same bot. The link `t.me/<bot>?start=w_<worker>` makes the person who opens it that worker's customer until they open another one; without a link they are the sample worker's customer. Buttons carry their worker, and CONFIRM, PAID and a clear rating go to the worker who asked for them. Somebody can be a worker and another worker's customer: a line above the message then says which one it is about.

## Countries
A worker can be in any country (`app/countries.py`, `app/countries.json`). The website form chooses the country from the browser's time zone; on Telegram it is one tap or the name. A country with several clocks also asks for the local time. The worker's document keeps `country`, `timezone`, `lang` and `pay_to`; a worker without them is from India, so older data needs no change.

- Free times, reminders, summaries and invoices use the worker's own clock, and amounts their own currency: "Rs. 700", "£45", "AED 120".
- Outside India there is no UPI QR. The invoice shows what the worker wrote under "How customers pay you".
- Outside India the OK limit is three times the worker's highest price, instead of Rs. 2000.
- The country cannot change while bookings or payments are open.
- Limits: whole amounts only (no pence), names and areas in English letters, fixed texts in English, Tamil, Tanglish and Hindi (the AI model answers in other languages too). The privacy and tax rules of each country are not checked.

## Payment QR
Set `UPI_ID` (e.g. `name@bank`) to show the worker's UPI ID and a payment QR on invoices. If it is missing or mistyped, invoices are sent without them.

Who has confirmed the work but not paid is reminded on the next day and once more on the third, between 10 AM and 7 PM (`app/payments.py`). Nothing goes to somebody who answered PAID, and invoices older than a week are left alone.

## Consent and deleting data
Before the first message of a customer is saved or given to the AI model, they see what is saved and who reads it, with **Yes** and **No** (`app/consent.py`). Each worker's customers are asked once; customers from before are asked with their next message. Until then the message waits in memory. The website shows the same in a dialog, and the server refuses (428) to save anything without it. The notice of the sample worker also says that nobody comes, and so does a booking confirmation from it on Telegram and WhatsApp.

A customer can send `/deletemydata`: the admin gets a message with the command that deletes them. `/customers` lists all customers of all workers for the admin, each with such a command, and `/forget_sample` stands for the whole sample worker (`app/cleanup.py`). Nothing is deleted before a tap on the button, a fresh backup arrives first, and a real worker's customer with an upcoming booking is refused. Of a real worker's finished jobs the amount and the stars stay, without the person.

## Alerts
The admin gets a Telegram message when the bot, the reminders, the database or the AI model stops working, and after a start when nobody had answered for more than 15 minutes (`app/alerts.py`, `app/caretaker.py`). The same problem is told once in 6 hours. A bot that stops with an error starts again after 30 seconds.

A server that is down cannot send messages, so `.github/workflows/watch.yml` asks `/health/bot` every 30 minutes. When it fails, GitHub sends an email to the person whose workflow it is. GitHub may run it late, and switches it off in a public repository after 60 days without a commit (Actions tab, **Enable workflow**).

## Backup
Every evening at 9 the whole database goes as one file to the admin's private Telegram chat (`app/backup.py`), and at once with `/backup`. The file holds customers' names, numbers and addresses: do not forward it, and never commit it. To put back what is missing, on a computer with `MONGODB_URI` in `.env`:

```
python restore_backup.py saatchi-backup-2027-01-01-2100.json.gz
python restore_backup.py saatchi-backup-2027-01-01-2100.json.gz --write
```

The first only shows what is missing. The second adds it, and never changes or deletes what is there. It also brings back customers who were deleted after that backup.

## Data storage
Customers, bookings, work records and the worker inbox are kept in MongoDB when `MONGODB_URI` is set, otherwise in JSON files in `data/`. On Render the local files are reset on every redeploy, so set `MONGODB_URI` there. The first connection copies the existing JSON files into MongoDB once. Open `/health/db` to see which storage is in use and whether it is connected.
