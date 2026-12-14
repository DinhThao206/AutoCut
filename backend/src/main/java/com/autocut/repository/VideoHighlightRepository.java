package com.autocut.repository;

import com.autocut.entity.VideoHighlightEntity;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.stereotype.Repository;

import java.util.List;

@Repository
public interface VideoHighlightRepository extends JpaRepository<VideoHighlightEntity, Long> {
    List<VideoHighlightEntity> findByVideoIdOrderByStartSecAsc(Long videoId);
    List<VideoHighlightEntity> findByVideoIdAndSelectedTrueOrderByStartSecAsc(Long videoId);
    void deleteByVideoIdAndSource(Long videoId, String source);
}
