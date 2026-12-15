"use client";

import React from "react";
import { VideoHighlight } from "@/types";
import { formatTime } from "@/lib/utils";
import { getSelectedHighlights, computeHighlightTotalDuration } from "@/lib/highlightUtils";
import { Sparkles, Play, Trash2, Film, Loader2, X, CheckSquare, Square } from "lucide-react";

interface HighlightPanelProps {
  isOpen: boolean;
  videoId?: number;
  highlights: VideoHighlight[];
  isGenerating: boolean;
  isExporting: boolean;
  onClose: () => void;
  onGenerate: () => void;
  onToggleSelected: (highlightId: number, nextSelected: boolean) => void;
  onDelete: (highlightId: number) => void;
  onSeek: (timeSec: number) => void;
  onExportReel: () => void;
}

export const HighlightPanel: React.FC<HighlightPanelProps> = ({
  isOpen,
  videoId,
  highlights,
  isGenerating,
  isExporting,
  onClose,
  onGenerate,
  onToggleSelected,
  onDelete,
  onSeek,
  onExportReel,
}) => {
  if (!isOpen) return null;

  const selectedItems = getSelectedHighlights(highlights);
  const totalSelectedSec = computeHighlightTotalDuration(selectedItems);

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-xs">
      <div className="w-full max-w-md bg-white dark:bg-slate-900 h-full shadow-2xl border-l border-slate-200 dark:border-slate-800 flex flex-col">
        <div className="p-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="p-2 rounded-xl bg-amber-100 dark:bg-amber-900/40 text-amber-600 dark:text-amber-400">
              <Sparkles className="w-4 h-4" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-slate-900 dark:text-white">AI Highlight Reel</h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Tự động lọc đoạn đắt giá & ghép video tóm tắt
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer"
            title="Đóng bảng Highlight"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-3 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between gap-2 bg-slate-50/70 dark:bg-slate-900/60">
          <button
            type="button"
            onClick={onGenerate}
            disabled={!videoId || isGenerating || isExporting}
            className="flex-1 px-3 py-2 rounded-xl text-xs font-semibold bg-amber-500 hover:bg-amber-600 disabled:opacity-50 text-white flex items-center justify-center gap-1.5 shadow-xs transition cursor-pointer disabled:cursor-not-allowed"
          >
            {isGenerating ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
            <span>{isGenerating ? "Đang phân tích Highlight..." : "Tạo Highlight AI"}</span>
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-3 space-y-2.5">
          {!videoId ? (
            <div className="text-center py-10 px-4 text-xs text-slate-500 dark:text-slate-400">
              Video hiện tại chưa được lưu lên máy chủ (chưa có <code className="font-mono">videoId</code>). Hãy tải video hoặc lưu dự án trước khi tạo Highlight AI.
            </div>
          ) : highlights.length === 0 ? (
            <div className="text-center py-10 px-4 text-xs text-slate-500 dark:text-slate-400">
              Chưa có đoạn Highlight nào. Nhấn <strong>Tạo Highlight AI</strong> để hệ thống gợi ý các khoảnh khắc nổi bật nhất.
            </div>
          ) : (
            highlights.map((hl) => {
              const dur = Math.max(0, hl.endSec - hl.startSec);
              return (
                <div
                  key={hl.id}
                  className={`p-3 rounded-xl border transition ${
                    hl.selected
                      ? "border-amber-300 bg-amber-50/60 dark:border-amber-700/70 dark:bg-amber-950/20"
                      : "border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900/40 opacity-75"
                  }`}
                >
                  <div className="flex items-start gap-2">
                    <button
                      type="button"
                      onClick={() => onToggleSelected(hl.id, !hl.selected)}
                      className="mt-0.5 text-amber-600 dark:text-amber-400 cursor-pointer shrink-0"
                      title={hl.selected ? "Bỏ chọn đoạn này" : "Chọn đoạn này để ghép"}
                    >
                      {hl.selected ? <CheckSquare className="w-4 h-4" /> : <Square className="w-4 h-4 text-slate-400" />}
                    </button>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-bold text-slate-900 dark:text-white truncate">
                          {hl.title}
                        </span>
                        <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-amber-100 dark:bg-amber-900/50 text-amber-800 dark:text-amber-300 shrink-0">
                          {hl.score}đ
                        </span>
                      </div>
                      <div className="text-[11px] font-mono text-slate-500 dark:text-slate-400 mt-0.5">
                        {formatTime(hl.startSec)} ➔ {formatTime(hl.endSec)} ({dur.toFixed(1)}s)
                      </div>
                      {hl.reason && (
                        <p className="text-[11px] text-slate-600 dark:text-slate-300 mt-1 leading-relaxed">
                          {hl.reason}
                        </p>
                      )}
                      <div className="flex items-center gap-2 mt-2">
                        <button
                          type="button"
                          onClick={() => onSeek(hl.startSec)}
                          className="px-2 py-1 rounded-lg text-[11px] font-medium bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 flex items-center gap-1 cursor-pointer"
                        >
                          <Play className="w-3 h-3" />
                          <span>Nghe thử</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => onDelete(hl.id)}
                          className="px-2 py-1 rounded-lg text-[11px] font-medium text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/30 flex items-center gap-1 cursor-pointer ml-auto"
                        >
                          <Trash2 className="w-3 h-3" />
                          <span>Xóa</span>
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>

        <div className="p-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/80 space-y-2">
          <div className="flex items-center justify-between text-xs text-slate-600 dark:text-slate-300">
            <span>Đã chọn: <strong>{selectedItems.length}</strong> đoạn</span>
            <span>Tổng thời lượng: <strong>{formatTime(totalSelectedSec)}</strong></span>
          </div>
          <button
            type="button"
            onClick={onExportReel}
            disabled={!videoId || selectedItems.length === 0 || isExporting || isGenerating}
            className="w-full py-2.5 px-4 rounded-xl text-xs font-bold bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white flex items-center justify-center gap-2 shadow-sm transition cursor-pointer disabled:cursor-not-allowed"
          >
            {isExporting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Film className="w-4 h-4" />}
            <span>{isExporting ? "Đang ghép Highlight Reel..." : "Xuất Highlight Reel"}</span>
          </button>
        </div>
      </div>
    </div>
  );
};
