import { expect, test } from "@playwright/test";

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
  await page.goto("/login");
  await page.getByRole("tab", { name: "Sign up" }).click();
  await page.getByLabel("Email").fill(`e2e-suggest-${Date.now()}@example.com`);
  await page.getByLabel("Password").fill("e2e-password-123");
  await page.getByRole("button", { name: "Create account" }).click();
  const panel = page.locator("aside").getByRole("region", { name: /^Good for/ });
  await expect(panel.getByRole("listitem")).toHaveCount(6);
  await panel.getByRole("button", { name: /^Add/ }).first().click();
  await expect(panel.getByRole("status")).toContainText("Added");
  await expect(page.locator("aside").getByRole("region", { name: "Cart" }).getByRole("listitem")).toHaveCount(1);
});
