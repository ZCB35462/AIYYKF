import { expect, it } from "vitest";
import { defaultWorkspace } from "./navigation";

it("uses the analysis workspace only with both capability and data scope", () => {
  expect(defaultWorkspace({ capabilities: ["run_analysis"], data_scopes: ["CN-EAST"] })).toBe("/analysis");
  expect(defaultWorkspace({ capabilities: ["run_analysis"], data_scopes: [] })).toBe("/knowledge");
  expect(defaultWorkspace({ capabilities: ["manage_grants"], data_scopes: ["*"] })).toBe("/knowledge");
});
