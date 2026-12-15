package com.autocut.controller;

import com.autocut.auth.AccessService;
import com.autocut.auth.AuthPrincipal;
import com.autocut.auth.Permission;
import com.autocut.entity.VideoHighlightEntity;
import com.autocut.service.HighlightService;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

@RestController
@RequestMapping("/api/v1/videos/{videoId}/highlights")
public class HighlightController {

    private final AccessService accessService;
    private final HighlightService highlightService;

    public HighlightController(AccessService accessService, HighlightService highlightService) {
        this.accessService = accessService;
        this.highlightService = highlightService;
    }

    @ExceptionHandler(HighlightService.HighlightApiException.class)
    public ResponseEntity<Map<String, String>> handleHighlightError(HighlightService.HighlightApiException ex) {
        return ResponseEntity.status(ex.getStatus()).body(Map.of(
                "error", ex.getCode(),
                "message", ex.getMessage()
        ));
    }

    @GetMapping
    public ResponseEntity<Map<String, Object>> list(
            @AuthenticationPrincipal AuthPrincipal principal,
            @PathVariable("videoId") Long videoId) {
        accessService.require(principal, videoId, Permission.VIEW);
        List<Map<String, Object>> items = highlightService.listHighlights(videoId).stream()
                .map(HighlightController::toDto)
                .toList();
        return ResponseEntity.ok(Map.of("videoId", videoId, "highlights", items));
    }

    @PostMapping("/generate")
    public ResponseEntity<Map<String, Object>> generate(
            @AuthenticationPrincipal AuthPrincipal principal,
            @PathVariable("videoId") Long videoId,
            @RequestBody(required = false) Map<String, Object> body) {
        accessService.require(principal, videoId, Permission.EDIT);
        int maxClips = body != null && body.get("maxClips") instanceof Number n ? n.intValue() : 5;
        double targetDuration = body != null && body.get("targetDurationSec") instanceof Number n ? n.doubleValue() : 90.0;

        List<Map<String, Object>> items = highlightService.generateHighlights(videoId, maxClips, targetDuration).stream()
                .map(HighlightController::toDto)
                .toList();
        return ResponseEntity.ok(Map.of("videoId", videoId, "highlights", items));
    }

    @PostMapping
    public ResponseEntity<Map<String, Object>> create(
            @AuthenticationPrincipal AuthPrincipal principal,
            @PathVariable("videoId") Long videoId,
            @RequestBody Map<String, Object> body) {
        accessService.require(principal, videoId, Permission.EDIT);
        String title = body.get("title") != null ? String.valueOf(body.get("title")) : "";
        String reason = body.get("reason") != null ? String.valueOf(body.get("reason")) : "";
        Double startSec = body.get("startSec") instanceof Number n ? n.doubleValue() : null;
        Double endSec = body.get("endSec") instanceof Number n ? n.doubleValue() : null;
        String startId = body.get("startId") != null ? String.valueOf(body.get("startId")) : null;
        String endId = body.get("endId") != null ? String.valueOf(body.get("endId")) : null;

        VideoHighlightEntity created = highlightService.createManualHighlight(
                videoId, title, reason, startSec, endSec, startId, endId);
        return ResponseEntity.status(HttpStatus.CREATED).body(toDto(created));
    }

    @PatchMapping("/{highlightId}")
    public ResponseEntity<Map<String, Object>> patch(
            @AuthenticationPrincipal AuthPrincipal principal,
            @PathVariable("videoId") Long videoId,
            @PathVariable("highlightId") Long highlightId,
            @RequestBody Map<String, Object> body) {
        accessService.require(principal, videoId, Permission.EDIT);
        Boolean selected = body.get("selected") instanceof Boolean b ? b : null;
        String title = body.get("title") != null ? String.valueOf(body.get("title")) : null;
        Double startSec = body.get("startSec") instanceof Number n ? n.doubleValue() : null;
        Double endSec = body.get("endSec") instanceof Number n ? n.doubleValue() : null;

        VideoHighlightEntity updated = highlightService.updateHighlight(
                videoId, highlightId, selected, title, startSec, endSec);
        return ResponseEntity.ok(toDto(updated));
    }

    @DeleteMapping("/{highlightId}")
    public ResponseEntity<Map<String, Object>> delete(
            @AuthenticationPrincipal AuthPrincipal principal,
            @PathVariable("videoId") Long videoId,
            @PathVariable("highlightId") Long highlightId) {
        accessService.require(principal, videoId, Permission.EDIT);
        highlightService.deleteHighlight(videoId, highlightId);
        return ResponseEntity.ok(Map.of("status", "DELETED", "id", highlightId));
    }

    @PostMapping("/export")
    public ResponseEntity<Map<String, Object>> export(
            @AuthenticationPrincipal AuthPrincipal principal,
            @PathVariable("videoId") Long videoId,
            @RequestBody(required = false) Map<String, Object> body) {
        accessService.require(principal, videoId, Permission.EDIT);
        String outputName = body != null && body.get("outputName") != null
                ? String.valueOf(body.get("outputName"))
                : "highlight_reel.mp4";
        return ResponseEntity.ok(highlightService.exportHighlightReel(videoId, outputName));
    }

    private static Map<String, Object> toDto(VideoHighlightEntity entity) {
        Map<String, Object> map = new LinkedHashMap<>();
        map.put("id", entity.getId());
        map.put("videoId", entity.getVideoId());
        map.put("title", entity.getTitle());
        map.put("reason", entity.getReason() != null ? entity.getReason() : "");
        map.put("score", entity.getScore());
        map.put("startId", entity.getStartId());
        map.put("endId", entity.getEndId());
        map.put("startSec", entity.getStartSec());
        map.put("endSec", entity.getEndSec());
        map.put("source", entity.getSource());
        map.put("selected", entity.getSelected());
        return map;
    }
}
