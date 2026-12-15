import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const srcDir = path.resolve(process.cwd(), "src");

test("StudioTimeline.tsx nhận props highlights, vẽ marker vàng và hỗ trợ mở HighlightPanel", () => {
  const timelineSource = fs.readFileSync(path.join(srcDir, "components/StudioTimeline.tsx"), "utf-8");

  assert.match(timelineSource, /highlights\?:\s*VideoHighlight\[\]/, "StudioTimeline phải nhận prop highlights");
  assert.match(timelineSource, /onOpenHighlights\?:\s*\(\)\s*=>\s*void/, "StudioTimeline phải nhận prop onOpenHighlights");
  assert.match(timelineSource, /amber-400/, "StudioTimeline phải vẽ marker màu vàng hổ phách cho highlight");
  assert.match(timelineSource, /onSeek\(hl\.startSec\)/, "Click marker highlight phải seek tới hl.startSec");
});

test("HighlightPanel.tsx có đầy đủ nút Tạo Highlight AI, Nghe thử, Xóa và Xuất Highlight Reel", () => {
  const panelPath = path.join(srcDir, "components/HighlightPanel.tsx");
  assert.equal(fs.existsSync(panelPath), true, "HighlightPanel.tsx phải tồn tại");

  const panelSource = fs.readFileSync(panelPath, "utf-8");
  assert.match(panelSource, /Tạo Highlight AI/);
  assert.match(panelSource, /Xuất Highlight Reel/);
  assert.match(panelSource, /Nghe thử/);
  assert.match(panelSource, /getSelectedHighlights/);
  assert.match(panelSource, /computeHighlightTotalDuration/);
});

test("page.tsx tích hợp state highlights, gọi API highlight và render HighlightPanel", () => {
  const pageSource = fs.readFileSync(path.join(srcDir, "app/page.tsx"), "utf-8");

  assert.match(pageSource, /fetchHighlights/);
  assert.match(pageSource, /generateHighlights/);
  assert.match(pageSource, /updateHighlight/);
  assert.match(pageSource, /deleteHighlight/);
  assert.match(pageSource, /exportHighlightReel/);
  assert.match(pageSource, /<HighlightPanel/);
  assert.match(pageSource, /highlights=\{highlights\}/);
});
