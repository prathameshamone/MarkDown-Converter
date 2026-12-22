// Token counting with the o200k_base encoding (GPT-4o family). Other models' tokenizers
// differ a little, but this is a good, consistent yardstick for "how much did we save".
import { Tiktoken } from "js-tiktoken/lite";
import o200k_base from "js-tiktoken/ranks/o200k_base";

let enc;
const EXACT_LIMIT = 600_000; // characters; beyond this we estimate to keep the UI responsive

export function countTokens(text) {
  if (!text) return 0;
  if (text.length > EXACT_LIMIT) return estimateTokens(text.length);
  enc ??= new Tiktoken(o200k_base);
  return enc.encode(text).length;
}

export const estimateTokens = (chars) => Math.round(chars / 4);
