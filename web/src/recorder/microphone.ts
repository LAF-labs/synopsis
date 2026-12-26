import { ApiError } from "../api";

export interface Source {
  onSound: (samples: Int16Array<ArrayBuffer>, peak: number) => void;
  pause(): void;
  resume(): void;
  /** Hands over what is still in the buffer, then lets go of the microphone. */
  stop(): Promise<void>;
  onLost: () => void;
}

export async function microphones(): Promise<MediaDeviceInfo[]> {
  const all = (await navigator.mediaDevices?.enumerateDevices()) ?? [];
  return all.filter((d) => d.kind === "audioinput" && d.deviceId);
}

function explain(error: unknown): ApiError {
  const name = error instanceof DOMException ? error.name : "";
  if (name === "NotAllowedError")
    return new ApiError(0, "마이크를 쓸 수 없습니다. 주소창 옆의 자물쇠를 눌러 마이크를 허용해 주세요.");
  if (name === "NotFoundError" || name === "OverconstrainedError")
    return new ApiError(0, "마이크를 찾을 수 없습니다. 마이크를 연결하고 다시 해 주세요.");
  if (name === "NotReadableError") return new ApiError(0, "다른 프로그램이 마이크를 쓰고 있습니다. 그 프로그램을 끄고 다시 해 주세요.");
  return new ApiError(0, "마이크를 켤 수 없습니다.");
}

/** Opens the microphone, and the sound of a video call as well when asked. */
export async function listen(deviceId: string, withCall: boolean): Promise<Source> {
  if (!navigator.mediaDevices)
    throw new ApiError(0, "이 주소에서는 마이크를 쓸 수 없습니다. https로 시작하는 주소로 접속해 주세요.");
  const streams: MediaStream[] = [];
  const letGo = () => streams.forEach((s) => s.getTracks().forEach((t) => t.stop()));
  try {
    if (withCall) {
      const call = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true });
      streams.push(call);
      if (!call.getAudioTracks().length)
        throw new ApiError(0, "화상회의 소리가 빠졌습니다. 화면을 고를 때 '오디오 공유'를 켜 주세요.");
      call.getVideoTracks().forEach((t) => t.stop());
    }
    streams.push(
      await navigator.mediaDevices.getUserMedia({
        audio: {
          deviceId: deviceId ? { exact: deviceId } : undefined,
          channelCount: 1,
          // Several people sit around one microphone, so the browser must not favour the nearest voice.
          echoCancellation: withCall,
          noiseSuppression: false,
          autoGainControl: true,
        },
      }),
    );
  } catch (e) {
    letGo();
    throw e instanceof ApiError ? e : explain(e);
  }

  let context: AudioContext | undefined;
  try {
    const wanted = new AudioContext({ sampleRate: 16000 });
    context = wanted;
    streams.forEach((s) => wanted.createMediaStreamSource(s));
  } catch {
    void context?.close();
    context = new AudioContext(); // Firefox cannot convert the rate itself: capture.js does
  }
  try {
    await context.audioWorklet.addModule("/capture.js");
    await context.resume();
  } catch (e) {
    letGo();
    void context.close();
    throw explain(e);
  }
  const node = new AudioWorkletNode(context, "capture", { numberOfOutputs: 0 });
  for (const s of streams) context.createMediaStreamSource(new MediaStream(s.getAudioTracks())).connect(node);

  const source: Source = {
    onSound: () => {},
    onLost: () => {},
    pause: () => node.port.postMessage("pause"),
    resume: () => node.port.postMessage("resume"),
    stop: () =>
      new Promise((done) => {
        const end = () => {
          letGo();
          void context.close();
          done();
        };
        const timer = setTimeout(end, 1000);
        const before = node.port.onmessage;
        node.port.onmessage = (e) => {
          if (e.data !== "flushed") return before?.call(node.port, e);
          clearTimeout(timer);
          end();
        };
        node.port.postMessage("flush");
      }),
  };
  node.port.onmessage = (e) => {
    if (e.data !== "flushed") source.onSound(e.data.samples, e.data.peak);
  };
  for (const s of streams) for (const t of s.getAudioTracks()) t.onended = () => source.onLost();
  return source;
}
