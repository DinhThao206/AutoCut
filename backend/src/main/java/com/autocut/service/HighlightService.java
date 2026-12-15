package com.autocut.service;

import com.autocut.entity.TranscriptEntity;
import com.autocut.entity.VideoEntity;
import com.autocut.entity.VideoHighlightEntity;
import com.autocut.repository.TranscriptRepository;
import com.autocut.repository.VideoHighlightRepository;
import com.autocut.repository.VideoRepository;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

@Service
public class HighlightService {

    private static final Logger log = LoggerFactory.getLogger(HighlightService.class);

    private final VideoHighlightRepository videoHighlightRepository;
    private final VideoRepository videoRepository;
    private final TranscriptRepository transcriptRepository;
    private final ConfigService configService;
    private final ObjectMapper objectMapper;

    public HighlightService(
            VideoHighlightRepository videoHighlightRepository,
            VideoRepository videoRepository,
            TranscriptRepository transcriptRepository,
            ConfigService configService,
            ObjectMapper objectMapper) {
        this.videoHighlightRepository = videoHighlightRepository;
        this.videoRepository = videoRepository;
        this.transcriptRepository = transcriptRepository;
        this.configService = configService;
        this.objectMapper = objectMapper;
    }

    public static class HighlightApiException extends RuntimeException {
        private final HttpStatus status;
        private final String code;

        public HighlightApiException(HttpStatus status, String code, String message) {
            super(message);
            this.status = status;
            this.code = code;
        }

        public HttpStatus getStatus() {
            return status;
        }

        public String getCode() {
            return code;
        }
    }

    @Transactional(readOnly = true)
    public List<VideoHighlightEntity> listHighlights(Long videoId) {
        return videoHighlightRepository.findByVideoIdOrderByStartSecAsc(videoId);
    }

    @Transactional
    public List<VideoHighlightEntity> generateHighlights(Long videoId, int maxClips, double targetDuration) {
        VideoEntity video = videoRepository.findById(videoId)
                .orElseThrow(() -> new HighlightApiException(
                        HttpStatus.NOT_FOUND, "VIDEO_NOT_FOUND", "Không tìm thấy video id=" + videoId));

        int safeMaxClips = Math.max(1, Math.min(20, maxClips));
        double safeTargetSec = Math.max(15.0, Math.min(600.0, targetDuration));

        Path tempTranscript = null;
        try {
            Path transcriptPath = resolveTranscriptPath(video);
            if (transcriptPath == null) {
                tempTranscript = writeDbTranscriptToTempFile(video);
                transcriptPath = tempTranscript;
            }
            if (transcriptPath == null) {
                throw new HighlightApiException(
                        HttpStatus.UNPROCESSABLE_ENTITY,
                        "TRANSCRIPT_NOT_READY",
                        "Video chưa có transcript. Hãy chạy Phân tích AI trước khi tạo Highlight.");
            }

            Path peaksPath = resolvePeaksPath(video);
            List<Map<String, Object>> candidates = invokePythonHighlightCli(
                    transcriptPath, peaksPath, safeMaxClips, safeTargetSec);

            videoHighlightRepository.deleteByVideoIdAndSource(videoId, "AI");

            List<VideoHighlightEntity> toSave = new ArrayList<>();
            for (Map<String, Object> item : candidates) {
                String title = strVal(item.get("title"));
                Double startSec = dblVal(item.get("start_sec"));
                Double endSec = dblVal(item.get("end_sec"));
                if (title.isBlank() || startSec == null || endSec == null || endSec <= startSec || startSec < 0) {
                    continue;
                }
                int score = intVal(item.get("score"), 50);
                score = Math.max(0, Math.min(100, score));
                toSave.add(new VideoHighlightEntity(
                        videoId,
                        title,
                        strVal(item.get("reason")),
                        score,
                        emptyToNull(strVal(item.get("start_id"))),
                        emptyToNull(strVal(item.get("end_id"))),
                        startSec,
                        endSec,
                        "AI",
                        true
                ));
            }

            if (!toSave.isEmpty()) {
                videoHighlightRepository.saveAll(toSave);
            }
            return videoHighlightRepository.findByVideoIdOrderByStartSecAsc(videoId);
        } finally {
            if (tempTranscript != null) {
                try {
                    Files.deleteIfExists(tempTranscript);
                } catch (IOException ignored) {
                }
            }
        }
    }

    @Transactional
    public VideoHighlightEntity createManualHighlight(
            Long videoId,
            String title,
            String reason,
            Double startSec,
            Double endSec,
            String startId,
            String endId) {
        if (!videoRepository.existsById(videoId)) {
            throw new HighlightApiException(HttpStatus.NOT_FOUND, "VIDEO_NOT_FOUND", "Không tìm thấy video id=" + videoId);
        }
        String cleanTitle = title == null ? "" : title.trim();
        if (cleanTitle.isEmpty()) {
            throw new HighlightApiException(
                    HttpStatus.UNPROCESSABLE_ENTITY, "HIGHLIGHT_INVALID_TITLE", "Tiêu đề Highlight không được để trống.");
        }
        validateRange(startSec, endSec);

        VideoHighlightEntity entity = new VideoHighlightEntity(
                videoId,
                cleanTitle,
                reason != null ? reason.trim() : "",
                100,
                emptyToNull(startId),
                emptyToNull(endId),
                startSec,
                endSec,
                "USER",
                true
        );
        return videoHighlightRepository.save(entity);
    }

    @Transactional
    public VideoHighlightEntity updateHighlight(
            Long videoId,
            Long highlightId,
            Boolean selected,
            String title,
            Double startSec,
            Double endSec) {
        VideoHighlightEntity entity = videoHighlightRepository.findById(highlightId)
                .filter(h -> videoId.equals(h.getVideoId()))
                .orElseThrow(() -> new HighlightApiException(
                        HttpStatus.NOT_FOUND, "HIGHLIGHT_NOT_FOUND", "Không tìm thấy Highlight id=" + highlightId));

        if (selected != null) {
            entity.setSelected(selected);
        }
        if (title != null) {
            String cleanTitle = title.trim();
            if (cleanTitle.isEmpty()) {
                throw new HighlightApiException(
                        HttpStatus.UNPROCESSABLE_ENTITY, "HIGHLIGHT_INVALID_TITLE", "Tiêu đề Highlight không được để trống.");
            }
            entity.setTitle(cleanTitle);
        }

        double nextStart = startSec != null ? startSec : entity.getStartSec();
        double nextEnd = endSec != null ? endSec : entity.getEndSec();
        validateRange(nextStart, nextEnd);
        entity.setStartSec(nextStart);
        entity.setEndSec(nextEnd);

        return videoHighlightRepository.save(entity);
    }

    @Transactional
    public void deleteHighlight(Long videoId, Long highlightId) {
        VideoHighlightEntity entity = videoHighlightRepository.findById(highlightId)
                .filter(h -> videoId.equals(h.getVideoId()))
                .orElseThrow(() -> new HighlightApiException(
                        HttpStatus.NOT_FOUND, "HIGHLIGHT_NOT_FOUND", "Không tìm thấy Highlight id=" + highlightId));
        videoHighlightRepository.delete(entity);
    }

    protected List<Map<String, Object>> invokePythonHighlightCli(
            Path transcriptPath, Path peaksPath, int maxClips, double targetDuration) {
        Path outputFile = null;
        try {
            outputFile = Files.createTempFile("autocut_hl_", ".json");
            List<String> cmd = new ArrayList<>();
            cmd.add("python");
            cmd.add("-m");
            cmd.add("backend.ai.cli");
            cmd.add("--highlight-backend");
            cmd.add("--transcript");
            cmd.add(transcriptPath.toAbsolutePath().toString());
            cmd.add("--output");
            cmd.add(outputFile.toAbsolutePath().toString());
            cmd.add("--max-clips");
            cmd.add(String.valueOf(maxClips));
            cmd.add("--target-duration");
            cmd.add(String.valueOf(targetDuration));
            if (peaksPath != null && Files.exists(peaksPath)) {
                cmd.add("--peaks");
                cmd.add(peaksPath.toAbsolutePath().toString());
            }

            ProcessBuilder pb = new ProcessBuilder(cmd);
            pb.directory(resolveProjectRoot().toFile());
            pb.redirectErrorStream(true);
            Process process = pb.start();
            boolean finished = process.waitFor(120, TimeUnit.SECONDS);
            if (!finished) {
                process.destroyForcibly();
                throw new HighlightApiException(
                        HttpStatus.GATEWAY_TIMEOUT, "HIGHLIGHT_AI_TIMEOUT", "Quá thời gian xử lý AI Highlight.");
            }
            if (process.exitValue() != 0 || !Files.exists(outputFile)) {
                throw new HighlightApiException(
                        HttpStatus.INTERNAL_SERVER_ERROR, "HIGHLIGHT_AI_FAILED", "AI Highlight xử lý thất bại.");
            }

            Map<String, Object> parsed = objectMapper.readValue(
                    outputFile.toFile(), new TypeReference<>() {});
            Object rawList = parsed.get("highlights");
            if (rawList instanceof List<?> items) {
                List<Map<String, Object>> result = new ArrayList<>();
                for (Object obj : items) {
                    if (obj instanceof Map<?, ?> m) {
                        Map<String, Object> typed = new LinkedHashMap<>();
                        m.forEach((k, v) -> typed.put(String.valueOf(k), v));
                        result.add(typed);
                    }
                }
                return result;
            }
            return List.of();
        } catch (HighlightApiException ex) {
            throw ex;
        } catch (Exception ex) {
            log.error("Lỗi khi gọi Python Highlight CLI: {}", ex.getMessage());
            throw new HighlightApiException(
                    HttpStatus.INTERNAL_SERVER_ERROR, "HIGHLIGHT_AI_FAILED", "Không thể chạy AI Highlight: " + ex.getMessage());
        } finally {
            if (outputFile != null) {
                try {
                    Files.deleteIfExists(outputFile);
                } catch (IOException ignored) {
                }
            }
        }
    }

    private Path writeDbTranscriptToTempFile(VideoEntity video) {
        List<TranscriptEntity> rows = transcriptRepository.findByVideoIdOrderByStartTimeAsc(video.getId());
        if (rows == null || rows.isEmpty()) {
            return null;
        }
        try {
            List<Map<String, Object>> sentences = new ArrayList<>();
            for (TranscriptEntity row : rows) {
                Map<String, Object> s = new LinkedHashMap<>();
                s.put("id", row.getSentenceId());
                s.put("start", row.getStartTime());
                s.put("end", row.getEndTime());
                s.put("text", row.getText());
                sentences.add(s);
            }
            Map<String, Object> payload = new LinkedHashMap<>();
            payload.put("video", video.getFileName());
            payload.put("duration", video.getDuration() != null ? video.getDuration() : 0.0);
            payload.put("sentences", sentences);

            Path tmp = Files.createTempFile("autocut_tr_", ".json");
            objectMapper.writeValue(tmp.toFile(), payload);
            return tmp;
        } catch (IOException ex) {
            log.warn("Không thể ghi transcript tạm từ DB: {}", ex.getMessage());
            return null;
        }
    }

    private Path resolveTranscriptPath(VideoEntity video) {
        // Ưu tiên kiểm tra DB ở bước writeDbTranscriptToTempFile nếu chưa có file trên đĩa
        Path root = resolveProjectRoot();
        String hash = video.getSha256Hash();
        if (hash != null && !hash.isBlank()) {
            Path cached = root.resolve("cache").resolve(hash + "_transcript.json");
            if (Files.isRegularFile(cached)) {
                return cached;
            }
        }
        String fileName = video.getFileName();
        if (fileName != null && !fileName.isBlank()) {
            String stem = fileName.replaceAll("\\.[^.]+$", "");
            Path byStem = root.resolve("transcripts").resolve(stem + "_transcript.json");
            if (Files.isRegularFile(byStem)) {
                return byStem;
            }
        }
        return null;
    }

    private Path resolvePeaksPath(VideoEntity video) {
        Path root = resolveProjectRoot();
        String hash = video.getSha256Hash();
        if (hash != null && !hash.isBlank()) {
            Path cached = root.resolve("cache").resolve(hash + "_peaks.json");
            if (Files.isRegularFile(cached)) {
                return cached;
            }
        }
        return null;
    }

    private Path resolveProjectRoot() {
        Path cwd = Path.of("").toAbsolutePath().normalize();
        if (Files.isDirectory(cwd.resolve("backend").resolve("ai"))) {
            return cwd;
        }
        Path parent = cwd.getParent();
        if (parent != null && Files.isDirectory(parent.resolve("backend").resolve("ai"))) {
            return parent;
        }
        return cwd;
    }

    private static void validateRange(Double startSec, Double endSec) {
        if (startSec == null || endSec == null || startSec < 0 || endSec <= startSec) {
            throw new HighlightApiException(
                    HttpStatus.UNPROCESSABLE_ENTITY,
                    "HIGHLIGHT_INVALID_RANGE",
                    "Khoảng thời gian Highlight không hợp lệ (endSec phải lớn hơn startSec và >= 0).");
        }
    }

    private static String strVal(Object val) {
        return val != null ? String.valueOf(val).trim() : "";
    }

    private static String emptyToNull(String val) {
        return (val == null || val.isBlank()) ? null : val.trim();
    }

    private static Double dblVal(Object val) {
        if (val instanceof Number n) return n.doubleValue();
        if (val == null) return null;
        try {
            return Double.parseDouble(String.valueOf(val));
        } catch (NumberFormatException e) {
            return null;
        }
    }

    private static int intVal(Object val, int fallback) {
        if (val instanceof Number n) return n.intValue();
        if (val == null) return fallback;
        try {
            return Integer.parseInt(String.valueOf(val));
        } catch (NumberFormatException e) {
            return fallback;
        }
    }
}
