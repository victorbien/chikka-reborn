# About the project

## Inspiration

In the early 2000s, Chikka let a person at a computer chat with a friend who only had an ordinary mobile phone. For many Filipino families, including those with relatives working abroad, that was the cheapest way to stay in touch. The service shut down in 2018.

I wanted to see whether that idea still makes sense. Not everyone has a smartphone or a data plan, and a basic phone can still receive a text. This led to the project's guiding sentence:

> Everyone should be able to communicate, whether they have a smartphone, an internet connection, or just a basic mobile phone.

Chikka Reborn is an independent, Chikka-inspired project for Kiroween 2026 (Resurrection category). It is not an official relaunch and is not affiliated with the original owners or carriers. It uses original branding.

## What it does

- Real-time chat between registered users, with a buddy list, presence, typing indicators, attachments and read state.
- Web-to-SMS and SMS-to-web messages in the same conversation thread.
- An AI writing assistant: smart replies, translation, rewriting, tone, summaries, SMS length optimisation and drafting. Output is always a suggestion, never sent automatically.
- Credits with a ledger, an admin dashboard, and Classic and Modern display modes.

## How I built it

The system is a modular monolith. A React, TypeScript and Vite single-page app talks to a FastAPI backend over REST and WebSockets. Data lives in Supabase PostgreSQL with Row Level Security. The backend follows a strict direction: router, then service, then repository. Vendor code lives only behind interfaces in `backend/app/integrations/`.

Two interfaces carry most of the design:

- `SmsProvider` has a `MockSmsProvider` for simulation and a `TwilioSmsProvider` for live use.
- `AiProvider` has a mock provider and an Amazon Bedrock adapter.

Because the services depend only on these interfaces, the whole product can be tested with no external calls.

I used Kiro's steering files to hold the non-negotiable rules (delivery honesty, no auto-send, webhook verification, phone number masking, RLS on every table), and Kiro hooks for automated checks. I worked through the phases in order: documentation, then auth and chat, then SMS in simulation, then AI, credits and admin, then Classic Mode. The database is built from 22 timestamped Supabase migrations, each with its RLS policies.

### A little maths

Cost is shown before sending, so segmentation has to be exact. A message of $n$ GSM-7 characters is one segment if $n \le 160$. Otherwise each segment carries a 6-byte concatenation header, so

$$
\text{segments}(n) = \begin{cases} 1 & n \le 160 \\ \left\lceil \dfrac{n}{153} \right\rceil & n > 160 \end{cases}
$$

For Unicode (UCS-2) the limits are $70$ and $67$ in place of $160$ and $153$. A single emoji therefore moves a message from the 160 limit to the 70 limit.

Retries use exponential backoff with jitter. For attempt $k$, base delay $b$, cap $c$ and a random jitter $J_k \in [0, b)$,

$$
d_k = \min\!\left(c,\; b \cdot 2^{k}\right) + J_k
$$

Jitter is seeded in tests so the suite stays deterministic. A retry reuses its idempotency key, so a message is never charged twice.

## What I learned

- **Honest status is a design problem.** A provider saying "accepted" is not a handset saying "delivered". The status model is `queued`, `retrying`, `accepted`, `sent`, `delivered`, `undelivered` and `failed`. Statuses only move forward, and only a provider delivery confirmation sets `delivered`.
- **Interfaces make the work testable.** Mocking at the provider boundary, not inside business logic, let me test credit deduction, refunds and retries without a real SMS account.
- **Row Level Security is a second line of defence.** The backend checks ownership, and RLS catches mistakes. Every table has tests that prove cross-user access is denied.
- **Idempotency belongs in the database.** Unique constraints handle duplicate sends and duplicate webhook events better than check-then-insert code.
- **Rules written down early save time.** Putting the safety rules into steering files meant each session started from the same constraints.

## Challenges

- **Simulation versus reality.** It is easy to make a demo look finished. I labelled every simulated message "SIMULATED" and listed in the README what has and has not run. Live Twilio and the Bedrock adapter are implemented and tested against stubs, but I have not run them against real accounts. Authentication is tested against a fake Supabase Auth and has not run on a hosted project.
- **Philippine SMS rules.** Sender ID registration is required for A2P messaging, two-way support depends on the carrier and route, and promotional content is restricted. I could not verify these against a live route, so country capabilities are configuration and the UI never claims universal two-way SMS.
- **Webhook security.** Signatures are verified on the raw bytes before parsing, with no development bypass. Simulation mode uses a mock signer instead.
- **Atomic credits.** Reserve, deduct on acceptance, and refund on permanent failure must commit together with the append-only ledger entry. Getting that right under retries took the most care.
- **Real-time on one instance.** The WebSocket gateway works on a single backend instance. Scaling it out is future work.
- **Privacy in logs and AI calls.** Phone numbers are masked (`+63****1234`), and message bodies and AI content never reach the logs. AI requests send only the context a feature needs.

## What's next

Run live SMS against a real Philippine route after sender registration, call Bedrock for real, deploy on a hosted Supabase project, add payments for credits, and add Web Push and multi-instance real-time.
