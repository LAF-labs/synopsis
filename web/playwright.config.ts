import { defineConfig, devices } from "@playwright/test";

const port = 8899;

export default defineConfig({
  testDir: "tests",
  timeout: 60_000,
  workers: 1, // one server, one story
  reporter: "list",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    actionTimeout: 10_000,
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    permissions: ["microphone", "clipboard-read", "clipboard-write"],
    screenshot: "only-on-failure",
    launchOptions: {
      executablePath: process.env.CHROMIUM,
      args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"],
    },
  },
  projects: [
    { name: "desktop", use: { viewport: { width: 1440, height: 900 } } },
    { name: "phone", use: { ...devices["Pixel 7"] }, grep: /@phone/, dependencies: ["desktop"] },
  ],
  webServer: {
    command: `${process.env.PYTHON ?? "../.venv/bin/python"} ../tests/serve_fake.py ${port}`,
    url: `http://127.0.0.1:${port}/api/start`,
    env: { SYNOPSIS_WEB_DIR: "dist" },
  },
});
