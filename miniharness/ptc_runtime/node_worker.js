"use strict";

const vm = require("vm");
const readline = require("readline");

const owners = new Map();

function emit(payload) {
  process.stdout.write("\x1e" + JSON.stringify(payload) + "\n");
}

function contextFor(ownerId) {
  let context = owners.get(ownerId);
  if (context === undefined) {
    context = vm.createContext({
      console: {
        log(...args) {
          process.stdout.write(args.map(String).join(" ") + "\n");
        },
        error(...args) {
          process.stderr.write(args.map(String).join(" ") + "\n");
        },
        warn(...args) {
          process.stderr.write(args.map(String).join(" ") + "\n");
        },
      },
    });
    owners.set(ownerId, context);
  }
  return context;
}

function installBindings(context, spec) {
  for (const namespace of spec || []) {
    const globalName = namespace.global;
    const functions = {};
    for (const member of namespace.functions || []) {
      functions[member] = async function (...args) {
        const payload = args.length === 1 ? args[0] : args;
        emit({ kind: "call", global: globalName, member, args: payload });
        const line = await readLine();
        if (!line) {
          throw new Error("binding channel closed");
        }
        const response = JSON.parse(line);
        if (response.ok) {
          return response.value;
        }
        throw new Error(response.error || "binding rejected");
      };
    }
    context[globalName] = functions;
  }
}

let pendingLine = null;
const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });

function readLine() {
  if (pendingLine !== null) {
    const next = pendingLine;
    pendingLine = null;
    return Promise.resolve(next);
  }
  return new Promise((resolve) => {
    rl.once("line", resolve);
  });
}

async function runProgram(message) {
  const ownerId = message.owner == null ? "" : String(message.owner);
  const context = contextFor(ownerId);
  installBindings(context, message.bindings);
  const source = String(message.program || "");
  emit({ kind: "ready" });
  try {
    const script = `(async () => {\n${source}\n})()`;
    const value = await vm.runInContext(script, context, { filename: "<ptc>" });
    try {
      JSON.stringify(value);
      emit({ kind: "result", ok: true, value });
    } catch (error) {
      emit({ kind: "result", ok: true, invalid: true });
    }
  } catch (error) {
    emit({ kind: "result", ok: false, error: String(error && error.stack ? error.stack : error) });
  }
}

async function main() {
  for (;;) {
    const line = await readLine();
    if (line === undefined || line === null) {
      break;
    }
    if (line === "") {
      continue;
    }
    const message = JSON.parse(line);
    if (message.kind === "release") {
      owners.delete(String(message.owner == null ? "" : message.owner));
      emit({ kind: "released" });
      continue;
    }
    pendingLine = null;
    await runProgram(message);
  }
}

main().catch((error) => {
  emit({ kind: "result", ok: false, error: String(error) });
  process.exit(1);
});
