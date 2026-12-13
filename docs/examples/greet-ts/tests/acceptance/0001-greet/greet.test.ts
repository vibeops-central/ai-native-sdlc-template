import { describe, expect, test } from "vitest";

import { greet } from "../../../src/greet";

test("greets by name", () => {
  expect(greet("Ada")).toBe("Hello, Ada!");
});

test("trims spaces", () => {
  expect(greet("  Ada  ")).toBe("Hello, Ada!");
});

test("keeps inner spaces", () => {
  expect(greet("Ada Lovelace")).toBe("Hello, Ada Lovelace!");
});

describe("rejects blank names", () => {
  test.each(["", "   "])("rejects %j", (name) => {
    expect(() => greet(name)).toThrow();
  });
});
