// Wrapper around `react-scripts build` for single-service deployments.
//
// 1. If `npm run build` is invoked before `npm ci`, install Node deps first.
// 2. If backend Python deps are missing (e.g. Render service whose build
//    command is only `npm run build`), install them so gunicorn can start.
// 3. Transformers.js (browser bundle) contains a dead-code `Object(import.meta)`
//    expression that webpack reports as a "Critical dependency" warning, even
//    though the library notes it is safe to ignore in browser builds. CRA turns
//    warnings into build failures when CI=true, so run with CI disabled.
const { spawnSync } = require("child_process");
const path = require("path");

const root = path.resolve(__dirname, "..");

function run(cmd, args) {
  console.log(`> ${cmd} ${args.join(" ")}`);
  const result = spawnSync(cmd, args, {
    cwd: root,
    stdio: "inherit",
    shell: process.platform === "win32",
  });
  if (result.status !== 0) {
    process.exit(result.status || 1);
  }
}

function hasReactScripts() {
  try {
    require.resolve("react-scripts/scripts/build", { paths: [root] });
    return true;
  } catch (err) {
    return false;
  }
}

if (!hasReactScripts()) {
  run("npm", ["ci", "--no-audit", "--no-fund"]);
}

function hasPythonRequirements() {
  const check =
    "import flask, flask_cors, cv2, numpy, PIL, gunicorn, libsql, openpyxl, xlrd";
  for (const cmd of ["python3", "python"]) {
    const result = spawnSync(cmd, ["-c", check], {
      cwd: root,
      stdio: "ignore",
    });
    if (result.status === 0) return true;
  }
  return false;
}

if (!hasPythonRequirements()) {
  let installed = false;
  for (const cmd of ["python3", "python"]) {
    const result = spawnSync(
      cmd,
      ["-m", "pip", "install", "-r", "backend/requirements.txt"],
      { cwd: root, stdio: "inherit" }
    );
    if (result.status === 0) {
      installed = true;
      break;
    }
  }
  if (!installed) {
    console.error("Failed to install Python requirements for the backend.");
    process.exit(1);
  }
}

process.env.CI = "false";
require("react-scripts/scripts/build");
