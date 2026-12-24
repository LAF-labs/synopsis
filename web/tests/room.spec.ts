import { expect, test } from "@playwright/test";
import { Room } from "../src/recorder/room";

const db = (level: number) => 10 ** (level / 20) * 32768;

/** Seconds of a room at `floor`, with words at `voice` in three of four half seconds, both in dB. */
function sound(seconds: number, floor: number, voice?: number): Int16Array {
  return Int16Array.from({ length: seconds * 16000 }, (_, i) => {
    const word = voice !== undefined && Math.floor(i / 8000) % 4 !== 3;
    return Math.sin(i * 0.1) * Math.SQRT2 * Math.hypot(db(floor), word ? db(voice) : 0);
  });
}

function told(...parts: Int16Array[]): boolean[] {
  const room = new Room();
  return parts.map((part) => {
    let noisy = false;
    for (let at = 0; at < part.length; at += 1600) noisy = room.hear(part.subarray(at, at + 1600));
    return noisy;
  });
}

test("a loud room is told from a quiet one, whoever is silent", () => {
  expect(told(sound(20, -50, -20))).toEqual([false]);
  expect(told(sound(20, -34, -20))).toEqual([true]);
  expect(told(sound(20, -58, -44))).toEqual([true]); // a far microphone
  expect(told(sound(20, -24, -21))).toEqual([true]); // hardly a voice to be made out
  expect(told(sound(20, -38))).toEqual([false]); // nobody has spoken yet
  expect(told(sound(40, -50, -20), sound(60, -50), sound(3, -50, -20))).toEqual([false, false, false]);
  expect(told(sound(40, -34, -20), sound(60, -34), sound(40, -50, -20))).toEqual([true, true, false]);
});
