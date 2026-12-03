import { spawnSync } from "node:child_process";
import path from "node:path";

const python = process.env.AIYYKF_TEST_PYTHON || "python";
const script = path.resolve(process.cwd(), "../scripts/run_workspace_browser_tests.py");
const result = spawnSync(python, [script, ...process.argv.slice(2)], { stdio: "inherit" });
if (result.error) {
  console.error(`Unable to start offline browser runner: ${result.error.message}`);
  process.exit(1);
}
process.exit(result.status ?? 1);
