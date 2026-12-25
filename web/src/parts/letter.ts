/** The letter on the key that was pressed, also while the keyboard writes Korean. */
export function letter(e: KeyboardEvent): string {
  const key = e.key.toLowerCase();
  return /^[ㄱ-ㅣ]$|^process$/.test(key) ? e.code.replace(/^Key/, "").toLowerCase() : key;
}
