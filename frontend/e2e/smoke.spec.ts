import { expect, test, type Page } from "@playwright/test";

test("sign up, chat, see the tool trace and the cart update", async ({ page }) => {
  const email = `e2e-${Date.now()}@example.com`;

  await page.goto("/login");
  await page.getByRole("tab", { name: "Sign up" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("e2e-password-123");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/chat/);

  await expect(page.getByRole("heading", { name: "What would you like to eat?" })).toBeVisible();
  const box = page.getByLabel("Message to Genie");
  await box.fill("Add a masala dosa please");
  await box.press("Enter");

  // the tool trace: readable name and result summary
  const trace = page.getByRole("button", { name: /Adding to cart/ });
  await expect(trace).toBeVisible();
  await expect(trace).toContainText("Cart: 1 item, ₹343");
  // the row is closed: the arguments show only after a click, and a second click hides them
  await expect(trace).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByText("add_to_cart", { exact: true })).toHaveCount(0);
  await trace.click();
  await expect(page.getByText("add_to_cart", { exact: true })).toBeVisible();
  await trace.click();
  await expect(page.getByText("add_to_cart", { exact: true })).toHaveCount(0);
  // the streamed answer
  await expect(page.getByText("Added one Mysore Masala Dosa to your cart.")).toBeVisible();
  // the cart panel, updated from the cart event
  const cart = page.locator("aside").getByRole("region", { name: "Cart" });
  await expect(cart).toContainText("Mysore Masala Dosa");
  await expect(cart.getByTestId("cart-total")).toHaveText("₹343");
  // the cart buttons call the REST API
  await cart.getByRole("button", { name: "One more Mysore Masala Dosa" }).click();
  await expect(cart.getByTestId("cart-total")).toHaveText("₹686");
  // the new conversation is in the sidebar and in the URL
  await expect(page).toHaveURL(/\/chat\?c=\d+/);
  await expect(
    page.getByRole("navigation", { name: "Conversations" }).getByRole("button", { name: "Add a masala dosa please", exact: true }),
  ).toBeVisible();
});

test("chat follows new content at the bottom, and shows New messages when scrolled up", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 640 });
  await page.goto("/login");
  await page.getByRole("tab", { name: "Sign up" }).click();
  await page.getByLabel("Email").fill(`e2e-scroll-${Date.now()}@example.com`);
  await page.getByLabel("Password").fill("e2e-password-123");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/chat/);

  const box = page.getByLabel("Message to Genie");
  await box.fill("Add a masala dosa please");
  await box.press("Enter");
  await expect(page.getByText("Added one Mysore Masala Dosa to your cart.")).toBeVisible();

  // Grow the message area the way new messages do (the observer watches its size).
  const grow = (px: number) =>
    page.evaluate((height) => {
      const scroller = document.querySelector("main div.overflow-y-auto") as HTMLElement;
      const filler = document.createElement("div");
      filler.style.height = `${height}px`;
      scroller.firstElementChild!.appendChild(filler);
    }, px);
  const distance = () =>
    page.evaluate(() => {
      const s = document.querySelector("main div.overflow-y-auto") as HTMLElement;
      return s.scrollHeight - s.scrollTop - s.clientHeight;
    });
  const newMessages = page.getByRole("button", { name: /New messages/ });

  // At the bottom: new content is followed, no button.
  await grow(1500);
  await expect.poll(distance).toBeLessThanOrEqual(80);
  await expect(newMessages).toHaveCount(0);

  // Scrolled up on purpose (more than 80 px): the view stays, the button appears.
  await page.evaluate(() => {
    const s = document.querySelector("main div.overflow-y-auto") as HTMLElement;
    s.scrollTop = s.scrollHeight - s.clientHeight - 600;
  });
  const before = await page.evaluate(() => (document.querySelector("main div.overflow-y-auto") as HTMLElement).scrollTop);
  await grow(400);
  await expect(newMessages).toBeVisible();
  expect(await page.evaluate(() => (document.querySelector("main div.overflow-y-auto") as HTMLElement).scrollTop)).toBe(before);

  // The button scrolls down and goes away.
  await newMessages.click();
  await expect.poll(distance).toBeLessThanOrEqual(80);
  await expect(newMessages).toHaveCount(0);
});

test("a suggested dish goes into the cart with one click", async ({ page }) => {
  const asked: Record<string, string>[] = [];
  await page.route("https://api.open-meteo.com/**", (route) => {
    asked.push(Object.fromEntries(new URL(route.request().url()).searchParams));
    return route.fulfill({
      json: { current: { temperature_2m: 36, weather_code: 0 } },
      headers: { "access-control-allow-origin": "*" },
    });
  });
  await page.goto("/login");
  await page.getByRole("tab", { name: "Sign up" }).click();
  await page.getByLabel("Email").fill(`e2e-suggest-${Date.now()}@example.com`);
  await page.getByLabel("Password").fill("e2e-password-123");
  await page.getByRole("button", { name: "Create account" }).click();
  const panel = page.locator("aside").getByRole("region", { name: /^Good for/ });
  await expect(panel).toContainText("36°C, clear · Light and mild food for the heat");
  await expect(panel.getByRole("link", { name: "Weather data by Open-Meteo.com" })).toBeVisible();
  await expect(panel.getByRole("listitem")).toHaveCount(6);
  expect(Object.keys(asked[0]).sort()).toEqual(["current", "latitude", "longitude"]);
  await panel.getByRole("button", { name: /^Add/ }).first().click();
  await expect(panel.getByRole("status")).toContainText("Added");
  await expect(page.locator("aside").getByRole("region", { name: "Cart" }).getByRole("listitem")).toHaveCount(1);
});

test("suggestions show without weather when Open-Meteo cannot be reached", async ({ page }) => {
  await page.route("https://api.open-meteo.com/**", (route) => route.abort());
  await signUp(page, "no-weather");
  const panel = page.locator("aside").getByRole("region", { name: /^Good for/ });
  await expect(panel.getByRole("listitem")).toHaveCount(6);
  await expect(panel).not.toContainText("°C");
  await expect(panel.getByRole("link")).toHaveCount(0);
});

/** A fake Web Speech API: it "hears" one sentence and records what is spoken. */
const FAKE_SPEECH = `
  window.spoken = [];
  window.SpeechRecognition = class {
    start() { window.recognition = this; }
    stop() { this.onend?.(); }
    abort() {}
  };
  window.hear = (text) => window.recognition.onresult({ results: { length: 1, 0: { length: 1, 0: { transcript: text } } } });
  Object.defineProperty(window, "speechSynthesis", { value: { cancel() {}, speak(u) { window.spoken.push(u.text); } } });
  window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
`;

async function signUp(page: Page, name: string) {
  await page.goto("/login");
  await page.getByRole("tab", { name: "Sign up" }).click();
  await page.getByLabel("Email").fill(`e2e-${name}-${Date.now()}@example.com`);
  await page.getByLabel("Password").fill("e2e-password-123");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/chat/);
}

async function say(page: Page, text: string) {
  const box = page.getByLabel("Message to Genie");
  await box.fill(text);
  await box.press("Enter");
}

test("the preview card and the order card show the address of the profile", async ({ page }) => {
  await signUp(page, "address");
  await say(page, "Add a masala dosa please");
  await expect(page.getByText("Added one Mysore Masala Dosa to your cart.")).toBeVisible();
  await say(page, "preview");
  const preview = page.getByRole("region", { name: /Order preview/ });
  await expect(preview).toContainText("No delivery address is saved. Please add it in Profile.");
  await expect(preview).not.toContainText("Deliver to");

  await page.goto("/profile");
  await page.getByLabel("Delivery address").fill("12 MG Road, Bengaluru");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await page.goto("/chat");
  await say(page, "preview");
  await expect(preview).toContainText("Deliver to: 12 MG Road, Bengaluru");
  await expect(preview).not.toContainText("No delivery address");
  await preview.getByRole("button", { name: "Yes, place order" }).click();
  await expect(page.locator("aside").getByRole("region", { name: /^Order #/ })).toContainText("Deliver to: 12 MG Road, Bengaluru");
});

test("the preview card shows the warning for a restaurant in another city", async ({ page }) => {
  await signUp(page, "city");
  await page.goto("/profile");
  await page.getByLabel("City").selectOption("Mumbai");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await page.goto("/chat");
  await say(page, "Add a masala dosa please"); // the restaurant is in Bengaluru
  await expect(page.getByText("Added one Mysore Masala Dosa to your cart.")).toBeVisible();
  await say(page, "preview");
  const preview = page.getByRole("region", { name: /Order preview/ });
  await expect(preview.getByRole("listitem").filter({ hasText: "⚠" }).first()).toHaveText(
    /^⚠ Different city: Chaat Hub 1 is in Bengaluru, but your city is Mumbai\. Delivery takes about \d+ h \d+ min\. Check this before you say yes\.$/,
  );
  await preview.getByRole("button", { name: "Yes, place order" }).click();
  await expect(page.locator("aside").getByRole("region", { name: /^Order #/ })).toBeVisible();
});

/** Adds a dish, previews it and orders it. Returns the order card. */
async function placeOrder(page: Page) {
  await say(page, "Add a masala dosa please");
  await expect(page.getByText("Added one Mysore Masala Dosa to your cart.")).toBeVisible();
  await say(page, "preview");
  await page.getByRole("button", { name: "Yes, place order" }).click();
  return page.locator("aside").getByRole("region", { name: /^Order #/ });
}

test("the server pushes the order status, and the stream closes when the page is left", async ({ page }) => {
  test.setTimeout(60_000); // one status stage takes 20 seconds
  await signUp(page, "tracking");
  const checks: string[] = [];
  page.on("request", (r) => {
    if (/\/api\/orders\/\d+$/.test(r.url())) checks.push(r.url());
  });
  const opened = page.waitForRequest(/\/api\/orders\/\d+\/events$/);
  const closed = page.waitForEvent("requestfailed", { predicate: (r) => r.url().endsWith("/events"), timeout: 40_000 });
  const card = await placeOrder(page);
  await opened;
  await expect(card).toContainText("Placed");
  await expect(card).toContainText("Accepted", { timeout: 25_000 }); // a stage is 20 seconds
  expect(checks).toEqual([]); // pushed, not polled
  await page.getByRole("link", { name: "Profile" }).first().click();
  await closed;
});

test("the order card checks every 3 seconds when the stream fails", async ({ page }) => {
  await page.route(/\/api\/orders\/\d+\/events$/, (route) => route.abort());
  await signUp(page, "polling");
  const check = page.waitForResponse(/\/api\/orders\/\d+$/);
  await placeOrder(page);
  expect((await check).status()).toBe(200);
});

test("speech fills the message box and waits for Send, and the reply is spoken", async ({ page }) => {
  await page.addInitScript(FAKE_SPEECH);
  await signUp(page, "voice");
  await page.getByRole("button", { name: "Spoken replies: off" }).click();
  const box = page.getByLabel("Message to Genie");
  await box.fill("please");
  await page.getByRole("button", { name: "Speak", exact: true }).click();
  await page.evaluate(() => (window as unknown as { hear: (t: string) => void }).hear("add a masala dosa"));
  await expect(box).toHaveValue("please add a masala dosa");
  await expect(page.getByRole("list", { name: "Messages" })).toHaveCount(0); // nothing was sent
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("Added one Mysore Masala Dosa to your cart.")).toBeVisible();
  await expect.poll(() => page.evaluate(() => (window as unknown as { spoken: string[] }).spoken)).toEqual([
    "Added one Mysore Masala Dosa to your cart.",
  ]);
  await expect(box).toHaveValue("");
});

test("without browser support there are no voice buttons", async ({ page }) => {
  await page.addInitScript(`
    delete window.SpeechRecognition; delete window.webkitSpeechRecognition;
    Object.defineProperty(window, "speechSynthesis", { value: undefined });
  `);
  await signUp(page, "novoice");
  await expect(page.getByRole("button", { name: "Send" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Speak", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Spoken replies/ })).toHaveCount(0);
});

test("a friend without an account adds a dish with the share link, and the host sees who", async ({ page, browser }) => {
  await signUp(page, "host");
  await page.getByLabel("Message to Genie").fill("Add a masala dosa please");
  await page.getByRole("button", { name: "Send" }).click();
  const share = page.locator("aside").getByRole("region", { name: "Group order" });
  await share.getByRole("button", { name: "Make a share link" }).click();
  const url = await share.getByLabel("Share link").inputValue();
  expect(url).toMatch(/\/group#[\w-]{32}$/);

  const friend = await (await browser.newContext()).newPage(); // no login here
  const requests: string[] = [];
  friend.on("request", (r) => requests.push(r.url()));
  await friend.goto(url);
  await expect(friend.getByRole("heading", { name: /Group order · Chaat Hub 1/ })).toBeVisible();
  const menu = friend.getByRole("region", { name: "Dishes you can add" });
  await expect(menu.getByRole("button", { name: /^Add/ }).first()).toBeDisabled(); // a name is needed
  await friend.getByLabel("Your name").fill("Asha");
  await menu.getByRole("button", { name: "Add Idli Sambar" }).first().click();
  await expect(friend.getByRole("status")).toContainText("Added Idli Sambar");
  await expect(friend.getByRole("region", { name: "Cart" })).toContainText("Added by: Asha × 1");
  await expect(friend.getByRole("button", { name: /order/i })).toHaveCount(0);
  expect(requests.some((r) => r.includes(url.split("#")[1]))).toBe(false); // the token is in no request address

  const cart = page.locator("aside").getByRole("region", { name: "Cart" });
  await expect(cart).toContainText("Added by: Asha × 1", { timeout: 8000 }); // the host page asks every 5 seconds
  await share.getByRole("button", { name: "Close link" }).click();
  await friend.reload();
  await expect(friend.getByText("This link is not valid any more")).toBeVisible();
});
