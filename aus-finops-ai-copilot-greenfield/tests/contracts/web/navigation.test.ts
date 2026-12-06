import assert from "node:assert/strict";
import test from "node:test";

import { visibleNavigation } from "@/lib/navigation";

test("navigation is the union of explicit capabilities", () => {
  const items = visibleNavigation({
    capabilities: ["case.read", "audit.read"],
  });

  assert.deepEqual(items.map((item) => item.id), ["cases", "audit"]);
});

test("system administration does not imply Case content navigation", () => {
  const items = visibleNavigation({ capabilities: ["configuration.manage"] });

  assert.deepEqual(items.map((item) => item.id), ["admin"]);
});
