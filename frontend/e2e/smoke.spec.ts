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
