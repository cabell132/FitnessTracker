#!/usr/bin/env node
import { spawnSync } from "node:child_process";
import { existsSync, realpathSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const mode = process.argv[2];
const adapterPath = fileURLToPath(import.meta.url);
const adapterDir = path.dirname(adapterPath);
const projectRoot = canonicalPath(path.resolve(adapterDir, "../.."));
const corePath = path.join(adapterDir, "codex-hook-core.mjs");

let context;

try {
  context = await readHookContext();
} catch (error) {
  console.error(`[coding-taste hook] ${error.message}`);
  process.exitCode = mode?.startsWith("guard-") ? 2 : 1;
}

if (context) {
  process.exitCode = runMode();
}

function runMode() {
  switch (mode) {
    case "guard-bash":
      return guardBash();
    case "guard-write":
      return guardWrite();
    case "file-changed":
      return runFileChanged();
    case "session-idle":
      return runSessionIdle();
    default:
      console.error(`[coding-taste hook] unknown Codex mode: ${mode ?? "(missing)"}`);
      return 1;
  }
}

async function readHookContext() {
  const chunks = [];

  for await (const chunk of process.stdin) {
    chunks.push(Buffer.from(chunk));
  }

  const raw = Buffer.concat(chunks).toString("utf8").trim();

  if (raw.length === 0) {
    throw new Error("Codex hook context was empty");
  }

  try {
    return JSON.parse(raw);
  } catch (error) {
    throw new Error(`could not parse Codex hook context JSON: ${error.message}`);
  }
}

function guardBash() {
  const command = context.tool_input?.command;

  if (typeof command !== "string" || command.trim().length === 0) {
    console.error("[coding-taste hook] blocked Bash call with no inspectable command");
    return 2;
  }

  return relayGuardResult(
    runCore("guard-bash", {
      ...baseContext(),
      tool_args: { command },
    }),
  );
}

function guardWrite() {
  const files = changedProjectFiles();

  if (files.length === 0) {
    console.error("[coding-taste hook] blocked patch with no inspectable file paths");
    return 2;
  }

  for (const file of files) {
    const result = runCore("guard-write", {
      ...baseContext(),
      tool_args: { path: file },
    });

    if (coreStatus(result) !== 0) {
      return relayGuardResult(result);
    }
  }

  return 0;
}

function runFileChanged() {
  const files = changedProjectFiles();

  if (files.length === 0) {
    return 0;
  }

  const failures = [];

  for (const coreMode of ["python-file-changed", "typescript-file-changed"]) {
    const result = runCore(coreMode, {
      ...baseContext(),
      files,
    });

    if (coreStatus(result) !== 0) {
      failures.push(result);
    }
  }

  if (failures.length === 0) {
    return 0;
  }

  console.error("[coding-taste hook] changed-file checks failed after the patch");
  for (const failure of failures) {
    writeCoreOutput(failure);
  }
  return 2;
}

function runSessionIdle() {
  const result = runCore("session-idle", baseContext());

  if (coreStatus(result) === 0) {
    writeJson({});
    return 0;
  }

  writeCoreOutput(result);

  const report = ".taste/agent-hooks/latest.md";
  const reason = `Required coding-taste checks failed. Read ${report} and fix the failures.`;

  if (context.stop_hook_active === true) {
    writeJson({
      systemMessage: `${reason} Codex already continued once, so it is stopping to avoid a hook loop.`,
    });
    return 0;
  }

  writeJson({ decision: "block", reason });
  return 0;
}

function changedProjectFiles() {
  const command = context.tool_input?.command;

  if (typeof command !== "string") {
    return [];
  }

  const sessionCwd =
    typeof context.cwd === "string" ? canonicalPath(context.cwd) : projectRoot;
  const files = new Set();

  for (const patchPath of extractPatchPaths(command)) {
    const absolute = canonicalPath(path.resolve(sessionCwd, patchPath));
    files.add(toProjectPath(absolute));
  }

  return Array.from(files);
}

function extractPatchPaths(command) {
  const prefixes = [
    "*** Add File: ",
    "*** Update File: ",
    "*** Delete File: ",
    "*** Move to: ",
  ];
  const files = [];

  for (const line of command.split(/\r?\n/)) {
    const prefix = prefixes.find((candidate) => line.startsWith(candidate));

    if (!prefix) {
      continue;
    }

    const file = line.slice(prefix.length).trim();
    if (file.length > 0 && file !== "/dev/null") {
      files.push(file);
    }
  }

  return files;
}

function baseContext() {
  return {
    ...context,
    cwd: projectRoot,
  };
}

function runCore(coreMode, payload) {
  return spawnSync(process.execPath, [corePath, coreMode], {
    cwd: projectRoot,
    encoding: "utf8",
    env: {
      ...process.env,
      ...(process.env.CODEX_HOOKS_RUN_TESTS === "1" ? { PI_HOOKS_RUN_TESTS: "1" } : {}),
    },
    input: JSON.stringify(payload),
    maxBuffer: 1024 * 1024 * 8,
  });
}

function relayGuardResult(result) {
  const status = coreStatus(result);

  if (status === 0) {
    return 0;
  }

  writeCoreOutput(result);
  return 2;
}

function coreStatus(result) {
  return result.error ? 127 : (result.status ?? 1);
}

function writeCoreOutput(result) {
  const output = `${result.stdout ?? ""}${result.stderr ?? ""}`.trim();

  if (output.length > 0) {
    console.error(output);
    return;
  }

  if (result.error) {
    console.error(`[coding-taste hook] could not run hook core: ${result.error.message}`);
  }
}

function canonicalPath(file) {
  const absolute = path.resolve(file);
  const missingSegments = [];
  let existingAncestor = absolute;

  while (!existsSync(existingAncestor)) {
    const parent = path.dirname(existingAncestor);

    if (parent === existingAncestor) {
      return absolute;
    }

    missingSegments.unshift(path.basename(existingAncestor));
    existingAncestor = parent;
  }

  return path.join(realpathSync(existingAncestor), ...missingSegments);
}

function toProjectPath(file) {
  return path.relative(projectRoot, file).split(path.sep).join("/") || ".";
}

function writeJson(value) {
  process.stdout.write(`${JSON.stringify(value)}\n`);
}
