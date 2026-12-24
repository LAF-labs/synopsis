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
  await expect(page.getByRole("heading", { name: "지난 기록" })).toBeVisible();
}

async function uploadTalk(page: Page) {
  await page.getByRole("link", { name: /^진료/ }).click();
  await page.getByLabel("녹음 파일 올리기").check();
  await page.getByLabel("파일 고르기").setInputFiles(SOUND);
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
  await expect(page.getByText("아직 기록이 없습니다.")).toBeVisible();
});

test("record a talk, see it written down, trace a line back @phone", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: /^회의/ }).click();
  await page.getByRole("button", { name: "녹음 시작" }).click();
  await expect(page.getByText("녹음한다고 알린 뒤")).toBeVisible(); // consent comes first
  await page.getByText("참석한 사람 모두에게").click();
  await page.getByRole("button", { name: "녹음 시작" }).click();
  await expect(page.getByText("녹음 중", { exact: true })).toBeVisible();
  await expect(page.locator(".talk .line").first()).toBeVisible({ timeout: 15_000 });

  await page.getByLabel("질문").fill("언제 출시하나요?"); // asking works while the talk goes on
  await page.getByRole("button", { name: "묻기" }).click();
  await expect(page.locator(".answer")).toContainText("1월 12일에 출시하기로 함");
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
  await page.getByRole("link", { name: /^회의/ }).click();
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
  await page.getByRole("link", { name: /^회의/ }).click();
  await page.getByRole("button", { name: "소리 확인" }).click();
  await expect(page.getByText("말소리가 주변 소리에 묻혀 잘못 받아쓸 수 있습니다.")).toBeVisible({ timeout: 10_000 });
  await page.getByText("참석한 사람 모두에게").click();
  await page.getByRole("button", { name: "녹음 시작" }).click();
  await expect(page.getByText("말소리가 주변 소리에 묻혀 잘못 받아쓸 수 있습니다.")).toBeVisible({ timeout: 10_000 });
  await page.getByRole("button", { name: "녹음 끝내기" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "녹음 끝내기" }).click();
  await expect(page.getByText("말소리가 주변 소리에 묻혀 잘못 받아쓴 말이 많을 수 있습니다.")).toBeVisible({ timeout: 20_000 });
});

test("a lost connection loses no sound", async ({ page }) => {
  let cut = false;
  let line: { close: () => Promise<void> } | undefined;
  await page.routeWebSocket(/\/live$/, (here) => {
    if (cut) return void here.close();
    here.connectToServer();
    line = here;
  });
  await signIn(page);
  await page.getByRole("link", { name: /^회의/ }).click();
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

  // Not the line whose numbers are in doubt, which has a second button of that name
  const id = await page.locator(".line").filter({ hasText: "박의사", hasNotText: "만 구천" }).first().getAttribute("id");
  const first = page.locator(`#${id}`);
  await first.locator(".words").hover();
  await first.getByRole("button", { name: "고치기" }).click();
  await page.getByLabel("받아쓴 말").last().fill("안녕하세요 어디가 불편하세요");
  await page.keyboard.press("Enter");
  await expect(first).toContainText("어디가 불편하세요");
  await expect(page.getByText("원문을 고쳤습니다.")).toBeVisible();

  if (phone) await page.getByRole("tab", { name: "정리" }).click();
  const box = page.locator(".item input[type=checkbox]").first();
  await box.click();
  await expect(box).toBeChecked();
  await page.locator(".item").nth(1).getByRole("button", { name: "고치기" }).click();
  await page.getByLabel("내용").fill("열흘 전부터 어지러움");
  await page.getByRole("button", { name: "저장", exact: true }).click();
  await expect(page.locator(".item").nth(1)).toContainText("열흘 전부터 어지러움");
  await expect(page.locator(".item input[type=checkbox]").nth(1)).toBeChecked();

  await page.getByLabel("질문").fill("언제 출시하나요?");
  await page.getByRole("button", { name: "묻기" }).click();
  await expect(page.locator(".answer")).toContainText("1월 12일에 출시하기로 함");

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
  await expect(page.locator(".passage").first()).toContainText("출시일");
  await page.getByLabel("요점만").check();
  await expect(page.locator(".line")).toHaveCount(0);
  await page.locator(".passage li button").first().click(); // a point leads back to what was said
  await expect(page.locator(".line.lit")).toHaveCount(1);
  if (phone) await page.getByRole("tab", { name: "정리" }).click();

  // What goes to the other side is written from checked lines only.
  const boxes = page.locator(".item input[type=checkbox]");
  for (const box of await boxes.all())
    if (await box.isChecked()) {
      await box.click();
      await expect(box).not.toBeChecked();
    }
  await page.getByRole("button", { name: "문서 만들기" }).click();
  await page.getByLabel(/상대에게 줄 안내문/).check();
  await expect(page.getByRole("dialog").getByRole("button", { name: "만들기" })).toBeDisabled();
  await page.keyboard.press("Escape");
  await boxes.first().click();
  await expect(boxes.first()).toBeChecked();
  await page.getByRole("button", { name: "문서 만들기" }).click();
  await page.getByLabel(/상대에게 줄 안내문/).check();
  await page.getByRole("dialog").getByRole("button", { name: "만들기" }).click();
  await expect(page.locator(".papers button[aria-pressed=true]")).toContainText("상대에게 줄 안내문");
  await expect(page.locator(".item").first()).toBeVisible({ timeout: 20_000 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("a paper tells beforehand what the talk is about @phone", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: /^회의/ }).click();
  await page.getByText("제목, 폴더, 외국어").click();
  const box = page.getByLabel("미리 알려 줄 것", { exact: true });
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
  await expect(page.getByText("읽고 있습니다")).toBeVisible();
  await expect(page.getByRole("button", { name: "녹음 시작" })).toBeEnabled();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: `test-results/paper-${test.info().project.name}.png`, fullPage: true });
});

test("a talk in two languages", async ({ page }) => {
  await signIn(page);
  await page.getByRole("link", { name: /^면담/ }).click();
  await page.getByLabel("녹음 파일 올리기").check();
  await page.getByLabel("파일 고르기").setInputFiles(SOUND);
  await page.getByText("참석한 사람 모두에게").click();
  await page.getByText("(선택)").click();
  await page.getByLabel("외국어로 말하는 사람").selectOption("en");
  await page.getByRole("button", { name: "올리고 받아쓰기" }).click();
  await expect(page.locator(".line .translated").first()).toContainText("translation", { timeout: 30_000 });
});

test("a folder gathers talks and answers across them", async ({ page }) => {
  await signIn(page);
  await page.getByRole("button", { name: "새 폴더" }).click();
  await page.getByLabel("이름").fill("1월 출시");
  await page.getByLabel(/무엇에 대한/).fill("출시일은 1월 12일");
  await page.getByRole("button", { name: "만들기" }).click();
  await expect(page.getByRole("heading", { name: "1월 출시" })).toBeVisible();
  await expect(page.getByText("이 폴더는 비어 있습니다.")).toBeVisible();
  await page.getByRole("link", { name: "모든 기록" }).click();
  await page.locator("a.entry", { hasText: "면담" }).first().click();
  await page.getByRole("button", { name: "더 보기" }).click();
  await page.getByRole("button", { name: /폴더/ }).click();
  await page.getByLabel("1월 출시").click();
  await expect(page.getByLabel("1월 출시")).toBeChecked();
  await page.keyboard.press("Escape");
  await page.locator(".tag", { hasText: "1월 출시" }).click();
  await expect(page.locator("a.entry")).toHaveCount(1);

  await page.getByRole("link", { name: "이 폴더에 묻기" }).click();
  await page.getByLabel("질문").fill("출시일을 언제로 정했나요?");
  await page.getByRole("button", { name: "묻기" }).click();
  await expect(page.locator(".claim")).toContainText("1월 12일에 출시하기로 함");
  await page.locator(".claim a").first().click();
  await expect(page.locator(".line.lit")).toHaveCount(1);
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
  await expect(other.getByText("아직 기록이 없습니다.")).toBeVisible();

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
  await expect(page.getByRole("button", { name: `${layout} 고치기` })).toBeVisible();
  await page.getByRole("button", { name: "프로그램 추가" }).click();
  await page.getByLabel("이름", { exact: true }).fill(program);
  await page.getByRole("button", { name: "열쇠 만들기" }).click();
  const key = (await page.locator(".secret").textContent()) ?? "";
  await page.getByRole("button", { name: "옮겨 적었습니다" }).click();
  await expect(page.getByText(`${program}, 아직 온 적 없음`)).toBeVisible();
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
  await page.getByLabel(program).check();
  await page.getByLabel("그 프로그램에서 쓰는 번호").fill("A-17");
  await page.getByRole("button", { name: "보내기", exact: true }).click();
  await expect(page.getByText("보냈습니다. 그 프로그램이 곧 가져갑니다")).toBeVisible();
  const headers = { Authorization: `Bearer ${key}` };
  const { waiting } = await (await request.get("/api/out", { headers })).json();
  expect(waiting[0].reference).toBe("A-17");
  const got = await (await request.get(`/api/out/${waiting[0].id}`, { headers })).json();
  expect(got.sections[0].lines.length).toBeGreaterThan(0);
  expect(got.utterances).toEqual([]);
  await move();
  await page.getByLabel(program).check();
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
  await expect(page.getByRole("heading", { name: "심리 상담" })).toBeVisible();
  await page.getByRole("link", { name: "기록", exact: true }).click();
  await expect(page.getByRole("link", { name: /^심리 상담/ })).toBeVisible();

  await page.getByRole("link", { name: "낱말" }).click();
  await page.getByLabel("바른 말").fill("암로디핀");
  await page.getByLabel(/잘못 들리는 말/).fill("압로디핀");
  await page.getByRole("button", { name: "더하기" }).click();
  await expect(page.getByText("← 압로디핀")).toBeVisible();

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
