#!/usr/bin/env node
import { spawnSync } from "node:child_process";
import {
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  statSync,
  writeFileSync,
} from "node:fs";
import path from "node:path";

const mode = process.argv[2];
const context = await readHookContext();
const cwd = path.resolve(context.cwd ?? process.env.PI_PROJECT_DIR ?? process.cwd());

process.chdir(cwd);

const reportPath = path.join(cwd, ".taste", "agent-hooks", "latest.md");
const generatedDirs = new Set([
  ".git",
  ".mypy_cache",
  ".pytest_cache",
  ".ruff_cache",
  ".tox",
  ".venv",
  "build",
  "coverage",
  "dist",
  "node_modules",
  "venv",
  "vendor",
]);
const biomeExtensions = [
  ".cjs",
  ".css",
  ".cts",
  ".gql",
  ".graphql",
  ".html",
  ".js",
  ".json",
  ".jsonc",
  ".jsx",
  ".mjs",
  ".mts",
  ".scss",
  ".ts",
  ".tsx",
];
const scriptExtensions = [".cjs", ".cts", ".js", ".jsx", ".mjs", ".mts", ".ts", ".tsx"];

switch (mode) {
  case "guard-bash":
    guardBash();
    break;
  case "guard-write":
    guardWrite();
    break;
  case "python-file-changed":
    process.exitCode = runPythonFileChanged();
    break;
  case "typescript-file-changed":
    process.exitCode = runTypeScriptFileChanged();
    break;
  case "session-idle":
    process.exitCode = runSessionIdle();
    break;
  default:
    console.error(`[coding-taste hook] unknown mode: ${mode ?? "(missing)"}`);
    process.exitCode = 1;
}

async function readHookContext() {
  const chunks = [];

  for await (const chunk of process.stdin) {
    chunks.push(Buffer.from(chunk));
  }

  const raw = Buffer.concat(chunks).toString("utf8").trim();

  if (raw.length === 0) {
    return {};
  }

  try {
    return JSON.parse(raw);
  } catch (error) {
    console.error(
      `[coding-taste hook] could not parse hook context JSON: ${error.message}`,
    );
    return {};
  }
}

function guardBash() {
  const command = pickString(context.tool_args?.command, context.tool_args?.cmd);

  if (!command) {
    return;
  }

  const blockedRules = [
    {
      pattern: /\bgit\s+reset\s+--hard\b/,
      reason: "git reset --hard can erase user work",
    },
    {
      pattern: /\bgit\s+clean\b[\s\S]*(?:\s-f|--force|-df|-fd)\b/,
      reason: "git clean with force can delete untracked user files",
    },
    {
      pattern: /\bgit\s+push\b[\s\S]*(?:--force|-f|--force-with-lease)\b/,
      reason: "force pushing should be an explicit human action",
    },
    {
      pattern: /\bgit\s+branch\s+-D\b/,
      reason: "force deleting branches should be an explicit human action",
    },
    {
      pattern: /\bgit\s+checkout\s+--\s+/,
      reason: "git checkout -- can silently revert user changes",
    },
    {
      pattern: /\bgit\s+restore\b/,
      reason: "git restore can silently revert user changes",
    },
    {
      pattern: /\bsudo\b/,
      reason: "sudo is outside the expected agent write surface",
    },
    {
      pattern: /\b(?:curl|wget)\b[\s\S]*\|\s*(?:sh|bash|zsh)\b/,
      reason: "pipe-to-shell installers need explicit human approval",
    },
    {
      pattern: /\bchmod\s+(?:-R\s+)?777\b/,
      reason: "chmod 777 is too broad for an automated agent",
    },
    {
      pattern:
        /\brm\s+-[^\n;|&]*r[^\n;|&]*f[^\n;|&]*(?:\s+\/|\s+~(?:\/|\s|$)|\s+\.(?:\s|$)|\s+\*)/,
      reason: "broad rm -rf targets are blocked",
    },
  ];

  const match = blockedRules.find((rule) => rule.pattern.test(command));

  if (!match) {
    return;
  }

  console.error(`[coding-taste hook] blocked bash command: ${match.reason}`);
  console.error(command);
  process.exit(2);
}

function guardWrite() {
  const targetPath = pickString(
    context.tool_args?.filePath,
    context.tool_args?.file_path,
    context.tool_args?.path,
    context.tool_args?.file,
  );

  if (!targetPath) {
    return;
  }

  const resolved = path.resolve(cwd, targetPath);

  if (!isInsideProject(resolved)) {
    return;
  }

  const relativePath = toProjectPath(resolved);

  if (isGeneratedOrVendorPath(relativePath)) {
    blockWrite(
      targetPath,
      "generated, dependency, cache, and vendor paths are not edited directly",
    );
  }

  if (
    relativePath === ".taste/managed-files.json" ||
    relativePath === ".taste/local-state.json"
  ) {
    blockWrite(targetPath, "taste state files are managed by the taste CLI");
  }
}

function blockWrite(targetPath, reason) {
  console.error(`[coding-taste hook] blocked write to ${targetPath}: ${reason}`);
  process.exit(2);
}

function runPythonFileChanged() {
  const files = changedExistingFiles([".py"]);
  const results = [];

  if (files.length === 0) {
    return 0;
  }

  const ruff = findPythonTool("ruff");
  if (ruff) {
    results.push(
      runCommand("ruff format changed Python files", ruff.command, [
        ...ruff.prefixArgs,
        "format",
        ...files,
      ]),
    );
  } else {
    note("ruff not found; skipped Python formatting");
  }

  const pydoclint = findPythonTool("pydoclint");
  if (pydoclint) {
    results.push(
      runCommand(
        "pydoclint changed Python files",
        pydoclint.command,
        [...pydoclint.prefixArgs, ...files],
        { advisory: true },
      ),
    );
  } else {
    note("pydoclint not found; skipped changed-file docstring check");
  }

  return requiredFailureCount(results) > 0 ? 1 : 0;
}

function runTypeScriptFileChanged() {
  const packageJson = readPackageJson();
  const biomeFiles = changedExistingFiles(biomeExtensions);
  const lintFiles = changedExistingFiles(scriptExtensions);
  const results = [];

  if (runBiomeFileChangedChecks(results, packageJson, biomeFiles, lintFiles)) {
    return requiredFailureCount(results) > 0 ? 1 : 0;
  }

  const prettierFiles = changedExistingFiles([
    ".cjs",
    ".cts",
    ".js",
    ".jsx",
    ".json",
    ".jsonc",
    ".mjs",
    ".mts",
    ".ts",
    ".tsx",
  ]);
  const prettier = findNodeTool("prettier");

  if (prettier && prettierFiles.length > 0) {
    results.push(
      runCommand("prettier changed TypeScript files", prettier.command, [
        "--write",
        ...prettierFiles,
      ]),
    );
  } else if (prettierFiles.length > 0) {
    note("prettier not found; skipped TypeScript changed-file formatting");
  }

  const eslintConfigured = hasEslintConfig(packageJson);
  const eslint = eslintConfigured ? findNodeTool("eslint") : undefined;
  if (eslint && lintFiles.length > 0) {
    results.push(
      runCommand("eslint changed TypeScript files", eslint.command, [...lintFiles], {
        advisory: true,
      }),
    );
  } else if (lintFiles.length > 0 && !eslintConfigured) {
    note("eslint config not found; skipped TypeScript changed-file lint check");
  } else if (lintFiles.length > 0) {
    note("eslint not found; skipped TypeScript changed-file lint check");
  }

  return requiredFailureCount(results) > 0 ? 1 : 0;
}

function runBiomeFileChangedChecks(results, packageJson, biomeFiles, lintFiles) {
  if (!hasBiomeConfig(packageJson)) {
    return false;
  }

  if (biomeFiles.length === 0 && lintFiles.length === 0) {
    return true;
  }

  const biome = findNodeTool("biome");
  if (!biome) {
    note("biome not found; skipped changed-file Biome checks");
    return true;
  }

  if (biomeFiles.length > 0) {
    results.push(
      runCommand("biome format changed web files", biome.command, [
        "format",
        "--write",
        ...biomeFiles,
      ]),
    );
  }

  if (lintFiles.length > 0) {
    results.push(
      runCommand(
        "biome lint changed TypeScript files",
        biome.command,
        ["lint", ...lintFiles],
        { advisory: true },
      ),
    );
  }

  return true;
}

function runSessionIdle() {
  const results = [];

  if (looksLikePythonProject()) {
    runPythonIdleChecks(results);
  }

  if (looksLikeTypeScriptProject()) {
    runTypeScriptIdleChecks(results);
  }

  if (results.length === 0) {
    writeReport("Coding taste idle checks", [
      "No Python or TypeScript project checks were detected.",
    ]);
    console.log("[coding-taste hook] no Python or TypeScript idle checks detected");
    return 0;
  }

  const failed = requiredFailureCount(results);
  writeReport("Coding taste idle checks", formatResults(results));

  if (failed > 0) {
    console.error(
      `[coding-taste hook] ${failed} required idle check(s) failed; see ${path.relative(cwd, reportPath)}`,
    );
    return 1;
  }

  console.log(
    `[coding-taste hook] idle checks passed; see ${path.relative(cwd, reportPath)}`,
  );
  return 0;
}

function runPythonIdleChecks(results) {
  const ruff = findPythonTool("ruff");
  if (ruff) {
    results.push(
      runCommand("ruff format all Python files", ruff.command, [
        ...ruff.prefixArgs,
        "format",
        ".",
      ]),
    );
    results.push(
      runCommand("ruff check all Python files", ruff.command, [
        ...ruff.prefixArgs,
        "check",
        ".",
      ]),
    );
  } else {
    results.push(skippedResult("ruff", "ruff not found"));
  }

  const typeChecker =
    findPythonTool("ty") ?? findPythonTool("pyright") ?? findPythonTool("mypy");
  if (typeChecker) {
    const args =
      typeChecker.tool === "ty" ? ["check"] : typeChecker.tool === "mypy" ? ["."] : [];
    results.push(
      runCommand(`${typeChecker.tool} Python type check`, typeChecker.command, [
        ...typeChecker.prefixArgs,
        ...args,
      ]),
    );
  } else {
    results.push(
      skippedResult("Python type check", "ty, pyright, and mypy were not found"),
    );
  }

  const pydoclint = findPythonTool("pydoclint");
  if (pydoclint) {
    results.push(
      runCommand("pydoclint all Python files", pydoclint.command, [
        ...pydoclint.prefixArgs,
        ".",
      ]),
    );
  } else {
    results.push(skippedResult("pydoclint", "pydoclint not found"));
  }

  if (process.env.PI_HOOKS_RUN_TESTS === "1" && existsSync(path.join(cwd, "tests"))) {
    const pytest = findPythonTool("pytest");
    if (pytest) {
      results.push(
        runCommand("pytest", pytest.command, [
          ...pytest.prefixArgs,
          "tests",
          "--maxfail=1",
          "--disable-warnings",
        ]),
      );
    } else {
      results.push(skippedResult("pytest", "pytest not found"));
    }
  }
}

function runTypeScriptIdleChecks(results) {
  const packageJson = readPackageJson();

  if (hasBiomeConfig(packageJson)) {
    runBiomeIdleChecks(results);
    runTypeCheckAndTests(results, packageJson);
    return;
  }

  const prettier = findNodeTool("prettier");
  if (prettier) {
    results.push(
      runCommand("prettier all project files", prettier.command, ["--write", "."]),
    );
  } else {
    results.push(skippedResult("prettier", "prettier not found"));
  }

  const ranLintOrTypecheck =
    runPackageScriptIfPresent(results, packageJson, "lint") ||
    (hasEslintConfig(packageJson) &&
      runToolIfPresent(results, "eslint", ["."], "eslint all files"));
  if (!ranLintOrTypecheck && !hasEslintConfig(packageJson)) {
    results.push(skippedResult("eslint", "eslint config not found"));
  }
  runTypeCheckAndTests(results, packageJson, ranLintOrTypecheck);
}

function runBiomeIdleChecks(results) {
  const biome = findNodeTool("biome");
  if (!biome) {
    results.push(skippedResult("biome", "biome not found"));
    return;
  }

  results.push(
    runCommand("biome format all web files", biome.command, ["format", "--write", "."]),
  );
  results.push(
    runCommand("biome lint all TypeScript files", biome.command, ["lint", "."]),
  );
}

function runTypeCheckAndTests(results, packageJson, ranLintOrTypecheck = true) {
  const ranTypecheck =
    runPackageScriptIfPresent(results, packageJson, "typecheck") ||
    runToolIfPresent(results, "tsc", ["--noEmit"], "tsc --noEmit");

  if (!ranLintOrTypecheck && !ranTypecheck && packageJson?.scripts?.check) {
    runPackageScript(results, "check");
  }

  if (process.env.PI_HOOKS_RUN_TESTS === "1" && packageJson?.scripts?.test) {
    runPackageScript(results, "test");
  }
}

function runPackageScriptIfPresent(results, packageJson, scriptName) {
  if (!packageJson?.scripts?.[scriptName]) {
    return false;
  }

  runPackageScript(results, scriptName);
  return true;
}

function runPackageScript(results, scriptName) {
  const manager = packageManager();
  const command = manager === "yarn" ? "yarn" : manager;
  const args = manager === "yarn" ? [scriptName] : ["run", scriptName];
  results.push(runCommand(`${manager} run ${scriptName}`, command, args));
}

function runToolIfPresent(results, tool, args, label) {
  const found = findNodeTool(tool);
  if (!found) {
    return false;
  }

  results.push(runCommand(label, found.command, args));
  return true;
}

function runCommand(label, command, args, options = {}) {
  console.log(`[coding-taste hook] ${label}`);
  const result = spawnSync(command, args, {
    cwd,
    encoding: "utf8",
    maxBuffer: 1024 * 1024 * 8,
  });

  const output = `${result.stdout ?? ""}${result.stderr ?? ""}`.trim();
  const status = result.error ? 127 : (result.status ?? 0);

  if (output.length > 0) {
    console.log(output);
  }

  return {
    advisory: options.advisory === true,
    command: shellLine(command, args),
    label,
    output,
    status,
  };
}

function changedExistingFiles(extensions) {
  const extensionSet = new Set(extensions);
  const files = new Set();

  for (const file of Array.isArray(context.files) ? context.files : []) {
    addChangedPath(files, file);
  }

  for (const change of Array.isArray(context.changes) ? context.changes : []) {
    if (change?.operation === "delete") {
      continue;
    }

    addChangedPath(files, change?.toPath ?? change?.path);
  }

  return Array.from(files).filter((file) => {
    const resolved = path.resolve(cwd, file);
    const relativePath = toProjectPath(resolved);
    return (
      extensionSet.has(path.extname(file)) &&
      isInsideProject(resolved) &&
      !isGeneratedOrVendorPath(relativePath) &&
      existsSync(resolved) &&
      statSync(resolved).isFile()
    );
  });
}

function addChangedPath(files, file) {
  if (typeof file !== "string" || file.length === 0) {
    return;
  }

  files.add(toProjectPath(path.resolve(cwd, file)));
}

function findPythonTool(tool) {
  for (const candidate of [
    path.join(cwd, ".venv", "bin", tool),
    path.join(cwd, "venv", "bin", tool),
  ]) {
    if (existsSync(candidate)) {
      return { command: candidate, prefixArgs: [], tool };
    }
  }

  if (commandExists(tool)) {
    return { command: tool, prefixArgs: [], tool };
  }

  if (existsSync(path.join(cwd, "pyproject.toml")) && commandExists("uv")) {
    return { command: "uv", prefixArgs: ["run", "--quiet", tool], tool };
  }
}

function findNodeTool(tool) {
  const local = path.join(cwd, "node_modules", ".bin", tool);

  if (existsSync(local)) {
    return { command: local };
  }

  if (commandExists(tool)) {
    return { command: tool };
  }
}

function commandExists(command) {
  const result = spawnSync("bash", ["-lc", `command -v ${shellQuote(command)}`], {
    cwd,
    encoding: "utf8",
  });

  return result.status === 0;
}

function looksLikePythonProject() {
  return ["Pipfile", "pyproject.toml", "requirements.txt", "setup.cfg", "setup.py"].some(
    (file) => existsSync(path.join(cwd, file)),
  );
}

function looksLikeTypeScriptProject() {
  const packageJson = readPackageJson();
  return (
    Boolean(packageJson) &&
    (existsSync(path.join(cwd, "tsconfig.json")) ||
      projectFiles().some((file) => /\.(?:cjs|cts|js|jsx|mjs|mts|ts|tsx)$/.test(file)))
  );
}

function projectFiles() {
  const gitResult = spawnSync("git", ["ls-files"], {
    cwd,
    encoding: "utf8",
    maxBuffer: 1024 * 1024 * 8,
  });

  if (gitResult.status === 0 && gitResult.stdout.trim().length > 0) {
    return gitResult.stdout.split("\n").filter(Boolean);
  }

  return walk(cwd).map((file) => toProjectPath(file));
}

function walk(dir, output = []) {
  if (output.length > 5000) {
    return output;
  }

  for (const entry of safeReadDir(dir)) {
    const absolute = path.join(dir, entry.name);
    const relativePath = toProjectPath(absolute);

    if (entry.isDirectory()) {
      if (!isGeneratedOrVendorPath(relativePath)) {
        walk(absolute, output);
      }
      continue;
    }

    if (entry.isFile()) {
      output.push(absolute);
    }
  }

  return output;
}

function safeReadDir(dir) {
  try {
    return readdirSync(dir, { withFileTypes: true });
  } catch {
    return [];
  }
}

function readPackageJson() {
  try {
    return JSON.parse(readFileSync(path.join(cwd, "package.json"), "utf8"));
  } catch {
    return undefined;
  }
}

function hasEslintConfig(packageJson = readPackageJson()) {
  return (
    Boolean(packageJson?.eslintConfig) ||
    [
      "eslint.config.js",
      "eslint.config.mjs",
      "eslint.config.cjs",
      "eslint.config.ts",
      "eslint.config.mts",
      "eslint.config.cts",
      ".eslintrc",
      ".eslintrc.js",
      ".eslintrc.cjs",
      ".eslintrc.json",
      ".eslintrc.yaml",
      ".eslintrc.yml",
    ].some((file) => existsSync(path.join(cwd, file)))
  );
}

function hasBiomeConfig(packageJson = readPackageJson()) {
  return (
    Boolean(packageJson?.biome) ||
    ["biome.json", "biome.jsonc"].some((file) => existsSync(path.join(cwd, file)))
  );
}

function packageManager() {
  const packageJson = readPackageJson();
  const declared =
    typeof packageJson?.packageManager === "string"
      ? packageJson.packageManager.split("@")[0]
      : undefined;

  if (
    declared === "pnpm" ||
    declared === "yarn" ||
    declared === "bun" ||
    declared === "npm"
  ) {
    return declared;
  }

  if (existsSync(path.join(cwd, "pnpm-lock.yaml"))) return "pnpm";
  if (existsSync(path.join(cwd, "yarn.lock"))) return "yarn";
  if (existsSync(path.join(cwd, "bun.lock")) || existsSync(path.join(cwd, "bun.lockb")))
    return "bun";
  return "npm";
}

function requiredFailureCount(results) {
  return results.filter((result) => result.status !== 0 && result.advisory !== true)
    .length;
}

function skippedResult(label, reason) {
  console.log(`[coding-taste hook] skipped ${label}: ${reason}`);
  return { advisory: true, command: "", label, output: reason, status: 0 };
}

function formatResults(results) {
  return results.map((result) => {
    const status =
      result.status === 0 ? "pass" : result.advisory ? "advisory-fail" : "fail";
    const lines = [`## ${result.label}`, "", `- status: ${status}`];

    if (result.command) {
      lines.push(`- command: \`${result.command}\``);
    }

    if (result.output) {
      lines.push("", "```text", truncate(result.output, 12000), "```");
    }

    return lines.join("\n");
  });
}

function writeReport(title, sections) {
  mkdirSync(path.dirname(reportPath), { recursive: true });
  writeFileSync(reportPath, [`# ${title}`, "", ...sections].join("\n\n") + "\n");
}

function note(message) {
  console.log(`[coding-taste hook] ${message}`);
}

function pickString(...values) {
  return values.find((value) => typeof value === "string" && value.trim().length > 0);
}

function isInsideProject(resolved) {
  const relativePath = path.relative(cwd, resolved);
  return (
    relativePath === "" ||
    (!relativePath.startsWith("..") && !path.isAbsolute(relativePath))
  );
}

function toProjectPath(file) {
  return path.relative(cwd, file).split(path.sep).join("/");
}

function isGeneratedOrVendorPath(relativePath) {
  const [first] = relativePath.split("/");
  return generatedDirs.has(first);
}

function shellLine(command, args) {
  return [command, ...args].map(shellQuote).join(" ");
}

function shellQuote(value) {
  if (/^[A-Za-z0-9_./:=@-]+$/.test(value)) {
    return value;
  }

  return `'${value.replaceAll("'", "'\\''")}'`;
}

function truncate(value, maxLength) {
  if (value.length <= maxLength) {
    return value;
  }

  return `${value.slice(0, maxLength)}\n... truncated ...`;
}
