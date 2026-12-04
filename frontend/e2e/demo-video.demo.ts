import fs from "node:fs";
import path from "node:path";
import type { APIRequestContext, BrowserContext, Locator, Page } from "@playwright/test";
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
 * Records the demo video from the local simulation stack: `npm run demo:video`.
 * Output: docs/submission/video/chikka-reborn-demo.webm (1440x900).
 *
 * Everything shown is fictional and simulated. Captions are drawn by an overlay script that is
 * injected into the browser for the recording. It is not part of the application.
 */
const OUTPUT_DIR = path.resolve(import.meta.dirname, "../../docs/submission/video");
const OUTPUT_FILE = path.join(OUTPUT_DIR, "chikka-reborn-demo.webm");
const WEB = "http://localhost:5173";
const VIEWPORT = { width: 1440, height: 900 };
const CAPTION_KEY = "__demo_caption";

test.use({ video: "off", trace: "off", screenshot: "off" });

// -- helpers -----------------------------------------------------------------------------------

async function installOverlay(context: BrowserContext): Promise<void> {
  await context.addInitScript((key: string) => {
    const build = () => {
      if (document.getElementById("__demo_caption")) return;
      const bar = document.createElement("div");
      bar.id = "__demo_caption";
      bar.setAttribute("aria-hidden", "true");
      bar.style.cssText =
        "position:fixed;left:0;right:0;bottom:0;padding:12px 40px;background:rgba(6,10,22,.94);" +
        "color:#fff;font:600 22px/1.3 system-ui,Segoe UI,sans-serif;text-align:center;" +
        "z-index:2147483647;pointer-events:none;display:none;border-top:2px solid #22d3ee";
      const dot = document.createElement("div");
      dot.setAttribute("aria-hidden", "true");
      dot.style.cssText =
        "position:fixed;left:0;top:0;width:22px;height:22px;border-radius:50%;" +
        "background:rgba(250,204,21,.85);border:2px solid #fff;z-index:2147483646;" +
        "pointer-events:none;display:none;box-shadow:0 0 0 3px rgba(0,0,0,.35)";
      document.documentElement.append(bar, dot);
      const sync = () => {
        let text: string;
        try {
          text = localStorage.getItem(key) ?? "";
        } catch {
          text = "";
        }
        bar.textContent = text;
        bar.style.display = text ? "block" : "none";
      };
      setInterval(sync, 150);
      sync();
      window.addEventListener(
        "mousemove",
        (event) => {
          dot.style.transform = `translate(${event.clientX - 11}px, ${event.clientY - 11}px)`;
          dot.style.display = "block";
        },
        true,
      );
    };
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build);
    else build();
  }, CAPTION_KEY);
}

async function caption(page: Page, text: string): Promise<void> {
  await page.evaluate(
    ([key, value]) => {
      try {
        localStorage.setItem(key as string, value as string);
      } catch {
        // pages without storage (the title cards) carry their own text
      }
    },
    [CAPTION_KEY, text],
  );
}

async function beat(page: Page, ms: number): Promise<void> {
  await page.waitForTimeout(ms);
}

async function glide(page: Page, target: Locator): Promise<void> {
  await target.scrollIntoViewIfNeeded();
  const box = await target.boundingBox();
  if (box) {
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 24 });
    await page.waitForTimeout(250);
  }
}

async function press(page: Page, target: Locator): Promise<void> {
  await glide(page, target);
  await target.click();
}

async function typeInto(page: Page, target: Locator, text: string, delay = 45): Promise<void> {
  await press(page, target);
  await target.pressSequentially(text, { delay });
}

function card(title: string, lines: string[]): string {
  const body = lines.map((line) => `<p>${line}</p>`).join("");
  return `<!doctype html><html><body style="margin:0;height:100vh;display:flex;flex-direction:column;
    align-items:center;justify-content:center;background:linear-gradient(135deg,#0b1020,#14304a);
    color:#fff;font-family:system-ui,Segoe UI,sans-serif;text-align:center;padding:0 120px">
    <h1 style="font-size:64px;margin:0 0 24px">${title}</h1>
    <div style="font-size:28px;line-height:1.5;color:#cbd5e1;max-width:1100px">${body}</div></body></html>`;
}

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

async function say(
  request: APIRequestContext,
  user: TestUser,
  conversationId: string,
  body: string,
): Promise<void> {
  const response = await apiPost(
    request,
    user,
    `/api/v1/conversations/${conversationId}/messages`,
    {
      client_message_id: crypto.randomUUID(),
      body,
    },
  );
  expect(response.status(), await response.text()).toBeLessThan(300);
}

async function freshToken(request: APIRequestContext, user: TestUser): Promise<string> {
  const login = await request.post(`${API}/api/v1/auth/login`, {
    data: { email: user.email, password: PASSWORD },
  });
  return ((await login.json()) as { data: { access_token: string } }).data.access_token;
}

// -- the recording -----------------------------------------------------------------------------

test("records the demo video", async ({ browser, request }) => {
  test.setTimeout(420_000);
  fs.mkdirSync(OUTPUT_DIR, { recursive: true });

  // Setup, not recorded: fictional people, a friendship, a short history, a verified simulated number.
  const ana = await createNamed(request, "ana", "Ana Reyes", "classic");
  const benContext = await browser.newContext({ baseURL: WEB, viewport: VIEWPORT });
  const benPage = await benContext.newPage();
  const ben = await createNamed(benPage.request, "ben", "Ben Santos", "modern");
  const admin = await createNamed(request, "root", "Site Admin", "modern");
  await promoteToAdmin(request, admin);
  await befriend(request, ana, ben);
  await verifyPhone(request, ana);
  const opened = await apiPost(request, ana, "/api/v1/conversations", { user_id: ben.userId });
  expect(opened.status(), await opened.text()).toBeLessThan(300);
  const conversationId = ((await opened.json()) as { data: { id: string } }).data.id;
  await say(request, ben, conversationId, "Kumusta, Ana! Nakauwi ka na ba?");
  await say(request, ana, conversationId, "Oo, kararating ko lang.");
  await benPage.goto(`/messages/${conversationId}`);

  // The recorded browser. The video starts when this page opens and ends when its context closes.
  const context = await browser.newContext({
    baseURL: WEB,
    viewport: VIEWPORT,
    recordVideo: { dir: OUTPUT_DIR, size: VIEWPORT },
  });
  await installOverlay(context);
  const page = await context.newPage();
  const started = Date.now();
  const mark = (label: string) =>
    console.log(`[demo] ${((Date.now() - started) / 1000).toFixed(0).padStart(3)}s  ${label}`);

  // 0:00 Title card.
  await page.setContent(
    card("Chikka Reborn", [
      "The messenger that refused to die.",
      "An independent, Chikka-inspired project. Not an official relaunch.",
    ]),
  );
  await beat(page, 6_000);
  mark("title");

  // Sign in.
  await page.goto("/auth/sign-in");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await caption(page, "Chat from the web with friends on web or on a basic phone.");
  await beat(page, 3_000);
  await typeInto(page, page.getByLabel("Email"), ana.email, 30);
  await typeInto(page, page.getByLabel("Password"), PASSWORD, 30);
  await press(page, page.getByRole("button", { name: "Sign in" }));
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
  mark("signed in");

  // Classic Mode, then Modern Mode.
  await page.goto(`/messages/${conversationId}`);
  await expect(
    page.getByRole("article").getByText("Kumusta, Ana! Nakauwi ka na ba?"),
  ).toBeVisible();
  await caption(page, "Classic Mode: the buddy list of the original era.");
  await beat(page, 5_000);
  await press(page, page.getByRole("button", { name: "Switch to Modern mode" }));
  await expect(page.locator("html")).toHaveAttribute("data-mode", "modern");
  await caption(page, "Modern Mode: the same conversation and the same data.");
  await beat(page, 4_000);
  mark("modes");

  // Real-time chat: Ben types, then replies. Ana answers.
  await caption(
    page,
    "Real-time chat between registered users: presence, typing and delivery state.",
  );
  await benPage
    .getByPlaceholder("Write a message")
    .pressSequentially("Kain tayo mamaya, ", { delay: 90 });
  await beat(page, 3_000);
  await benPage.getByPlaceholder("Write a message").fill("");
  await say(request, ben, conversationId, "Kain tayo mamaya? 😊");
  await expect(page.getByRole("article").getByText("Kain tayo mamaya? 😊")).toBeVisible();
  await beat(page, 2_000);
  await typeInto(
    page,
    page.getByPlaceholder("Write a message"),
    "Sige! Mag-text na rin ako kay Nanay.",
    50,
  );
  await press(page, page.getByRole("button", { name: "Send message" }));
  await beat(page, 3_000);
  mark("chat");

  // Internet-to-SMS in simulation mode.
  await press(
    page,
    page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "SMS" }),
  );
  await expect(page).toHaveURL(/\/sms/);
  await page.goto("/sms/new");
  await expect(page.getByText("SIMULATED").first()).toBeVisible();
  await caption(
    page,
    "Internet to SMS, in simulation mode: no real text message is sent and nothing costs money.",
  );
  await beat(page, 4_000);
  await typeInto(page, page.getByLabel("Mobile number"), "0918 123 4567", 70);
  await typeInto(page, page.getByLabel("Message"), "Kumusta ka, Nanay? Ingat ka palagi.", 40);
  await expect(page.getByText(/1 segment/)).toBeVisible();
  await caption(
    page,
    "Segments and credit cost are shown before sending. The sender must confirm consent.",
  );
  await beat(page, 4_000);
  const consent = page.getByLabel(/I have this person's permission to text them/);
  await press(page, consent);
  await expect(consent).toBeChecked();
  await beat(page, 1_500);
  await press(page, page.getByRole("button", { name: "Review and send" }));
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("SIMULATED")).toBeVisible();
  await caption(page, "Nothing is sent until the sender confirms.");
  await beat(page, 3_500);
  await press(page, dialog.getByRole("button", { name: "Send SMS" }));
  await expect(page).toHaveURL(/\/sms\/[0-9a-f-]{36}/);
  await caption(
    page,
    "The status moves forward only on provider callbacks. Accepted is never shown as delivered.",
  );
  const thread = page.getByRole("log", { name: "SMS messages" });
  await expect(thread.getByText("Delivered", { exact: false }).first()).toBeVisible({
    timeout: 60_000,
  });
  await beat(page, 3_000);
  mark("sms delivered");

  // A reply arrives through the signed webhook path, as the administrator's simulator.
  await caption(
    page,
    "Now the recipient replies. A signed inbound webhook puts it in the same thread, labelled SIMULATED.",
  );
  const reply = await request.post(`${API}/api/v1/admin/sms/simulate/inbound`, {
    headers: { Authorization: `Bearer ${await freshToken(request, admin)}` },
    data: {
      from_phone: "+639181234567",
      body: "Okay anak, ingat ka rin.",
      to_number: null,
      replay_id: null,
    },
  });
  expect(reply.status(), await reply.text()).toBe(200);
  await expect(thread.getByText("Okay anak, ingat ka rin.")).toBeVisible({ timeout: 30_000 });
  await beat(page, 5_000);
  mark("sms reply");

  // AI assistant: a draft only.
  await page.goto(`/messages/${conversationId}`);
  const panel = page.getByRole("region", { name: "AI assistant" });
  const openByDefault = await expect(panel)
    .toBeVisible({ timeout: 5_000 })
    .then(() => true)
    .catch(() => false);
  if (!openByDefault)
    await press(page, page.getByRole("button", { name: "AI assistant", exact: true }));
  await caption(
    page,
    "The AI assistant is off until you turn it on. It uses a demo provider with canned drafts here.",
  );
  await beat(page, 3_500);
  await press(page, panel.getByRole("button", { name: "Turn on the AI assistant" }));
  await expect(panel.getByText(/Demo assistant: answers are canned examples/)).toBeVisible();
  await typeInto(
    page,
    page.getByPlaceholder("Write a message"),
    "Good evening, see you tomorrow.",
    45,
  );
  await press(page, panel.getByRole("button", { name: "Translate" }));
  await panel.getByLabel("To").selectOption("fil");
  await press(page, panel.getByRole("button", { name: "Ask the assistant" }));
  const drafts = panel.getByRole("list", { name: "AI drafts" });
  await expect(drafts.getByText(/\[Filipino \(Tagalog\)\]/)).toBeVisible();
  await caption(
    page,
    "Every result is a draft. You accept, edit or reject it. The assistant never sends.",
  );
  await drafts.getByRole("button", { name: "Use", exact: true }).scrollIntoViewIfNeeded();
  await beat(page, 4_000);
  await press(page, drafts.getByRole("button", { name: "Use", exact: true }));
  await expect(page.getByText("AI-assisted").first()).toBeVisible();
  await caption(
    page,
    "Accepted drafts are marked AI-assisted. Nothing is sent until you press Send.",
  );
  await beat(page, 4_500);
  mark("ai");

  // Administration: a different person, signed in the same browser.
  await context.clearCookies();
  await signInBrowser(page, admin, "/admin");
  await expect(page.getByRole("heading", { name: "Administration" })).toBeVisible();
  await caption(
    page,
    "Administration: delivery monitoring, simulated traffic kept separate from live.",
  );
  await beat(page, 5_000);
  await press(
    page,
    page
      .getByRole("navigation", { name: "Administration" })
      .getByRole("link", { name: "SMS settings" }),
  );
  await expect(page.getByRole("heading", { name: "SMS administration" })).toBeVisible();
  const capabilities = page.getByRole("region", { name: "Country capabilities" });
  await expect(capabilities.getByText("Philippines")).toBeVisible();
  await capabilities.scrollIntoViewIfNeeded();
  await caption(
    page,
    "Country rules: the Philippines needs a registered sender, so live sending there stays gated.",
  );
  await beat(page, 6_000);
  mark("admin");

  // End card.
  await page.setContent(
    card("Chikka Reborn", [
      "Independent and Chikka-inspired. Not affiliated with the original service.",
      "SMS and AI in this demo are simulated. No real message was sent.",
      "Built with Kiro for Kiroween 2026, Resurrection category.",
      "github.com/victorbien/chikka-reborn",
    ]),
  );
  await beat(page, 7_000);
  mark("end");

  const video = page.video();
  await context.close();
  await benContext.close();
  if (video) await video.saveAs(OUTPUT_FILE);
  fs.readdirSync(OUTPUT_DIR)
    .filter((name) => name.endsWith(".webm") && name !== path.basename(OUTPUT_FILE))
    .forEach((name) => fs.rmSync(path.join(OUTPUT_DIR, name)));
  expect(fs.existsSync(OUTPUT_FILE)).toBe(true);
});
