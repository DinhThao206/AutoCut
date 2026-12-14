package com.autocut.entity;

import jakarta.persistence.*;
import java.time.Instant;

@Entity
@Table(name = "video_highlights", indexes = {
    @Index(name = "idx_video_highlights_video_id", columnList = "video_id, score")
})
public class VideoHighlightEntity {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "video_id", nullable = false)
    private Long videoId;

    @Column(name = "title", nullable = false, length = 255)
    private String title;

    @Column(name = "reason", columnDefinition = "TEXT")
    private String reason;

    @Column(name = "score", nullable = false)
    private Integer score = 50;

    @Column(name = "start_id", length = 32)
    private String startId;

    @Column(name = "end_id", length = 32)
    private String endId;

    @Column(name = "start_sec", nullable = false)
    private Double startSec;

    @Column(name = "end_sec", nullable = false)
    private Double endSec;

    @Column(name = "source", nullable = false, length = 16)
    private String source = "AI";

    @Column(name = "selected", nullable = false)
    private Boolean selected = true;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt = Instant.now();

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt = Instant.now();

    public VideoHighlightEntity() {
    }

    public VideoHighlightEntity(
            Long videoId,
            String title,
            String reason,
            Integer score,
            String startId,
            String endId,
            Double startSec,
            Double endSec,
            String source,
            Boolean selected) {
        this.videoId = videoId;
        this.title = title;
        this.reason = reason;
        this.score = score != null ? score : 50;
        this.startId = startId;
        this.endId = endId;
        this.startSec = startSec;
        this.endSec = endSec;
        this.source = source != null ? source : "AI";
        this.selected = selected != null ? selected : true;
    }

    @PreUpdate
    public void preUpdate() {
        this.updatedAt = Instant.now();
    }

    public Long getId() { return id; }
    public void setId(Long id) { this.id = id; }

    public Long getVideoId() { return videoId; }
    public void setVideoId(Long videoId) { this.videoId = videoId; }

    public String getTitle() { return title; }
    public void setTitle(String title) { this.title = title; }

    public String getReason() { return reason; }
    public void setReason(String reason) { this.reason = reason; }

    public Integer getScore() { return score; }
    public void setScore(Integer score) { this.score = score; }

    public String getStartId() { return startId; }
    public void setStartId(String startId) { this.startId = startId; }

    public String getEndId() { return endId; }
    public void setEndId(String endId) { this.endId = endId; }

    public Double getStartSec() { return startSec; }
    public void setStartSec(Double startSec) { this.startSec = startSec; }

    public Double getEndSec() { return endSec; }
    public void setEndSec(Double endSec) { this.endSec = endSec; }

    public String getSource() { return source; }
    public void setSource(String source) { this.source = source; }

    public Boolean getSelected() { return selected; }
    public void setSelected(Boolean selected) { this.selected = selected; }

    public Instant getCreatedAt() { return createdAt; }
    public void setCreatedAt(Instant createdAt) { this.createdAt = createdAt; }

    public Instant getUpdatedAt() { return updatedAt; }
    public void setUpdatedAt(Instant updatedAt) { this.updatedAt = updatedAt; }
}
