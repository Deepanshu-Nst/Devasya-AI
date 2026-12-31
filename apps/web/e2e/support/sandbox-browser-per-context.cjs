/**
 * SANDBOX ONLY. Loaded with NODE_OPTIONS="--require <this file>" when Chromium can only run
 * with --single-process, which allows one browser context per browser. Every
 * `browser.newContext()` then gets its own browser process (same launch options, same default
 * context options), so multi-user specs run unchanged. Assertions, servers and data are not
 * touched. Never loaded by `make e2e`, CI or a normal machine.
 */
/* eslint-disable @typescript-eslint/no-require-imports, @typescript-eslint/no-this-alias -- a CommonJS --require preload */
"use strict";

const path = require("node:path");

const testPkg = require.resolve("@playwright/test/package.json", { paths: [process.cwd()] });
const pwPkg = require.resolve("playwright/package.json", { paths: [path.dirname(testPkg)] });
const corePkg = require.resolve("playwright-core/package.json", { paths: [path.dirname(pwPkg)] });
const core = require(path.dirname(corePkg));

const BrowserType = Object.getPrototypeOf(core.chromium);
const originalLaunch = BrowserType.launch;

BrowserType.launch = async function launch(options) {
  const browserType = this;
  const browser = await originalLaunch.call(browserType, options);
  // A --single-process browser cannot open a second context, and cannot open a new one after
  // its first context closed. So every context gets a fresh browser, closed with the context.
  browser.newContext = async (contextOptions) => {
    const extra = await originalLaunch.call(browserType, options);
    const context = await extra.newContext(contextOptions);
    context.on("close", () => {
      extra.close().catch(() => {});
    });
    return context;
  };
  return browser;
};
