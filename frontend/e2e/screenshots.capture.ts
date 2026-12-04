import fs from "node:fs";
import path from "node:path";
import type { APIRequestContext, Locator, Page } from "@playwright/test";
import { API, PASSWORD } from "./support/stack";
import {
  apiPost,
  befriend,
  bearer,
  emailToken,
  promoteToAdmin,
  signInBrowser,
  uniqueName,
  verifyPhone,
  type TestUser,
} from "./support/api";
import { expect, test } from "./support/fixtures";

/**
 * Captures the submission screenshots from the local simulation stack.
 * Run with `npm run screenshots` (see playwright.screenshots.config.ts). It is not part of the
 * normal suite. Every person, number and message below is fictional. SMS runs in simulation mode,
 * so every SMS screenshot carries the SIMULATED label.
 */
const OUTPUT = path.resolve(import.meta.dirname, "../../docs/submission/screenshots");
const WEB = "http://localhost:5173";
const VIEWPORT = { width: 1440, height: 900 };

test.use({ viewport: VIEWPORT });

async function createNamed(
  request: APIRequestContext,
  handle: string,
  displayName: string,
  uiMode: "modern" | "classic",
): Promise<TestUser> {
  const username = uniqueName(handle);
  const email = `${username}@example.com`;
  const registered = await request.post(`${API}/api/v1/auth/register`, {
    data: { email, display_name: displayName, password: PASSWORD, accept_terms: true },
  });
  expect(registered.status(), await registered.text()).toBe(202);
  const verified = await request.post(`${API}/api/v1/auth/verify-email`, {
    data: { token_hash: await emailToken(request, email) },
  });
  expect(verified.status(), await verified.text()).toBe(200);
  const accessToken = ((await verified.json()) as { data: { access_token: string } }).data
    .access_token;
  const user: TestUser = { email, username, displayName, userId: "", accessToken };
  const onboarded = await request.post(`${API}/api/v1/users/me/onboarding`, {
    headers: bearer(user),
    data: {
      username,
      display_name: displayName,
      country_code: "PH",
      language: "en",
      time_zone: "Asia/Manila",
      ui_mode: uiMode,
    },
  });
  expect(onboarded.status(), await onboarded.text()).toBe(200);
  const me = await request.get(`${API}/api/v1/users/me`, { headers: bearer(user) });
  user.userId = ((await me.json()) as { data: { id: string } }).data.id;
  return user;
}

async function shot(page: Page, name: string): Promise<void> {
  fs.mkdirSync(OUTPUT, { recursive: true });
  // Let live updates and animations settle so the image is stable.
  await page.waitForTimeout(600);
  await page.screenshot({ path: path.join(OUTPUT, `${name}.png`) });
}

async function say(
  request: APIRequestContext,
  user: TestUser,
  conversationId: string,
  body: string,
): Promise<void> {
  const response = await apiPost(request, user, `/api/v1/conversations/${conversationId}/messages`, {
    client_message_id: crypto.randomUUID(),
    body,
  });
  expect(response.status(), await response.text()).toBeLessThan(300);
}

const CONSENT = /I have this person's permission to text them/;

async function fillSms(
  page: Page,
  options: { countryCode?: string; number: string; body: string },
): Promise<void> {
  await page.goto("/sms/new");
  await expect(page.getByText("SIMULATED").first()).toBeVisible();
  if (options.countryCode) await page.getByLabel("Country").selectOption(options.countryCode);
  await page.getByLabel("Mobile number").fill(options.number);
  await page.getByLabel("Message").fill(options.body);
  await page.getByLabel(CONSENT).click();
  await expect(page.getByLabel(CONSENT)).toBeChecked();
  await expect(page.getByText(/1 segment/)).toBeVisible();
}

async function confirmSend(page: Page): Promise<void> {
  const review = page.getByRole("button", { name: "Review and send" });
  await expect(review).toBeEnabled();
  await review.click();
  await page.getByRole("dialog").getByRole("button", { name: "Send SMS" }).click();
  await expect(page).toHaveURL(/\/sms\/[0-9a-f-]{36}/);
}

async function adminToken(request: APIRequestContext, admin: TestUser): Promise<string> {
  const login = await request.post(`${API}/api/v1/auth/login`, {
    data: { email: admin.email, password: PASSWORD },
  });
  return ((await login.json()) as { data: { access_token: string } }).data.access_token;
}

async function scrolledTo(locator: Locator): Promise<void> {
  await locator.scrollIntoViewIfNeeded();
}

test("captures the submission screenshots", async ({ browser, page, request }) => {
  test.setTimeout(300_000);

  // 01. Sign-in page, before anyone is signed in.
  await page.goto("/auth/sign-in");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await shot(page, "01-sign-in");

  // People. Ana is the viewer and starts in Classic Mode. Ben stays online in his own browser.
  const ana = await createNamed(page.request, "ana", "Ana Reyes", "classic");
  const benContext = await browser.newContext({ baseURL: WEB, viewport: VIEWPORT });
  const benPage = await benContext.newPage();
  const ben = await createNamed(benPage.request, "ben", "Ben Santos", "modern");
  const cat = await createNamed(request, "cat", "Cathy Lim", "modern");
  const admin = await createNamed(request, "root", "Site Admin", "modern");
  await promoteToAdmin(request, admin);

  await befriend(request, ana, ben);
  const requested = await apiPost(request, cat, "/api/v1/contacts/requests", {
    user_id: ana.userId,
    note: null,
  });
  expect(requested.status(), await requested.text()).toBeLessThan(300);

  // 02 and 03. The same conversation in Classic and then Modern Mode.
  await page.goto(`/messages/new?user=${ben.userId}`);
  await expect(page).toHaveURL(/\/messages\/[0-9a-f-]{36}/);
  const conversationId = /\/messages\/([0-9a-f-]{36})/.exec(page.url())?.[1] ?? "";
  await benPage.goto(`/messages/${conversationId}`);
  await say(request, ben, conversationId, "Kumusta, Ana! Nakauwi ka na ba?");
  await say(request, ana, conversationId, "Oo, kararating ko lang. Kumain ka na ba?");
  await say(request, ben, conversationId, "Hindi pa. Tara, kain tayo mamaya! 😊");
  const lastBubble = page.getByRole("article").getByText("Hindi pa. Tara, kain tayo mamaya! 😊");
  await expect(lastBubble).toBeVisible();
  // The Classic buddy list loads presence once, so reload it now that Ben is online.
  await page.reload();
  await expect(lastBubble).toBeVisible();
  await expect(page.getByText(/^Online \(1\)/)).toBeVisible({ timeout: 20_000 });
  await shot(page, "02-classic-mode");

  await page.getByRole("button", { name: "Switch to Modern mode" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-mode", "modern");
  await expect(lastBubble).toBeVisible();
  await shot(page, "03-modern-mode");

  // 04. Contacts, with Cathy's request waiting.
  await page.goto("/contacts");
  await expect(page.getByRole("heading", { name: "Contacts" })).toBeVisible();
  await expect(page.getByRole("list", { name: "Contacts" }).getByText(ben.displayName)).toBeVisible();
  await shot(page, "04-buddy-list");

  // 05. Chikka-to-Chikka chat. Ben is typing in his own browser.
  await page.goto(`/messages/${conversationId}`);
  await expect(lastBubble).toBeVisible();
  await benPage.getByPlaceholder("Write a message").pressSequentially("Sandali lang, ", { delay: 40 });
  await page.waitForTimeout(500);
  await shot(page, "05-chikka-chat");
  await benPage.getByPlaceholder("Write a message").fill("");

  // 06. SMS quote: segments, cost, consent and the SIMULATED label, before anything is sent.
  await verifyPhone(page.request, ana);
  await fillSms(page, { number: "0918 123 4567", body: "Kumusta ka, Nanay? Ingat ka palagi." });
  await expect(page.getByText(/Estimated .* demo credits/)).toBeVisible();
  await shot(page, "06-sms-quote");

  // 09. After sending, the thread shows the status moving to Delivered. This is a simulated
  // delivery callback, not a carrier confirmation, and the page says so.
  await confirmSend(page);
  const thread = page.getByRole("log", { name: "SMS messages" });
  await expect(thread.getByText("Delivered", { exact: false }).first()).toBeVisible({
    timeout: 45_000,
  });
  await shot(page, "09-delivery-tracking");

  // 07. The recipient's reply arrives in the same thread.
  const reply = await request.post(`${API}/api/v1/admin/sms/simulate/inbound`, {
    headers: { Authorization: `Bearer ${await adminToken(request, admin)}` },
    data: { from_phone: "+639181234567", body: "Okay anak, ingat ka rin.", to_number: null, replay_id: null },
  });
  expect(reply.status(), await reply.text()).toBe(200);
  await expect(thread.getByText("Okay anak, ingat ka rin.")).toBeVisible({ timeout: 20_000 });
  await shot(page, "07-sms-thread");

  // 10. A message the simulator fails on is shown as failed, never delivered.
  await fillSms(page, { countryCode: "US", number: "2025550101", body: "This message will fail." });
  await confirmSend(page);
  await expect(page.getByRole("group", { name: "Failure details" })).toBeVisible({
    timeout: 45_000,
  });
  // The refund is applied after the failure callback. Reload so every balance on the page agrees.
  await page.waitForTimeout(3_000);
  await page.reload();
  await expect(page.getByRole("group", { name: "Failure details" })).toBeVisible();
  await shot(page, "10-delivery-failed");

  // 08 and 13. The AI assistant. It is off until turned on, and suggestions are drafts only.
  await page.goto(`/messages/${conversationId}`);
  const panel = page.getByRole("region", { name: "AI assistant" });
  const openByDefault = await expect(panel)
    .toBeVisible({ timeout: 5_000 })
    .then(() => true)
    .catch(() => false);
  if (!openByDefault) {
    await page.getByRole("button", { name: "AI assistant", exact: true }).click();
  }
  await panel.getByRole("button", { name: "Turn on the AI assistant" }).click();
  await expect(panel.getByText(/Demo assistant: answers are canned examples/)).toBeVisible();
  await page.getByPlaceholder("Write a message").fill("Good evening, see you tomorrow.");
  await panel.getByRole("button", { name: "Translate" }).click();
  await panel.getByLabel("To").selectOption("fil");
  await panel.getByRole("button", { name: "Ask the assistant" }).click();
  const drafts = panel.getByRole("list", { name: "AI drafts" });
  await expect(drafts.getByText(/\[Filipino \(Tagalog\)\]/)).toBeVisible();
  // Show the whole draft with its Use, Reject and Edit controls, not just its first line.
  await scrolledTo(drafts.getByRole("button", { name: "Use", exact: true }));
  await shot(page, "08-ai-assistant");
  await drafts.getByRole("button", { name: "Use", exact: true }).click();
  await expect(page.getByText("AI-assisted").first()).toBeVisible();
  await shot(page, "13-ai-assisted-composer");

  // 11 and 12. Administration, in a separate signed-in browser context.
  const adminContext = await browser.newContext({ baseURL: WEB, viewport: VIEWPORT });
  const adminPage = await adminContext.newPage();
  await signInBrowser(adminPage, admin, "/admin");
  await expect(adminPage.getByRole("heading", { name: "Administration" })).toBeVisible();
  await expect(adminPage.getByText("SIMULATED").first()).toBeVisible();
  await shot(adminPage, "11-admin-dashboard");

  await adminPage
    .getByRole("navigation", { name: "Administration" })
    .getByRole("link", { name: "SMS settings" })
    .click();
  await expect(adminPage.getByRole("heading", { name: "SMS administration" })).toBeVisible();
  const capabilities = adminPage.getByRole("region", { name: "Country capabilities" });
  await expect(capabilities.getByText("Philippines")).toBeVisible();
  await scrolledTo(capabilities);
  await shot(adminPage, "12-country-capabilities");

  await benContext.close();
  await adminContext.close();
});
