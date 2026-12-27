// Kept in its own module so the static Worker bundling syntax is only parsed
// by webpack's build (and lazily loaded at runtime), never by Jest.
export function createOcrWorker() {
  return new Worker(new URL("./workers/ocrWorker.js", import.meta.url));
}
