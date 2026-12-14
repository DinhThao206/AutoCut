package com.autocut.service;

import com.autocut.entity.VideoEntity;
import com.autocut.entity.VideoHighlightEntity;
import com.autocut.repository.VideoHighlightRepository;
import com.autocut.repository.VideoRepository;
import org.junit.jupiter.api.Assertions;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

@SpringBootTest
@Transactional
class VideoHighlightRepositoryTest {

    @Autowired
    private VideoRepository videoRepository;

    @Autowired
    private VideoHighlightRepository videoHighlightRepository;

    @Test
    @DisplayName("Lưu, sắp xếp theo startSec, lọc selected và xóa theo source")
    void crudAndFilterBySelectedAndSource() {
        String hash = "hl_repo_" + System.currentTimeMillis();
        VideoEntity video = new VideoEntity("highlight_demo.mp4", hash, "UPLOADED", 1024L);
        video.setR2Key("sample_videos/" + hash + "_highlight_demo.mp4");
        video = videoRepository.save(video);

        VideoHighlightEntity h2 = new VideoHighlightEntity(
                video.getId(), "Đoạn cuối đắt giá", "Tổng kết", 88, "S0010", "S0012", 45.0, 62.0, "AI", true
        );
        VideoHighlightEntity h1 = new VideoHighlightEntity(
                video.getId(), "Mở đầu cuốn hút", "Hook", 95, "S0001", "S0003", 5.0, 20.0, "AI", false
        );
        VideoHighlightEntity hUser = new VideoHighlightEntity(
                video.getId(), "Đoạn tự chọn", "Ghi chú riêng", 100, "S0004", "S0006", 22.0, 35.0, "USER", true
        );

        videoHighlightRepository.saveAll(List.of(h2, h1, hUser));

        List<VideoHighlightEntity> allOrdered = videoHighlightRepository.findByVideoIdOrderByStartSecAsc(video.getId());
        Assertions.assertEquals(3, allOrdered.size());
        Assertions.assertEquals(5.0, allOrdered.get(0).getStartSec());
        Assertions.assertEquals(22.0, allOrdered.get(1).getStartSec());
        Assertions.assertEquals(45.0, allOrdered.get(2).getStartSec());

        List<VideoHighlightEntity> selectedOnly =
                videoHighlightRepository.findByVideoIdAndSelectedTrueOrderByStartSecAsc(video.getId());
        Assertions.assertEquals(2, selectedOnly.size());
        Assertions.assertEquals("Đoạn tự chọn", selectedOnly.get(0).getTitle());
        Assertions.assertEquals("Đoạn cuối đắt giá", selectedOnly.get(1).getTitle());

        videoHighlightRepository.deleteByVideoIdAndSource(video.getId(), "AI");
        List<VideoHighlightEntity> remaining = videoHighlightRepository.findByVideoIdOrderByStartSecAsc(video.getId());
        Assertions.assertEquals(1, remaining.size());
        Assertions.assertEquals("USER", remaining.get(0).getSource());
    }
}
