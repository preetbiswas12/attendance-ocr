/* eslint-disable no-restricted-globals */
// Runs TrOCR (Xenova/trocr-small-handwritten, q8 ONNX) inside a Web Worker so
// the UI stays responsive. The quantized model (~64 MB) is downloaded from
// Hugging Face on first use and cached by the browser afterwards.
import { env, pipeline } from "@huggingface/transformers";

env.allowLocalModels = false;
env.useBrowserCache = true;

const MODEL_ID = "Xenova/trocr-small-handwritten";

let transcriberPromise = null;

function getTranscriber(progress) {
  if (!transcriberPromise) {
    transcriberPromise = pipeline("image-to-text", MODEL_ID, {
      dtype: "q8",
      device: "wasm",
      progress_callback: progress,
    }).catch((err) => {
      transcriberPromise = null;
      throw err;
    });
  }
  return transcriberPromise;
}

self.onmessage = async (event) => {
  const msg = event.data || {};
  if (msg.type !== "recognize") return;
  const { id, image } = msg;

  const sendProgress = (info) => {
    self.postMessage({ type: "progress", id, info });
  };

  try {
    const transcriber = await getTranscriber(sendProgress);
    const output = await transcriber(image, {
      max_new_tokens: 48,
      num_beams: 1,
    });
    const first = Array.isArray(output) ? output[0] : output;
    const text =
      typeof first === "string"
        ? first
        : (first && (first.generated_text || first.text)) || "";
    self.postMessage({ type: "result", id, text: String(text).trim() });
  } catch (err) {
    self.postMessage({
      type: "error",
      id,
      message: (err && err.message) || String(err),
    });
  }
};
