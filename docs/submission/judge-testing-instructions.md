# Testing instructions for judges

Paste the text between the lines into the Devpost field. Fill in every `[YOU: ...]` placeholder first. **Do not commit real passwords to this repository.** Keep the filled-in version in Devpost only.

---

**Chikka Reborn** is an independent, Chikka-inspired project. It is not an official relaunch.

**Live demo:** [YOU: https://app.yourdomain.com]
**Source code:** https://github.com/victorbien/chikka-reborn

## Read this first: what is real

- **SMS is simulated.** No text message is sent to any phone and nothing costs money. Every SMS message shows a yellow SIMULATED label. A simulated "Delivered" is not a carrier confirmation.
- **The AI assistant is a demo.** It returns canned example drafts and does not call a live model. It never sends anything. You must press Send.
- **Credits are demo credits.** There is no payment.
- Use only fictional phone numbers. Please do not enter your own number.

## Accounts

| Account | Name shown | Email | Password |
|---|---|---|---|
| User 1 | Judge One | [YOU: value of JUDGE_USER1_EMAIL] | [YOU: value of JUDGE_USER1_PASSWORD] |
| User 2 | Judge Two | [YOU: value of JUDGE_USER2_EMAIL] | [YOU: value of JUDGE_USER2_PASSWORD] |
| Administrator | Judge Admin | [YOU: value of JUDGE_ADMIN_EMAIL] | [YOU: value of JUDGE_ADMIN_PASSWORD] |

The site also holds fictional sample data: other people (who cannot be signed into), older chats, and simulated SMS in every delivery state. Judge One and Judge Two each have two contact requests to accept. The administrator dashboard shows this traffic.

These accounts were created for judging only and already have their email confirmed, so no confirmation email is needed. Judge One and Judge Two are contacts of each other, have a verified simulated mobile number, and share a short fictional conversation. To see live chat, sign in as Judge One in one browser window and as Judge Two in a private (incognito) window. You can also register your own account, but the confirmation email depends on the hosting setup, so use the accounts above if it does not arrive.

## Suggested path (about 5 minutes)

1. **Modes.** Sign in as user 1. Use the mode button in the top bar to switch between Classic Mode (the nostalgic buddy list) and Modern Mode.
2. **Chat.** Open Messages and choose user 2. Send a message from each window. You should see it arrive live, the typing indicator, and the Delivered state.
3. **Send an SMS (simulated).** Open SMS, then New SMS. Use the fictional number `0918 123 4567` with country Philippines, and type a message. Before sending, check that the segment count and demo credit cost are shown. Tick the permission box, press Review and send, then Send SMS. The message moves to Delivered after a few seconds.
4. **See a reply.** Sign in as the administrator in another window. Open Admin, then SMS settings, then "Simulate a reply". Enter `+639181234567` as the sender and send. The reply appears live in user 1's SMS thread, labelled SIMULATED.
5. **See a failure.** Send an SMS to country United States, number `2025550101`. The simulator always fails this number. It shows Failed (never Delivered), a "Send again" button, and your credit balance returns to its earlier value.
6. **AI assistant.** Open a chat, open the AI assistant panel and turn it on. Type a message, choose Translate, pick Filipino and press Ask. A draft appears. Press Use to put it in the composer, where it is marked "AI-assisted". Nothing is sent until you press Send.
7. **Admin.** As the administrator, review the dashboard, SMS monitoring and the Country capabilities table. The Philippines row shows sender registration as `not_registered`, so live sending there is blocked.

## Known limits

- Live SMS (Twilio) and live AI (Amazon Bedrock) are implemented but have not been run against real accounts.
- The WebSocket gateway runs on a single backend instance.
- Only simulated SMS has been exercised end to end.

If anything does not load, try a hard refresh. Contact: [YOU: your email].

---

## Checks before you paste this

- [ ] You ran `python -m app.tools.judge_accounts --yes` against the hosted environment ([deployment guide, section 8](../deployment/deployment-guide.md#8-judge-accounts-for-a-demonstration-environment)), with passwords from a password manager. They must not be `dev-password-only`.
- [ ] You ran `supabase/seed/hosted/judge_demo_data.sql` once in the SQL editor (deployment guide, section 8.1), after the script and never before it. Without it the dashboard and the SMS history are mostly empty.
- [ ] The script finished with "Done", and you signed in once as each of the three accounts by hand. The Supabase admin calls in the script have not been run against a hosted project yet.
- [ ] As Judge Admin, the Admin menu is visible. As Judge One, it is not.
- [ ] Each step above has been run once on the hosted site. They were written from the local test run, not from the hosted site.
- [ ] After judging, delete these accounts in Supabase (Authentication, Users) or rotate their passwords.
