import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ToolTraceRow } from "@/components/ToolTraceRow";

describe("ToolTraceRow", () => {
  it("stays closed while the tool runs, so the arguments are not shown", () => {
    const trace = { id: "c1", name: "add_to_cart", arguments: { dish_id: "D0001" }, status: "running" as const };
    const html = renderToStaticMarkup(createElement(ToolTraceRow, { trace }));
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain("Adding to cart");
    expect(html).not.toContain("D0001");
  });
});
