# DidYou

A personal accountability tool that calls you repeatedly until you confirm you've completed your task. Built for my family to help us actually get things done instead of endlessly snoozing reminders.

## Why?

Regular reminders are easy to ignore. A notification pops up, you swipe it away, and forget about it. But a phone call? That's harder to ignore. And if you don't pick up or say you haven't done it yet, it calls back. And keeps calling. With expanding intervals. Until you do the thing.

## Features

- **Persistent phone calls** — Calls you repeatedly with expanding intervals (1min → 5min → 15min → 30min → 1hr → 2hr → 4hr)
- **Keypad confirmation** — Press 1 to mark complete, 2 to be reminded later; no input never completes a task
- **WhatsApp task creation** — Text your tasks in natural language
- **Recurring tasks** — Daily, weekdays, weekly, monthly with streak tracking
- **All-day tasks** — No specific time? Get SMS at 8am, WhatsApp at noon, calls at 6pm
- **Quiet hours** — No calls between 10pm-8am (configurable per user)
- **Daily call cap** — Max 5 calls per day per task (configurable)
- **IST timezone** — All times in Indian Standard Time

## Google Calendar

Add **(DY)** to the end of any Google Calendar event title (e.g. `Gym (DY)`) and DidYou reminds you when the event starts. All-day events are reminded once at 9 AM, with no escalation.

To link a calendar, send the bot `calendar <link>` (or `/calendar <link>` on Telegram). The link is the calendar's **Secret address in iCal format**, found in Google Calendar under Settings > your calendar > Integrate calendar. Send `calendar off` to unlink.

The bot checks linked calendars every 5 minutes (`CALENDAR_POLL_MINUTES`) and creates tasks for events starting in the next 36 hours. If an event is moved, deleted or loses its (DY) tag before it starts, its reminder is updated or removed.

## Setup

### Requirements

- Python 3.9+
- Twilio account with a phone number (for voice calls and SMS)
- GREEN-API account (free tier, for WhatsApp messaging)
- Public URL for Twilio webhooks (ngrok, EC2 with Elastic IP, etc.)

### Installation

```bash
git clone <repo>
cd DidYou
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your credentials
```

### Environment Variables

```bash
# Twilio — voice calls and SMS
TWILIO_SID=ACxxxxx              # Account SID (starts with AC)
TWILIO_AUTH_TOKEN=xxxxx         # 32-char auth token
TWILIO_PHONE=+15551234567       # Your Twilio number (E.164)

# GREEN-API — WhatsApp messaging (free for up to 3 contacts)
GREEN_API_ID=1101000001         # Instance ID from console.green-api.com
GREEN_API_TOKEN=d75b3a66...     # API token from console.green-api.com

# Server
BASE_URL=http://your-domain:5000  # Public URL for Twilio webhooks
```

### Twilio Webhook Configuration

Set this webhook in your Twilio console (for voice calls only):

| Channel | Webhook URL |
|---------|-------------|
| Voice | `http://your-domain:5000/voice` |

WhatsApp is handled by GREEN-API polling — no webhook needed.

### GREEN-API Setup

1. Sign up at [console.green-api.com](https://console.green-api.com)
2. Create an instance (choose the free Developer plan)
3. Open WhatsApp on your phone → Linked Devices → Link a Device
4. Scan the QR code shown in the GREEN-API console
5. Copy the `idInstance` and `apiTokenInstance` into your `.env` file

**Free tier limits:** 3 contacts, unlimited messages. Perfect for family use.

### Run (Development)

```bash
source venv/bin/activate
python main.py
```

This starts the Flask server (port 5000), the APScheduler, and the GREEN-API WhatsApp poller.

### Run (Production with systemd)

Create a systemd service for auto-start on boot:

```bash
sudo nano /etc/systemd/system/didyou.service
```

Paste this (adjust paths if needed):

```ini
[Unit]
Description=DidYou Reminder Service
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/DidYou
ExecStart=/home/ubuntu/DidYou/venv/bin/python main.py
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
```

Enable and start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable didyou    # Auto-start on boot
sudo systemctl start didyou
```

**Useful commands:**
```bash
sudo systemctl status didyou      # Check status
sudo systemctl restart didyou     # Restart after code changes
sudo journalctl -u didyou -f      # View logs (live)
sudo journalctl -u didyou -n 50   # Last 50 log lines
```

## Usage

### CLI — Add Tasks

```bash
# One-time task
python add_tasks.py task "Drink water" +919876543210 "2026-05-03T17:00:00"

# Recurring tasks
python add_tasks.py daily "Exercise" +919876543210 "07:00"
python add_tasks.py weekdays "Standup" +919876543210 "10:00"
python add_tasks.py weekly "Weekly review" +919876543210 "18:00"
python add_tasks.py monthly "Pay rent" +919876543210 "10:00"
python add_tasks.py monthly "Pay rent" +919876543210 "10:00" 1  # 1st of month

# All-day task (escalates through SMS -> WhatsApp -> Call)
python add_tasks.py allday "Submit report" +919876543210

# Manage allowed numbers (for WhatsApp)
python add_tasks.py allow +919876543210 "Mom"

# View tasks
python add_tasks.py list
python add_tasks.py allowed
```

### WhatsApp — Natural Language

Send messages to your linked WhatsApp number:

```
remind me to drink water at 3pm
call mom tomorrow at 9am
pay rent on May 15th at 10am
exercise daily at 7am
standup weekdays at 10am
pay rent monthly on 1st at 10am
submit report                  # all-day (no time = escalation)
pay rent on May 15th           # all-day on specific date
pay rent monthly on 1st        # recurring all-day
```

**Commands:**
- `help` — Show usage examples
- `list` — Show your pending tasks with IDs
- `clear 123` — Clear a specific task by ID
- `clear all` — Clear all your pending tasks
- `DONE` — Mark task complete (in response to reminder)

### Query Parsing Rules

**Recurring tasks** — keyword order is flexible:
```
exercise daily at 7am       ✓
daily exercise at 7am       ✓
remind me daily at 7am to exercise  ✓
```
Keywords: `daily`, `every day`, `weekdays`, `weekly`, `every week`, `monthly`, `every month`

**Recurring all-day tasks** — frequency keyword without time:
```
pay rent monthly on 1st        ✓ (escalates on the 1st each month)
exercise daily                 ✓ (escalates every day)
clean weekly                   ✓ (escalates every week)
```

**One-time tasks on specific dates:**
```
pay rent on May 15th at 10am   ✓
doctor on the 25th at 2pm      ✓
pay rent on June 10th          ✓ (all-day on that date)
```

**One-time tasks** — task must come before time:
```
call mom at 3pm             ✓
call mom tomorrow           ✓
at 3pm call mom             ✗ (won't parse)
```

**All-day tasks** — avoid time words:
```
submit report               ✓ (all-day)
submit report tomorrow      ✗ (parsed as timed task)
```

## How It Works

### Call Flow

1. Scheduler checks tasks every 30 seconds
2. If task is due → make call with TwiML voice prompt
3. User presses 1 → task marked complete
4. User presses 2, or nothing → call again with expanding interval
5. No answer → task stays in `/list` (called again only if `REPEAT_REMINDERS=true`)
6. Repeat until done or max attempts (20)

### All-Day Escalation

For tasks with no specific time:

| Time | Channel |
|------|---------|
| 8 AM | SMS |
| 12 PM | WhatsApp |
| 6 PM | Phone calls (with expanding intervals) |

### Recurring Tasks

When you complete a recurring task:
1. Streak counter increments
2. Task reschedules to next occurrence
3. Voice prompt tells you your current streak

## Configuration

Per-user settings in `allowed_numbers` table:
- `quiet_start` / `quiet_end` — No calls during these hours (default: 22:00-08:00)
- `max_daily_calls` — Cap per task per day (default: 5)
- `timezone` — User's timezone (default: Asia/Kolkata)

## Files

```
main.py               # Entry point — starts Flask, scheduler, and WhatsApp poller
server.py             # Flask app with Twilio voice/SMS webhooks + parse_reminder()
scheduler.py          # APScheduler — checks tasks, handles escalation
caller.py             # Twilio (voice/SMS) + GREEN-API (WhatsApp) sending
whatsapp_receiver.py  # GREEN-API polling loop for incoming WhatsApp messages
db.py                 # SQLite schema and queries
add_tasks.py          # CLI for task management
tasks.db              # SQLite database (created on first run)
```

## License

MIT
