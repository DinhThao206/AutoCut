import test from "node:test";
import assert from "node:assert/strict";
import {
  BACKEND_ORIGIN,
  buildVideoHighlightsUrl,
  generateHighlights,
  updateHighlight,
  exportHighlightReel,
} from "../src/lib/api.ts";
import {
  getSelectedHighlights,
  computeHighlightTotalDuration,
} from "../src/lib/highlightUtils.ts";

test("buildVideoHighlightsUrl tạo đúng endpoint /api/v1/videos/{id}/highlights", () => {
  assert.equal(buildVideoHighlightsUrl(42), `${BACKEND_ORIGIN}/api/v1/videos/42/highlights`);
});

test("generateHighlights gửi POST maxClips/targetDurationSec và parse danh sách", async () => {
  const origFetch = globalThis.fetch;
  let capturedUrl = "";
  let capturedBody = null;
  globalThis.fetch = async (url, init) => {
    capturedUrl = String(url);
    capturedBody = JSON.parse(String(init?.body || "{}"));
    return new Response(
      JSON.stringify({
        videoId: 42,
        highlights: [
          { id: 1, videoId: 42, title: "Hook", reason: "Hay", score: 92, startSec: 5, endSec: 20, source: "AI", selected: true },
        ],
      }),
      { status: 200, headers: { "Content-Type": "application/json" } }
    );
  };

  try {
    const res = await generateHighlights(42, { maxClips: 4, targetDurationSec: 75 });
    assert.equal(capturedUrl, `${BACKEND_ORIGIN}/api/v1/videos/42/highlights/generate`);
    assert.equal(capturedBody.maxClips, 4);
    assert.equal(capturedBody.targetDurationSec, 75);
    assert.equal(res.source, "api");
    assert.equal(res.data?.highlights.length, 1);
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("updateHighlight gửi PATCH tới /{highlightId}", async () => {
  const origFetch = globalThis.fetch;
  let method = "";
  let urlCalled = "";
  globalThis.fetch = async (url, init) => {
    urlCalled = String(url);
    method = String(init?.method || "");
    return new Response(
      JSON.stringify({ id: 10, videoId: 42, title: "Hook", reason: "", score: 90, startSec: 5, endSec: 20, source: "AI", selected: false }),
      { status: 200, headers: { "Content-Type": "application/json" } }
    );
  };

  try {
    const res = await updateHighlight(42, 10, { selected: false });
    assert.equal(method, "PATCH");
    assert.equal(urlCalled, `${BACKEND_ORIGIN}/api/v1/videos/42/highlights/10`);
    assert.equal(res.data?.selected, false);
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("exportHighlightReel trả về thông tin file và giữ thông báo lỗi 400 khi chưa chọn đoạn", async () => {
  const origFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    new Response(
      JSON.stringify({ error: "NO_HIGHLIGHTS_SELECTED", message: "Chưa có đoạn Highlight nào được chọn để xuất." }),
      { status: 400, headers: { "Content-Type": "application/json" } }
    );

  try {
    const errRes = await exportHighlightReel(42, "reel.mp4");
    assert.equal(errRes.status, 400);
    assert.match(String(errRes.error), /Chưa có đoạn Highlight/);
  } finally {
    globalThis.fetch = origFetch;
  }

  globalThis.fetch = async () =>
    new Response(
      JSON.stringify({ status: "EXPORTED", videoId: 42, clipCount: 2, totalDurationSec: 32.5, fileName: "reel.mp4" }),
      { status: 200, headers: { "Content-Type": "application/json" } }
    );

  try {
    const okRes = await exportHighlightReel(42, "reel.mp4");
    assert.equal(okRes.source, "api");
    assert.equal(okRes.data?.clipCount, 2);
    assert.equal(okRes.data?.fileName, "reel.mp4");
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("highlightUtils lọc selected=true, sắp xếp theo startSec và tính tổng thời lượng", () => {
  const items = [
    { id: 2, videoId: 42, title: "Sau", reason: "", score: 80, startSec: 40, endSec: 55, source: "AI", selected: true },
    { id: 3, videoId: 42, title: "Bỏ chọn", reason: "", score: 70, startSec: 20, endSec: 30, source: "AI", selected: false },
    { id: 1, videoId: 42, title: "Đầu", reason: "", score: 95, startSec: 5, endSec: 17.5, source: "USER", selected: true },
  ];

  const selected = getSelectedHighlights(items);
  assert.deepEqual(selected.map((x) => x.id), [1, 2]);
  assert.equal(computeHighlightTotalDuration(selected), 27.5);
});
