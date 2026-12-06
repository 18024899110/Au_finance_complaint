import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const testDirectory = dirname(fileURLToPath(import.meta.url));
const workspaceRoot = join(testDirectory, "..", "..", "..");

test("Draft panel displays replies without exposing file export controls", () => {
  const panel = readFileSync(
    join(workspaceRoot, "apps", "web", "src", "components", "workspace", "DraftPanel.tsx"),
    "utf8",
  );
  const workspace = readFileSync(
    join(workspaceRoot, "apps", "web", "src", "components", "workspace", "CaseWorkspace.tsx"),
    "utf8",
  );

  assert.doesNotMatch(panel, /onExport|requestExport|请求 PDF|can_copy|draft-actions/);
  assert.doesNotMatch(workspace, /onExport|requestExport/);
  assert.match(panel, /当前仅显示在线回复/);
});
