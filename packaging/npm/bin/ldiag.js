#!/usr/bin/env node
"use strict";

const { spawnSync } = require("child_process");
const path = require("path");

const root = path.resolve(__dirname, "..");
const env = Object.assign({}, process.env, {
  PYTHONPATH: process.env.PYTHONPATH ? `${root}:${process.env.PYTHONPATH}` : root,
});

const res = spawnSync("python3", ["-m", "ldiag", ...process.argv.slice(2)], {
  stdio: "inherit",
  env,
});

if (res.error) {
  console.error(`ldiag requires python3 (3.10+): ${res.error.message}`);
  process.exit(1);
}
process.exit(res.status === null ? 1 : res.status);
