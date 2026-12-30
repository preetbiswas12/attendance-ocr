// Browser OCR pipeline:
//   1. POST /detect-lines — lightweight OpenCV text-line detector on the server
//   2. crop each line box in a <canvas>
//   3. send each crop to the TrOCR Web Worker (Transformers.js, q8 ONNX)
// The resulting lines are sent with the next API request as the `lines` field.
import axios from "axios";
import API_URL from "./api";

let worker = null;
let requestSeq = 0;
const pending = new Map();

function failPending(err) {
  pending.forEach((entry) => entry.reject(err));
  pending.clear();
}

async function getWorker() {
  if (worker) return worker;
  if (typeof Worker === "undefined") {
    throw new Error(
      "Browser OCR is not supported in this browser. Please use a recent Chrome, Edge, Firefox or Safari."
    );
  }
  const { createOcrWorker } = await import("./ocrWorkerClient");
  worker = createOcrWorker();
  worker.onmessage = (event) => {
    const msg = event.data || {};
    const entry = pending.get(msg.id);
    if (!entry) return;
    if (msg.type === "progress") {
      if (entry.onProgress) entry.onProgress(msg.info || {});
      return;
    }
    pending.delete(msg.id);
    if (msg.type === "result") {
      entry.resolve(msg.text || "");
    } else {
      entry.reject(new Error(msg.message || "OCR failed."));
    }
  };
  worker.onerror = (event) => {
    const message =
      (event && event.message) || "OCR worker failed to start.";
    failPending(new Error(message));
    try {
      worker.terminate();
    } catch (err) {
      // ignore
    }
    worker = null;
  };
  return worker;
}

function recognizeCrop(dataUrl, onProgress) {
  return getWorker().then(
    (w) =>
      new Promise((resolve, reject) => {
        requestSeq += 1;
        const id = requestSeq;
        pending.set(id, { resolve, reject, onProgress });
        w.postMessage({ type: "recognize", id, image: dataUrl });
      })
  );
}

async function loadImageSource(file) {
  if (typeof createImageBitmap === "function") {
    try {
      return await createImageBitmap(file);
    } catch (err) {
      // fall through to <img>
    }
  }
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      resolve(img);
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("Could not read the image."));
    };
    img.src = url;
  });
}

function cropLineToDataUrl(source, box) {
  const sw = source.width || source.naturalWidth;
  const sh = source.height || source.naturalHeight;
  // The backend box already includes padding, so crop it as-is — extra
  // source padding would pull table borders into the crop, and TrOCR reads
  // those as stray "I" / "(" / ")" characters.
  const [bx1, by1, bx2, by2] = box;
  const x1 = Math.max(0, Math.floor(bx1));
  const y1 = Math.max(0, Math.floor(by1));
  const x2 = Math.min(sw, Math.ceil(bx2));
  const y2 = Math.min(sh, Math.ceil(by2));
  const cw = Math.max(1, x2 - x1);
  const ch = Math.max(1, y2 - y1);

  // TrOCR resizes to 384px high; upscale tiny crops so strokes stay legible.
  const scale = ch < 64 ? Math.min(3, Math.ceil(64 / ch)) : 1;
  const scaledW = Math.max(1, Math.round(cw * scale));
  const scaledH = Math.max(1, Math.round(ch * scale));
  // TrOCR is more accurate with a clean white margin around the line.
  const margin = Math.max(8, Math.round(scaledH * 0.15));

  const canvas = document.createElement("canvas");
  canvas.width = scaledW + margin * 2;
  canvas.height = scaledH + margin * 2;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(source, x1, y1, cw, ch, margin, margin, scaledW, scaledH);

  // Convert to grayscale: photos of paper carry a colour tint that makes TrOCR
  // misread handwritten names ("Priya" -> "Prima", "Neha" -> "vteHa").
  try {
    const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height);
    const data = pixels.data;
    for (let i = 0; i < data.length; i += 4) {
      const lum = Math.round(
        0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2]
      );
      data[i] = lum;
      data[i + 1] = lum;
      data[i + 2] = lum;
    }
    ctx.putImageData(pixels, 0, 0);
  } catch (err) {
    // If pixel access is blocked, send the colour crop as a fallback.
  }
  return canvas.toDataURL("image/png");
}

function modelProgressLabel(info) {
  if (!info) return "Loading OCR model (first time only)…";
  if (info.status === "progress" && info.total) {
    const pct = Math.min(99, Math.round((info.loaded / info.total) * 100));
    return `Loading OCR model (first time only)… ${pct}%`;
  }
  if (info.status === "done" || info.status === "ready") {
    return "Loading OCR model (first time only)…";
  }
  return "Loading OCR model (first time only)…";
}

export function isPdfFile(file) {
  if (!file) return false;
  if (file.type === "application/pdf") return true;
  return /\.pdf$/i.test(file.name || "");
}

function dataUrlToFile(dataUrl, filename) {
  const parts = String(dataUrl).split(",");
  const mimeMatch = /data:([^;]+);/.exec(parts[0] || "");
  const mime = mimeMatch ? mimeMatch[1] : "image/png";
  const binStr = atob(parts[1] || "");
  const bytes = new Uint8Array(binStr.length);
  for (let i = 0; i < binStr.length; i += 1) {
    bytes[i] = binStr.charCodeAt(i);
  }
  return new File([bytes], filename, { type: mime });
}

/**
 * Render each page of a PDF via the backend into PNG File objects so the
 * existing browser OCR + signature-detection pipeline can scan every page.
 * @param {File} file PDF file
 * @param {(message: string) => void} [onProgress]
 * @returns {Promise<File[]>}
 */
export async function pdfToPageFiles(file, onProgress) {
  if (typeof onProgress === "function") {
    onProgress("Converting PDF pages to images…");
  }
  const form = new FormData();
  form.append("file", file);
  const res = await axios.post(`${API_URL}/pdf-pages`, form, {
    timeout: 180000,
  });
  if (res.data.status !== "success") {
    throw new Error(res.data.error || "Could not read PDF pages.");
  }
  const pages = res.data.pages || [];
  if (!pages.length) {
    throw new Error("PDF has no pages.");
  }
  return pages.map((p, idx) =>
    dataUrlToFile(p.image, `page-${p.page || idx + 1}.png`)
  );
}

/**
 * Detect lines and read them with browser-side TrOCR.
 * @param {File} file image to scan
 * @param {(message: string) => void} [onProgress]
 * @returns {Promise<Array<{text: string, box: number[], conf: number}>>}
 */
export async function recognizeSheet(file, onProgress) {
  const report = (message) => {
    if (typeof onProgress === "function") onProgress(message);
  };

  report("Detecting text lines…");
  const form = new FormData();
  form.append("file", file);
  const res = await axios.post(`${API_URL}/detect-lines`, form, {
    timeout: 120000,
  });
  if (res.data.status !== "success") {
    throw new Error(res.data.error || "Could not detect text lines.");
  }
  const boxes = res.data.lines || [];
  if (!boxes.length) {
    throw new Error(
      "No text lines detected. Check that the sheet is clear, in focus and written horizontally."
    );
  }

  const source = await loadImageSource(file);
  const results = [];
  let announcedModel = false;
  const onModelProgress = (info) => {
    if (!announcedModel) {
      announcedModel = true;
      report(modelProgressLabel(info));
    }
  };

  try {
    for (let i = 0; i < boxes.length; i += 1) {
      report(`Reading line ${i + 1} of ${boxes.length}…`);
      const dataUrl = cropLineToDataUrl(source, boxes[i].box);
      // eslint-disable-next-line no-await-in-loop
      const text = await recognizeCrop(dataUrl, onModelProgress);
      if (text && text.trim()) {
        results.push({
          text: text.trim(),
          box: boxes[i].box,
          conf: 0.9,
        });
      }
    }
  } finally {
    if (source && typeof source.close === "function") {
      try {
        source.close();
      } catch (err) {
        // ignore
      }
    }
  }
  return results;
}
