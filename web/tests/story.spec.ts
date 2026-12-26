import { readFileSync } from "node:fs";
import { type Page, expect, test } from "@playwright/test";

test.describe.configure({ mode: "serial" }); // the first test makes the account the others use

const PASSWORD = "correct horse 7";
const SOUND = new URL("../../examples/clinic.mp3", import.meta.url).pathname;

/** Nothing on any page may ask another host for anything, or break a rule of the security policy. */
test.beforeEach(async ({ page, baseURL }) => {
  const own = new URL(baseURL ?? "").host;
  page.on("request", (r) => {
    const url = new URL(r.url());
    if (!["blob:", "data:"].includes(url.protocol)) expect(url.host).toBe(own);
  });
  page.on("console", (m) => expect(m.text()).not.toContain("Content Security Policy"));
  page.on("pageerror", (e) => {
    throw e;
  });
});

async function signIn(page: Page, login = "boss", password = PASSWORD) {
  await page.goto("/");
  await page.getByLabel("아이디").fill(login);
  await page.getByLabel("비밀번호").fill(password);
  await page.getByRole("button", { name: "로그인" }).click();
  await expect(page.getByRole("heading", { name: "모든 기록" })).toBeVisible();
}

async function prepare(page: Page, form: string) {
  await page.getByRole("link", { name: "새 기록" }).click();
  await page.getByLabel(form, { exact: true }).check();
}

async function uploadTalk(page: Page) {
  await prepare(page, "진료");
  await page.getByLabel("파일 올리기", { exact: true }).check();
  await page.getByLabel("녹음 파일 고르기").setInputFiles(SOUND);
  await page.getByText("참석한 사람 모두에게").click();
  await page.getByRole("button", { name: "올리고 받아쓰기" }).click();
  await expect(page.locator(".item").first()).toBeVisible({ timeout: 30_000 });
}

test("the first visitor sets the place up", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("기관 이름").fill("라프의원");
  await page.getByLabel("이름", { exact: true }).fill("김원장");
  await page.getByLabel("아이디").fill("boss");
  await page.getByLabel("비밀번호", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "관리자 계정 만들기" }).click();
  await expect(page.getByText("기록 없음")).toBeVisible();
});

test("record a talk, see it written down, trace a line back @phone", async ({ page }) => {
  await signIn(page);
  await prepare(page, "회의");
  await page.getByRole("button", { name: "녹음 시작" }).click();
  await expect(page.getByText("녹음한다고 알린 뒤")).toBeVisible(); // consent comes first
  await page.getByText("참석한 사람 모두에게").click();
  await page.getByRole("button", { name: "녹음 시작" }).click();
  await expect(page.getByText("녹음 중", { exact: true })).toBeVisible();
  await expect(page.locator(".talk .line").first()).toBeVisible({ timeout: 15_000 });

  await expect(page.getByRole("tab", { name: "묻기" })).toBeEnabled({ timeout: 15_000 });
  await page.getByRole("tab", { name: "묻기" }).click();
  await page.getByLabel("질문").fill("언제 출시하나요?"); // asking works while the talk goes on
  await page.locator(".ask form").getByRole("button", { name: "묻기" }).click();
  await expect(page.locator(".answer")).toContainText("1월 12일에 출시하기로 함");
  await page.getByRole("tab", { name: "메모" }).click();
  await page.getByLabel("제목").fill("출시 회의");
  await page.keyboard.press("Enter");
  await page.getByLabel("메모", { exact: true }).fill("가격은 다시 확인");
  await page.keyboard.press("Enter");
  await expect(page.locator(".margin-note")).toContainText("가격은 다시 확인");
  await page.getByRole("button", { name: "화면 가리기" }).click();
  await expect(page.getByRole("dialog", { name: "화면을 가렸습니다" })).toBeVisible();
  await page.getByRole("button", { name: "다시 보기" }).click();
  await page.getByRole("button", { name: "잠시 멈춤" }).click();
  const time = await page.getByRole("timer").textContent();
  await page.waitForTimeout(1200);
  expect(await page.getByRole("timer").textContent()).toBe(time);
  await page.getByRole("button", { name: "이어서 녹음" }).click();
  await page.waitForTimeout(6000);
  await page.getByRole("button", { name: "녹음 끝내기" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "녹음 끝내기" }).click();

  const line = page.locator(".item .text").first();
  await expect(line).toBeVisible({ timeout: 20_000 });
  await expect(page.getByLabel("제목")).toHaveValue("출시 회의"); // the name given meanwhile is kept
  await line.click();
  await expect(page.locator(".line.lit")).toHaveCount(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("a microphone that drops out can be picked up again", async ({ page }) => {
  await page.addInitScript(() => {
    const open = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (wish) => {
      const stream = await open(wish);
      Object.assign(window, { unplug: () => stream.getAudioTracks()[0]?.dispatchEvent(new Event("ended")) });
      return stream;
    };
  });
  await signIn(page);
  await prepare(page, "회의");
  await page.getByText("참석한 사람 모두에게").click();
  await page.getByRole("button", { name: "녹음 시작" }).click();
  await expect(page.getByRole("timer")).toHaveText("00:02");
  await page.evaluate("unplug()");
  await expect(page.getByText("마이크가 빠졌습니다.")).toBeVisible();
  await page.getByRole("button", { name: "이어서 녹음" }).click();
  await expect(page.getByRole("timer")).toHaveText("00:05");
  await expect(page.getByText("녹음 중", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "녹음 끝내기" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "녹음 끝내기" }).click();
  await expect(page.locator(".line").first()).toBeVisible({ timeout: 20_000 });
});

test("a loud room is told before and while recording", async ({ page }) => {
  await page.addInitScript(() => {
    // Beeps that come and go, in noise that does not
    navigator.mediaDevices.getUserMedia = async () => {
      const context = new AudioContext();
      const length = context.sampleRate * 2;
      const sound = context.createBuffer(1, length, context.sampleRate);
      const data = sound.getChannelData(0);
      for (let i = 0; i < length; i++) data[i] = (i % context.sampleRate < length / 4 ? Math.sin(i / 20) * 0.2 : 0) + (Math.random() - 0.5) * 0.1;
      const source = new AudioBufferSourceNode(context, { buffer: sound, loop: true });
      const out = context.createMediaStreamDestination();
      source.connect(out);
      source.start();
      return out.stream;
    };
  });
  await signIn(page);
  await prepare(page, "회의");
  await page.getByRole("button", { name: "소리 확인" }).click();
  await expect(page.getByText("주변 소리가 큽니다.")).toBeVisible({ timeout: 10_000 });
  await page.getByText("참석한 사람 모두에게").click();
  await page.getByRole("button", { name: "녹음 시작" }).click();
  await expect(page.getByText("주변 소리가 큽니다.")).toBeVisible({ timeout: 10_000 });
  await page.getByRole("button", { name: "녹음 끝내기" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "녹음 끝내기" }).click();
  await expect(page.getByText("주변 소리가 커서")).toBeVisible({ timeout: 20_000 });
});

test("a lost connection loses no sound", async ({ page }) => {
  let cut = false;
  let line: { close: () => Promise<void> } | undefined;
  await page.routeWebSocket(/\/live/, (here) => {
    if (cut) return void here.close();
    here.connectToServer();
    line = here;
  });
  await signIn(page);
  await prepare(page, "회의");
  await page.getByText("참석한 사람 모두에게").click();
  await page.getByRole("button", { name: "녹음 시작" }).click();
  await expect(page.locator(".talk .line").first()).toBeVisible({ timeout: 15_000 });
  cut = true;
  await line?.close();
  await expect(page.getByText("서버와 연결이 끊겼습니다.")).toBeVisible();
  await page.waitForTimeout(3000);
  cut = false;
  await expect(page.getByText("서버와 연결이 끊겼습니다.")).toBeHidden({ timeout: 12_000 });
  await page.getByRole("button", { name: "녹음 끝내기" }).click();
  const shown = await page.getByRole("timer").textContent();
  await page.getByRole("dialog").getByRole("button", { name: "녹음 끝내기" }).click();
  await expect(page.locator(".item").first()).toBeVisible({ timeout: 20_000 });
  const id = new URL(page.url()).pathname.split("/").pop();
  const record = await (await page.request.get(`/api/records/${id}`)).json();
  const [minutes, seconds] = (shown ?? "").split(":").map(Number);
  expect(record.duration_ms / 1000).toBeGreaterThanOrEqual((minutes ?? 0) * 60 + (seconds ?? 0));
});

/** Starts a recording, and hands over the switch for its connection. */
async function recordOn(page: Page) {
  const net = { cut: false, line: undefined as { close: () => Promise<void> } | undefined, told: [] as string[] };
  await page.routeWebSocket(/\/live/, (here) => {
    if (net.cut) return void here.close();
    const server = here.connectToServer();
    here.onMessage((m) => {
      if (typeof m === "string") net.told.push(m);
      server.send(m);
    });
    net.line = here;
  });
  await signIn(page);
  await prepare(page, "회의");
  await page.getByText("참석한 사람 모두에게").click();
  await page.getByRole("button", { name: "녹음 시작" }).click();
  await expect(page.getByRole("timer")).toHaveText("00:02");
  return net;
}
async function finish(page: Page) {
  await page.getByRole("button", { name: "녹음 끝내기" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "녹음 끝내기" }).click();
  await expect(page.locator(".item").first()).toBeVisible({ timeout: 20_000 });
  const id = new URL(page.url()).pathname.split("/").pop();
  return await (await page.request.get(`/api/records/${id}`)).json();
}
const shown = async (page: Page) => {
  const [minutes, seconds] = ((await page.getByRole("timer").textContent()) ?? "").split(":").map(Number);
  return (minutes ?? 0) * 60 + (seconds ?? 0);
};

test("two windows on one recording lose nothing of either", async ({ page, context }) => {
  const net = await recordOn(page);
  net.cut = true;
  await net.line?.close();
  await page.waitForTimeout(3000); // three seconds that only this window has
  const other = await context.newPage();
  await other.goto(page.url());
  await other.getByRole("button", { name: "이어서 녹음" }).click();
  await expect(other.getByText("녹음 중", { exact: true })).toBeVisible();
  await other.waitForTimeout(5000);
  net.cut = false;
  await expect(page.getByText("다른 창에서 이 녹음을 이어받았습니다.")).toBeVisible({ timeout: 12_000 });
  await expect(page.getByText(/아직 저장하지 못한 소리가 \d+초/)).toBeVisible();
  await expect(other.getByText("녹음 중", { exact: true })).toBeVisible(); // it goes on undisturbed
  const [mine, theirs] = [await shown(page), await shown(other)];
  await page.getByRole("button", { name: "이어서 녹음" }).click();
  await expect(other.getByText("다른 창에서 이 녹음을 이어받았습니다.")).toBeVisible();
  await expect(page.getByText(/아직 저장하지 못한 소리가/)).toBeHidden();
  await expect.poll(() => net.told.at(-1)).toContain("carried");
  const [from, to] = JSON.parse(net.told.at(-1)!).carried; // what may have been heard by both, for the server to compare
  expect((to - from) / 32000).toBeGreaterThan(2);
  expect(from / 32000).toBeGreaterThan(theirs - 2);
  const record = await finish(page);
  expect(record.duration_ms / 1000).toBeGreaterThanOrEqual(mine + theirs - 3); // both have the first two seconds
});

test("a memo that could not be saved stays in its box", async ({ page }) => {
  await recordOn(page);
  await page.getByRole("tab", { name: "메모" }).click();
  const box = page.getByLabel("메모", { exact: true });
  let answer: (() => void) | undefined;
  await page.route("**/notes", async (route) => {
    await new Promise<void>((r) => (answer = r));
    await route.abort();
  });
  await box.fill("혈압약 확인");
  await box.press("Enter");
  await expect(box).toHaveValue("");
  await box.pressSequentially("다음 메모");
  answer?.();
  await expect(page.locator(".toast")).toBeVisible();
  await expect(box).toHaveValue("혈압약 확인 다음 메모");
  await expect(page.locator(".margin-note")).toHaveCount(0);
  await page.unroute("**/notes");
  await box.press("Enter");
  await expect(page.locator(".margin-note")).toHaveText(/혈압약 확인 다음 메모/);
  await expect(box).toHaveValue("");
  await finish(page);
});

test("sound that is carried over outlives a second takeover", async ({ page }) => {
  await signIn(page);
  await page.addInitScript(() => {
    // The server lets this page wait for its answer, then hands the recording to another
    const all: WebSocket[] = [];
    window.WebSocket = class extends EventTarget {
      static OPEN = 1;
      readyState = 1;
      bufferedAmount = 0;
      onmessage?: (e: object) => void;
      onclose?: (e: object) => void;
      constructor() {
        super();
        const n = all.push(this as unknown as WebSocket);
        const end = () => this.onclose?.({ code: 4000, reason: n === 1 ? "0" : "1920000" });
        if (n === 1) setTimeout(() => this.onmessage?.({ data: '{"type":"ready","bytes":0,"captions":true}' }), 50);
        setTimeout(end, n === 1 ? 2500 : 300);
      }
      send() {}
      close() {}
    } as unknown as typeof WebSocket;
  });
  await page.goto("/new");
  await page.getByText("참석한 사람 모두에게").click();
  await page.getByRole("button", { name: "녹음 시작" }).click();
  const left = page.getByText(/아직 저장하지 못한 소리가 [2-9]초/);
  await expect(left).toBeVisible();
  await page.getByRole("button", { name: "이어서 녹음" }).click();
  await expect(left).toBeHidden();
  await expect(left).toBeVisible();
});

test("a recording that another window ends is over here too", async ({ page }) => {
  await recordOn(page);
  const id = new URL(page.url()).pathname.split("/").pop();
  expect((await page.request.post(`/api/records/${id}/finish`, { data: {} })).ok()).toBe(true);
  await expect(page.getByText("다른 창에서 녹음을 끝냈습니다.")).toBeVisible();
  await expect(page.locator(".item").first()).toBeVisible({ timeout: 20_000 });
});

test("signed out while recording, it says so and goes on after signing in", async ({ page, context }) => {
  const net = await recordOn(page);
  net.cut = true;
  await net.line?.close();
  await page.waitForTimeout(2000);
  await context.clearCookies();
  net.cut = false;
  await expect(page.getByText("로그인이 끝났습니다.")).toBeVisible({ timeout: 12_000 });
  await expect(page.getByText(/아직 저장하지 못한 소리가/)).toBeVisible();
  const before = await shown(page);
  await page.getByRole("button", { name: "녹음 끝내기" }).click(); // not signed in yet: nothing may be lost by it
  await page.getByRole("dialog").getByRole("button", { name: "녹음 끝내기" }).click();
  await expect(page.getByText(/아직 저장하지 못한 소리가/)).toBeVisible();
  const other = await context.newPage();
  await signIn(other);
  const record = await finish(page);
  expect(record.duration_ms / 1000).toBeGreaterThanOrEqual(before);
  expect(record.duration_ms / 1000).toBeLessThan(before + 2);
});

test("one microphone, however often it is asked for", async ({ page }) => {
  await page.addInitScript(() => {
    const open = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    const all: MediaStreamTrack[] = [];
    let wait = 0;
    navigator.mediaDevices.getUserMedia = async (wish) => {
      await new Promise((r) => setTimeout(r, wait));
      const stream = await open(wish);
      all.push(...stream.getAudioTracks());
      return stream;
    };
    Object.assign(window, {
      slow: () => (wait = 800),
      unplug: () => all.at(-1)?.dispatchEvent(new Event("ended")),
      live: () => all.filter((t) => t.readyState === "live").length,
    });
  });
  await recordOn(page);
  await page.evaluate("slow(), unplug()");
  await expect(page.getByText("마이크가 빠졌습니다.")).toBeVisible();
  const resume = page.getByRole("button", { name: "이어서 녹음" });
  await resume.evaluate((b: HTMLElement) => (b.click(), b.click()));
  await expect(page.getByText("녹음 중", { exact: true })).toBeVisible();
  await page.waitForTimeout(1000);
  expect(await page.evaluate("live()")).toBe(1);
  // Ended while the microphone is still being opened
  await page.evaluate("unplug()");
  await resume.click();
  await finish(page);
  await page.waitForTimeout(1000);
  expect(await page.evaluate("live()")).toBe(0);
  // Gone from the page before it opens
  await page.goto("/");
  await page.evaluate("slow()");
  await page.getByRole("link", { name: "새 기록" }).click();
  await page.getByRole("button", { name: "소리 확인" }).click();
  await page.goBack();
  await page.waitForTimeout(1500);
  expect(await page.evaluate("live()")).toBe(0);
});

test("three voices become one", async ({ page }) => {
  await signIn(page);
  const made = await page.request.post("/api/records", { data: { template_id: "meeting", speakers: 3, consent: { told: true } } });
  const { id } = await made.json();
  await page.request.post(`/api/records/${id}/upload`, { data: readFileSync(SOUND) });
  await page.goto(`/record/${id}`);
  await expect(page.locator(".item").first()).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "화자 1, 화자 바꾸기" }).first().click();
  await page.getByRole("button", { name: "이름 바꾸기" }).first().click();
  await page.getByLabel("화자 3 합치기").selectOption("1");
  await page.getByLabel("화자 2 합치기").selectOption("0");
  await expect(page.getByLabel("화자 3 합치기")).toHaveValue("1"); // what was chosen still shows
  await page.getByRole("dialog").getByRole("button", { name: "저장" }).click();
  await expect(page.getByText("화자 이름을 바꿨습니다")).toBeVisible();
  const record = await (await page.request.get(`/api/records/${id}`)).json();
  expect(new Set(record.utterances.map((u: { speaker: number }) => u.speaker))).toEqual(new Set([0]));
  expect(record.speakers).toHaveLength(1);
});

test("upload, correct, approve, ask and take out @phone", async ({ page }) => {
  await signIn(page);
  await uploadTalk(page);

  const talk = page.getByRole("tab", { name: "원문" });
  const phone = await talk.isVisible();
  if (phone) await talk.click();
  await page.getByRole("button", { name: "직접 적기" }).click();
  await page.getByLabel("화자 1", { exact: true }).fill("박의사");
  await page.getByLabel("화자 2", { exact: true }).fill("이환자");
  await page.getByRole("dialog").getByRole("button", { name: "저장" }).click();
  await expect(page.locator(".line .who").first()).toContainText("박의사");

  // Not the line whose numbers are in doubt
  const id = await page.locator(".line").filter({ hasText: "박의사", hasNotText: "만 구천" }).first().getAttribute("id");
  const first = page.locator(`#${id}`);
  await first.locator(".words").hover();
  await first.getByRole("button", { name: "고치기" }).click();
  await page.getByLabel("받아쓴 말").last().fill("안녕하세요 어디가 불편하세요");
  await page.keyboard.press("Enter");
  await expect(first).toContainText("어디가 불편하세요");
  await expect(page.getByText("원문을 고치기 전에 쓴 정리입니다")).toBeVisible();

  if (phone) await page.getByRole("tab", { name: "정리" }).click();
  const box = page.locator(".item input[type=checkbox]").first();
  await box.click();
  await expect(box).toBeChecked();
  if (phone) await page.locator(".item .text").nth(1).click(); // the pen comes out with the line
  else await page.locator(".item").nth(1).hover();
  await page.locator(".item").nth(1).getByRole("button", { name: "고치기" }).click();
  await page.getByLabel("내용").fill("열흘 전부터 어지러움");
  await page.getByRole("button", { name: "저장", exact: true }).click();
  await expect(page.locator(".item").nth(1)).toContainText("열흘 전부터 어지러움");
  await expect(page.locator(".item input[type=checkbox]").nth(1)).toBeChecked();

  await page.getByRole(phone ? "tab" : "button", { name: phone ? "묻기" : "이 대화에 묻기" }).click();
  await page.getByLabel("질문").fill("언제 출시하나요?");
  await page.locator(".ask form").getByRole("button", { name: "묻기" }).click();
  await expect(page.locator(".answer")).toContainText("1월 12일에 출시하기로 함");
  if (phone) await page.getByRole("tab", { name: "정리" }).click();
  else await page.getByRole("button", { name: "진료", exact: true }).click();

  await page.getByRole("button", { name: "내보내기" }).click();
  const waiting = page.waitForEvent("download");
  await page.getByLabel("텍스트", { exact: true }).check();
  await page.getByRole("button", { name: "파일로 저장" }).click();
  const text = readFileSync(await (await waiting).path(), "utf8");
  expect(text).toContain("박의사: 안녕하세요 어디가 불편하세요");

  await page.getByRole("button", { name: "더 보기" }).click();
  await page.getByRole("button", { name: "휴지통에 넣기" }).click();
  await page.getByRole("button", { name: "되돌리기" }).click();
  await expect(page.locator(".item").first()).toBeVisible();
});

test("a finished record goes on, and what was corrected stays @phone", async ({ page }) => {
  await signIn(page);
  await uploadTalk(page);
  const id = new URL(page.url()).pathname.split("/").pop();
  const read = async () => (await page.request.get(`/api/records/${id}`)).json();
  await expect.poll(async () => (await read()).status).toBe("ready");
  const before = await read();
  await page.request.patch(`/api/records/${id}/utterances/${before.utterances[0].id}`, {
    data: { text: "고친 첫마디" },
    headers: { origin: new URL(page.url()).origin },
  });
  await page.getByRole("button", { name: "더 보기" }).click();
  await page.getByRole("button", { name: "이어서 녹음하기" }).click();
  const dialog = page.getByRole("dialog", { name: "이어서 녹음하기" });
  await dialog.getByRole("button", { name: "녹음 시작" }).click();
  await expect(dialog.getByText("녹음한다고 알린 뒤")).toBeVisible();
  await dialog.getByText("참석한 사람 모두에게").click();
  await dialog.getByRole("button", { name: "녹음 시작" }).click();
  await expect(page.getByText("녹음 중", { exact: true })).toBeVisible();
  await expect(page.getByText("고친 첫마디")).toBeVisible();
  await expect(page.locator(".talk .line")).not.toHaveCount(before.utterances.length, { timeout: 15_000 });
  await page.getByRole("button", { name: "녹음 끝내기" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "녹음 끝내기" }).click();
  await expect.poll(async () => (await read()).status, { timeout: 30_000 }).toBe("ready");
  const after = await read();
  expect(after.utterances[0].text).toBe("고친 첫마디");
  expect(after.utterances.length).toBeGreaterThan(before.utterances.length);
  expect(after.duration_ms).toBeGreaterThan(before.duration_ms);
  await expect(page.locator(".item").first()).toBeVisible();
});

test("a number that another model heard differently waits for a person @phone", async ({ page }) => {
  await signIn(page);
  await uploadTalk(page);
  const talk = page.getByRole("tab", { name: "원문" });
  if (await talk.isVisible()) await talk.click();
  const line = page.locator(".line", { hasText: "만 구천 원" }).last(); // never the first line, so a jump shows
  await expect(line.locator(".misheard")).toContainText("다시 들으니 숫자가 다릅니다: 19000 또는 18000");
  await line.locator(".words").hover();
  const [min = 0, sec = 0] = (await line.getByTitle("여기부터 듣기").innerText()).split(":").map(Number);
  const start = min * 60 + sec;
  expect(start).toBeGreaterThan(0);
  await line.getByRole("button", { name: "들어 보기" }).click();
  await expect.poll(() => page.evaluate(() => document.querySelector("audio")?.currentTime ?? 0)).toBeGreaterThan(start);
  await line.getByRole("button", { name: "적힌 숫자가 맞음" }).click();
  await expect(line.locator(".misheard")).toHaveCount(0);
});

test("headings, an outline and a second paper from one talk @phone", async ({ page }) => {
  await signIn(page);
  await page.locator("a.entry", { hasText: "진료" }).first().click();
  await expect(page.locator(".item").first()).toBeVisible();
  const talk = page.getByRole("tab", { name: "원문" });
  const phone = await talk.isVisible();
  if (phone) await talk.click();
  await expect(page.locator(".passage-title").first()).toContainText("출시일");
  await page.getByLabel("요점만").check();
  await expect(page.locator(".line")).toHaveCount(0);
  await page.locator(".passage li button").first().click(); // a point leads back to what was said
  await expect(page.locator(".line.lit")).toHaveCount(1);
  if (phone) await page.getByRole("tab", { name: "정리" }).click();

  const another = async () => {
    if (phone) await page.getByRole("button", { name: "더 보기" }).click();
    await page.getByRole("button", { name: "문서 만들기" }).click();
  };
  // What goes to the other side is written from checked lines only.
  const boxes = page.locator(".item input[type=checkbox]");
  for (const box of await boxes.all())
    if (await box.isChecked()) {
      await box.click();
      await expect(box).not.toBeChecked();
    }
  await another();
  await page.getByLabel(/상대에게 줄 안내문/).check();
  await expect(page.getByRole("dialog").getByRole("button", { name: "만들기" })).toBeDisabled();
  await page.keyboard.press("Escape");
  await boxes.first().click();
  await expect(boxes.first()).toBeChecked();
  await another();
  await page.getByLabel(/상대에게 줄 안내문/).check();
  await page.getByRole("dialog").getByRole("button", { name: "만들기" }).click();
  await expect(page.locator(".papers button[aria-pressed=true]")).toContainText("상대에게 줄 안내문");
  await expect(page.locator(".item").first()).toBeVisible({ timeout: 20_000 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("half-written words outlive new headings, and the note prints from any side", async ({ page }) => {
  await signIn(page);
  let headings = false;
  await page.route(/\/api\/records\/\w+$/, async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const answer = await route.fetch();
    const record = await answer.json();
    await route.fulfill({ response: answer, json: headings ? record : { ...record, passages: [] } });
  });
  await page.locator("a.entry", { hasText: "진료" }).first().click();
  const line = page.locator(".line").last();
  await line.hover();
  await line.getByRole("button", { name: "고치기" }).click();
  await page.getByLabel("받아쓴 말").fill("쓰다 만 말");
  headings = true;
  await page.locator(".item input[type=checkbox]").first().click(); // reads the record again
  await expect(page.locator(".passage-title").first()).toBeVisible();
  await expect(page.getByLabel("받아쓴 말")).toHaveValue("쓰다 만 말");

  await page.getByRole("button", { name: "더 보기" }).click();
  await expect(page.locator(".menu")).toBeVisible();
  await page.setViewportSize({ width: 1300, height: 800 });
  await expect(page.locator(".menu")).toHaveCount(0); // or it would hang where its button was

  const id = await page.locator(".line").first().getAttribute("id");
  await page.goto(`${page.url()}#${id}`);
  await page.reload(); // opened at the words, as from a search
  await expect(page.locator(".line.lit")).toHaveCount(1);
  await page.emulateMedia({ media: "print" });
  await page.setViewportSize({ width: 794, height: 1123 });
  await expect(page.locator(".item").first()).toBeVisible();
  await expect(page.locator(".line").first()).toBeHidden();
});

test("a paper tells beforehand what the talk is about @phone", async ({ page }) => {
  await signIn(page);
  await prepare(page, "회의");
  await page.getByText("세부 설정").click();
  const box = page.getByLabel("참고할 내용", { exact: true });
  await box.fill("참석: 김하나");
  const pick = page.getByLabel("파일에서 가져오기");
  await pick.setInputFiles({ name: "안건.txt", mimeType: "text/plain", buffer: Buffer.from("1. 예산\n2. 일정") });
  await expect(box).toHaveValue("참석: 김하나\n1. 예산\n2. 일정");
  await pick.setInputFiles({ name: "사진.png", mimeType: "image/png", buffer: Buffer.from([0x89, 0x50, 0, 0, 0]) });
  await expect(page.getByText("텍스트 파일만 읽을 수 있습니다")).toBeVisible();
  await pick.setInputFiles({ name: "긴 글.txt", mimeType: "text/plain", buffer: Buffer.from("가나다라 ".repeat(2000)) });
  await expect(page.getByText("앞부분만 넣었습니다")).toBeVisible();
  expect((await box.inputValue()).length).toBe(3000);
  // The talk does not wait for a paper
  await box.fill("");
  await page.route("**/api/paper-text", () => {});
  await pick.setInputFiles({ name: "느린 글.txt", mimeType: "text/plain", buffer: Buffer.from("글") });
  await expect(page.getByText("읽는 중")).toBeVisible();
  await expect(page.getByRole("button", { name: "녹음 시작" })).toBeEnabled();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: `test-results/paper-${test.info().project.name}.png`, fullPage: true });
});

test("a talk in two languages", async ({ page }) => {
  await signIn(page);
  await prepare(page, "면담·그 밖");
  await page.getByLabel("파일 올리기", { exact: true }).check();
  await page.getByLabel("녹음 파일 고르기").setInputFiles(SOUND);
  await page.getByText("참석한 사람 모두에게").click();
  await page.getByText("세부 설정").click();
  await page.getByLabel("함께 쓰는 외국어").selectOption("en");
  await page.getByRole("button", { name: "올리고 받아쓰기" }).click();
  await expect(page.locator(".line .translated").first()).toContainText("translation", { timeout: 30_000 });
});

test("a folder gathers talks and answers across them", async ({ page }) => {
  await signIn(page);
  await page.getByRole("button", { name: "새 폴더" }).click();
  await page.getByLabel("이름").fill("1월 출시");
  await page.getByLabel("정리할 때 참고할 내용").fill("출시일은 1월 12일");
  await page.getByRole("button", { name: "만들기" }).click();
  await expect(page.getByRole("heading", { name: "1월 출시" })).toBeVisible();
  await expect(page.getByText("기록 없음")).toBeVisible();
  await page.getByRole("link", { name: "모든 기록" }).click();
  await page.locator("a.entry", { hasText: "면담" }).first().click();
  await page.getByRole("button", { name: "더 보기" }).click();
  await page.getByRole("button", { name: "폴더에 넣기" }).click();
  await page.getByLabel("1월 출시").click();
  await expect(page.getByLabel("1월 출시")).toBeChecked();
  await page.keyboard.press("Escape");
  await page.locator(".tag", { hasText: "1월 출시" }).click();
  await expect(page.locator("a.entry")).toHaveCount(1);

  await page.getByRole("button", { name: "폴더 메뉴" }).click();
  await page.getByRole("link", { name: "이 폴더에 묻기" }).click();
  await page.getByLabel("질문").fill("출시일을 언제로 정했나요?");
  await page.getByRole("button", { name: "묻기" }).click();
  await expect(page.locator(".claim")).toContainText("1월 12일에 출시하기로 함");
  await page.locator(".claim a").first().click();
  await expect(page.locator(".line.lit")).toHaveCount(1);
});

test("a file that arrived is kept even if the answer got lost", async ({ page }) => {
  await signIn(page);
  await prepare(page, "회의");
  await page.route("**/upload", async (route) => {
    await route.fetch({ postData: readFileSync(SOUND) }); // a route is not shown the bytes of a file
    await route.abort();
  });
  await page.getByLabel("파일 올리기", { exact: true }).check();
  await page.getByLabel("녹음 파일 고르기").setInputFiles(SOUND);
  await page.getByText("참석한 사람 모두에게").click();
  await page.getByRole("button", { name: "올리고 받아쓰기" }).click();
  await expect(page.locator(".line").first()).toBeVisible({ timeout: 30_000 });
});

test("removing a folder does not open the next one for changes", async ({ page }) => {
  await signIn(page);
  await page.getByRole("button", { name: "새 폴더" }).click();
  await page.getByLabel("이름").fill("잠깐 쓸 폴더");
  await page.getByRole("button", { name: "만들기" }).click();
  await expect(page.getByRole("heading", { name: "잠깐 쓸 폴더" })).toBeVisible();
  const menu = page.getByRole("button", { name: "폴더 메뉴" });
  await menu.click();
  await menu.focus();
  await page.keyboard.press("ArrowUp"); // from the button up is the last
  await expect(page.locator(".menu button, .menu a").last()).toBeFocused();
  await page.getByRole("button", { name: "폴더 고치기" }).click();
  await page.getByRole("button", { name: "폴더 없애기" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "폴더 없애기" }).click();
  await expect(page.getByText("폴더를 없앴습니다")).toBeVisible();
  await page.getByRole("link", { name: "1월 출시" }).first().click();
  await expect(page.getByRole("heading", { name: "1월 출시" })).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("everything can be found and opened from the keys @phone", async ({ page }) => {
  await signIn(page);
  const drawer = page.getByRole("button", { name: "메뉴 열기" });
  const phone = await drawer.isVisible();
  const open = async () => {
    if (!phone) return page.keyboard.press("Control+k");
    await drawer.click();
    await page.getByRole("button", { name: "찾기" }).click();
  };
  await open();
  const box = page.getByRole("combobox", { name: "찾을 말" });
  await box.fill("없을만한낱말");
  await expect(page.locator(".finder").getByText("기록 없음")).toBeVisible();
  await box.fill("금요일까지");
  await expect(page.locator(".ways mark").first()).toHaveText("금요일까지");
  expect(await page.evaluate(() => document.querySelector(".finder")!.scrollWidth <= innerWidth)).toBe(true);
  // A record can also be found by its note alone, and then it has no spoken line to open at.
  const spoken = await page.locator(".ways [role=option]").evaluateAll((all) => all.findIndex((w) => w.querySelector(".num + mark, .num ~ mark")));
  expect(spoken).toBeGreaterThanOrEqual(0);
  for (let i = 0; i < spoken; i++) await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter"); // to the very words
  await expect(page.locator(".line.lit")).toContainText("금요일까지");
  if (phone) return;

  await page.keyboard.press("j"); // the first line of the note, and its evidence
  await expect(page.locator(".item.lit")).toHaveCount(1);
  const first = await page.locator(".item.lit").getAttribute("id");
  const tick = page.locator(".item.lit input[type=checkbox]");
  const was = await tick.isChecked();
  await page.keyboard.press("x");
  await expect(tick).toBeChecked({ checked: !was });
  await page.keyboard.press("j");
  await expect(page.locator(".item.lit")).not.toHaveAttribute("id", first ?? "");
  await page.locator("body").dispatchEvent("keydown", { key: "ㅏ", code: "KeyK", bubbles: true }); // while the keyboard writes Korean
  await expect(page.locator(".item.lit")).toHaveAttribute("id", first ?? "");

  // What is half written stays while a question is asked, and a line that is not on the screen cannot be signed off
  await page.locator(".item.lit").getByRole("button", { name: "고치기" }).click();
  await page.locator(".item .edit textarea").first().fill("쓰다 만 줄");
  await page.getByRole("button", { name: "이 대화에 묻기" }).click();
  let sent = 0;
  page.on("request", (r) => (sent += r.method() === "PATCH" ? 1 : 0));
  await page.keyboard.press("x");
  await page.getByLabel("질문", { exact: true }).fill("쓰다 만 질문");
  await page.getByRole("button", { name: "이 대화에 묻기" }).click();
  await expect(page.locator(".item .edit textarea").first()).toHaveValue("쓰다 만 줄");
  await expect(page.getByLabel("질문", { exact: true })).toHaveValue("쓰다 만 질문");
  expect(sent).toBe(0);
  await page.locator(".item .edit").getByRole("button", { name: "취소" }).click();
  await page.keyboard.press("?");
  await expect(page.getByRole("dialog", { name: "단축키" })).toBeVisible();
  await page.keyboard.press("Escape");

  await open(); // a question goes to the page that reads every record
  await box.fill("출시일은 언제인가요");
  await expect(page.getByRole("option", { name: /기록에 묻기/ })).toBeVisible();
  await page.getByRole("option", { name: /기록에 묻기/ }).click();
  await expect(page.locator(".claim").first()).toContainText("1월 12일에 출시하기로 함");
  expect(new URL(page.url()).search).toBe("");
  await page.getByLabel("질문", { exact: true }).fill("같은 질문을 폴더에서");
  await page.getByLabel("어디에서").selectOption({ label: "1월 출시" });
  await expect(page.getByLabel("질문", { exact: true })).toHaveValue("같은 질문을 폴더에서"); // and the answers before
  await expect(page.locator(".claim").first()).toBeVisible();

  await open(); // from the page of a folder to all records
  await box.fill("출시일은 언제인가요");
  const asked = page.waitForRequest((r) => r.url().endsWith("/records/ask"));
  await page.getByRole("option", { name: /기록에 묻기/ }).click();
  expect((await asked).postDataJSON().folder_id).toBe("");
  await expect(page.locator(".answer")).toHaveCount(2);
});

test("going back returns to the same place in the list", async ({ page }) => {
  await signIn(page);
  await page.setViewportSize({ width: 1200, height: 260 });
  const last = page.locator("a.entry").last();
  await last.scrollIntoViewIfNeeded();
  const at = await page.evaluate(() => document.querySelector(".body")!.scrollTop);
  expect(at).toBeGreaterThan(100);
  await last.click();
  await expect(page.locator(".record")).toBeVisible();
  await page.goBack();
  await expect.poll(() => page.evaluate(() => document.querySelector(".body")!.scrollTop)).toBe(at);
});

test("a record is thrown away, brought back and destroyed", async ({ page }) => {
  await signIn(page);
  await expect(page.locator("a.entry").first()).toBeVisible();
  const rows = page.locator("a.entry");
  const all = await rows.count();
  const discard = async () => {
    await rows.first().click();
    await page.getByRole("button", { name: "더 보기" }).click();
    await page.getByRole("button", { name: "휴지통에 넣기" }).click();
    await expect(rows).toHaveCount(all - 1);
    await page.goto("/trash");
    await page.locator("button.entry").first().click();
  };
  await discard();
  await page.getByRole("button", { name: "되살리기" }).click();
  await expect(page.getByText("비어 있음")).toBeVisible();
  await page.getByRole("link", { name: "모든 기록" }).click();
  await expect(rows).toHaveCount(all);
  await discard();
  await page.getByRole("button", { name: "완전히 지우기" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "완전히 지우기" }).click();
  await expect(page.getByText("비어 있음")).toBeVisible();
});

/** What docs/DESIGN.md promises, measured. */
test("every page keeps to three sizes of letters and one main button @phone", async ({ page }) => {
  await signIn(page);
  const record = await page.locator("a.entry").first().getAttribute("href");
  for (const path of ["/", "/new", "/ask", "/forms", "/words", "/trash", "/admin", "/admin/keep", "/admin/programs", "/admin/log", "/admin/system", record ?? ""]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    const seen = await page.evaluate(() => {
      const sizes = new Set<string>();
      const weights = new Set<string>();
      for (const el of document.body.querySelectorAll("*")) {
        if (!el.checkVisibility() || ![...el.childNodes].some((n) => n.nodeType === 3 && n.textContent?.trim())) continue;
        const { fontSize, fontWeight } = getComputedStyle(el);
        sizes.add(fontSize);
        weights.add(fontWeight);
      }
      const main = [...document.querySelectorAll(".main-action")].filter((el) => el.checkVisibility()).length;
      return { sizes: [...sizes], weights: [...weights], main, wide: document.documentElement.scrollWidth > innerWidth };
    });
    expect(seen.sizes.every((s) => ["13px", "14px", "16px"].includes(s)), `${path} ${seen.sizes}`).toBe(true);
    expect(seen.weights.every((w) => ["400", "500"].includes(w)), `${path} ${seen.weights}`).toBe(true);
    expect(seen.main, path).toBeLessThanOrEqual(1);
    expect(seen.wide, path).toBe(false);
  }
});

test("a colleague sees only what is shared", async ({ page, browser, baseURL }) => {
  await signIn(page);
  await page.goto("/admin");
  await page.getByRole("button", { name: "사람 추가" }).click();
  await page.getByLabel("이름", { exact: true }).fill("이간호");
  await page.getByLabel("아이디").fill("lee");
  await page.getByRole("dialog").getByRole("button", { name: "추가" }).click();
  const password = (await page.locator(".secret").textContent()) ?? "";

  const other = await (await browser.newContext({ baseURL, locale: "ko-KR" })).newPage();
  await other.goto("/");
  await other.getByLabel("아이디").fill("lee");
  await other.getByLabel("비밀번호").fill(password);
  await other.getByRole("button", { name: "로그인" }).click();
  await other.getByLabel("지금 비밀번호").fill(password);
  await other.getByLabel("새 비밀번호").fill("another horse 8");
  await other.getByRole("button", { name: /바꾸기/ }).click();
  await expect(other.getByText("기록 없음")).toBeVisible();

  await page.goto("/");
  await page.locator("a.entry").first().click();
  await expect(page.locator(".line").first()).toBeVisible();
  const address = page.url();
  await other.goto(address);
  await expect(other.getByText(/없는 기록|볼 수 없/)).toBeVisible();
  await page.getByRole("button", { name: "공유" }).click();
  await page.getByLabel("이간호 권한").selectOption("note");
  await expect(page.getByText("이간호님과 공유했습니다")).toBeVisible();
  await other.reload();
  await expect(other.locator(".item").first()).toBeVisible();
  await expect(other.locator(".line, .player, .passage")).toHaveCount(0); // the note without what was said
  await page.getByLabel("이간호 권한").selectOption("view");
  await expect(async () => {
    await other.reload();
    await expect(other.locator(".line").first()).toBeVisible({ timeout: 2000 });
  }).toPass();
  await expect(other.getByRole("button", { name: "고치기" })).toHaveCount(0);
});

test("a record moves to any other program @phone", async ({ page, request }, { project }) => {
  const program = `전자차트 ${project.name}`;
  const layout = `차트 칸 ${project.name}`;
  await signIn(page);
  await page.goto("/admin");
  await page.getByRole("link", { name: "다른 프로그램" }).click();
  await page.getByRole("button", { name: "모양 추가" }).click();
  await page.getByLabel("이름", { exact: true }).fill(layout);
  await page.getByLabel("모양", { exact: true }).fill("C.C)\n- {증상과 경과}\n\n적은 사람: ");
  await page.getByRole("button", { name: "작성", exact: true }).click();
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/layout-${project.name}.png` });
  await page.getByRole("button", { name: "저장", exact: true }).click();
  await expect(page.getByRole("button", { name: layout })).toBeVisible();
  await page.getByRole("button", { name: "프로그램 추가" }).click();
  await page.getByLabel("이름", { exact: true }).fill(program);
  await page.getByRole("button", { name: "추가", exact: true }).click();
  const key = (await page.locator(".secret").textContent()) ?? "";
  await page.getByRole("button", { name: "닫기" }).click();
  await expect(page.getByRole("button", { name: program })).toBeVisible();
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/admin-${project.name}.png` });

  await page.goto("/");
  await uploadTalk(page);
  const move = async () => {
    await page.getByRole("button", { name: "더 보기" }).click();
    await page.getByRole("button", { name: "다른 프로그램으로 옮기기" }).click();
  };
  await move();
  await page.getByLabel("글의 모양").selectOption(layout);
  const text = page.getByLabel("옮길 글");
  await expect(text).toHaveValue(/^C\.C\)\n- .+[^]*적은 사람: \S+[^]*사람이 아직 확인하지 않았습니다/);
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/paste-${project.name}.png` });
  await text.fill("고친 글");
  await page.getByRole("button", { name: "복사하기" }).click();
  await expect(page.getByText("복사했습니다. 옮길 프로그램")).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("고친 글");

  await move();
  await page.getByText(program, { exact: true }).click();
  await page.getByLabel("받는 쪽 번호").fill("A-17");
  await page.getByRole("button", { name: "보내기", exact: true }).click();
  await expect(page.getByText("보냈습니다. 그 프로그램이 곧 가져갑니다")).toBeVisible();
  const headers = { Authorization: `Bearer ${key}` };
  const { waiting } = await (await request.get("/api/out", { headers })).json();
  expect(waiting[0].reference).toBe("A-17");
  const got = await (await request.get(`/api/out/${waiting[0].id}`, { headers })).json();
  expect(got.sections[0].lines.length).toBeGreaterThan(0);
  expect(got.utterances).toEqual([]);
  await move();
  await page.getByText(program, { exact: true }).click();
  await expect(page.getByRole("button", { name: "보내기 취소" })).toBeVisible();
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/move-${project.name}.png` });
  await page.getByRole("button", { name: "보내기 취소" }).click();
  await expect(page.getByText("보내기를 취소했습니다")).toBeVisible();
  expect(await (await request.get("/api/out", { headers })).json()).toEqual({ waiting: [] });
});

test("forms, words and administration", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: "양식" }).click();
  await page.getByRole("button", { name: "새 양식" }).click();
  await page.getByLabel("이름", { exact: true }).fill("심리 상담");
  await page.getByLabel("1번째 칸 이름").fill("요즘 상태");
  await page.getByRole("button", { name: "저장" }).click();
  await expect(page.locator(".entry", { hasText: "심리 상담" })).toBeVisible();
  await page.getByRole("link", { name: "모든 기록" }).click();
  await prepare(page, "심리 상담");

  await page.getByRole("link", { name: "낱말" }).click();
  await page.getByLabel("바른 말").fill("암로디핀");
  await page.getByLabel(/잘못 들리는 말/).fill("압로디핀");
  await page.getByRole("button", { name: "더하기" }).click();
  await expect(page.locator(".entry", { hasText: "압로디핀" })).toBeVisible();

  await page.getByRole("button", { name: /메뉴$/ }).click();
  await page.getByRole("link", { name: "관리" }).click();
  await page.getByRole("link", { name: "접근 기록" }).click();
  await page.getByRole("button", { name: /흔적/ }).click();
  await expect(page.getByText("모두 온전합니다")).toBeVisible();
  await page.getByRole("link", { name: "보관과 동의" }).click();
  await page.getByLabel("음성 보관").selectOption("30");
  await expect(page.getByText("보관 기간을 줄일까요?")).toBeVisible();
  await page.getByRole("button", { name: "취소" }).click();
  await page.getByRole("link", { name: "상태" }).click();
  await expect(page.getByText("저장 공간")).toBeVisible();
});
