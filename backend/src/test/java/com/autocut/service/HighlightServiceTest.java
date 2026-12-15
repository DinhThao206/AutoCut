package com.autocut.service;

import com.autocut.entity.TranscriptEntity;
import com.autocut.entity.VideoEntity;
import com.autocut.entity.VideoHighlightEntity;
import com.autocut.repository.TranscriptRepository;
import com.autocut.repository.VideoHighlightRepository;
import com.autocut.repository.VideoRepository;
import com.autocut.video.ConcatResult;
import com.autocut.video.CutResult;
import com.autocut.video.ErrorCode;
import com.autocut.video.PathOutsideRootException;
import com.autocut.video.VideoConcat;
import com.autocut.video.VideoCutter;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Assertions;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

@ExtendWith(MockitoExtension.class)
class HighlightServiceTest {

    @Mock
    private VideoHighlightRepository videoHighlightRepository;
    @Mock
    private VideoRepository videoRepository;
    @Mock
    private TranscriptRepository transcriptRepository;
    @Mock
    private ConfigService configService;
    @Mock
    private VideoCutter videoCutter;
    @Mock
    private VideoConcat videoConcat;

    private HighlightService service;
    private List<Map<String, Object>> stubAiResults;

    @BeforeEach
    void setUp() {
        stubAiResults = List.of();
        service = new HighlightService(
                videoHighlightRepository,
                videoRepository,
                transcriptRepository,
                configService,
                new ObjectMapper(),
                videoCutter,
                videoConcat
        ) {
            @Override
            protected List<Map<String, Object>> invokePythonHighlightCli(
                    Path transcriptPath, Path peaksPath, int maxClips, double targetDuration) {
                return stubAiResults;
            }
        };
    }

    @Test
    void generateHighlights_replacesOldAiHighlightsAndKeepsUserHighlights() {
        VideoEntity video = new VideoEntity("bai01.mp4", "hash123", "ANALYZED", 1000L);
        video.setId(42L);
        when(videoRepository.findById(42L)).thenReturn(Optional.of(video));

        TranscriptEntity sentence = new TranscriptEntity();
        sentence.setVideo(video);
        sentence.setSentenceId("S0001");
        sentence.setStartTime(10.0);
        sentence.setEndTime(30.0);
        sentence.setText("Nội dung trọng tâm.");
        when(transcriptRepository.findByVideoIdOrderByStartTimeAsc(42L)).thenReturn(List.of(sentence));

        stubAiResults = List.of(
                Map.of(
                        "title", "Trọng tâm bài 1",
                        "reason", "Chốt ý chính",
                        "score", 92,
                        "start_id", "S0001",
                        "end_id", "S0001",
                        "start_sec", 10.0,
                        "end_sec", 30.0
                )
        );

        VideoHighlightEntity userSaved = new VideoHighlightEntity(
                42L, "User Note", "Manual", 100, null, null, 40.0, 55.0, "USER", true
        );
        when(videoHighlightRepository.findByVideoIdOrderByStartSecAsc(42L))
                .thenReturn(List.of(
                        new VideoHighlightEntity(42L, "Trọng tâm bài 1", "Chốt ý chính", 92, "S0001", "S0001", 10.0, 30.0, "AI", true),
                        userSaved
                ));

        List<VideoHighlightEntity> result = service.generateHighlights(42L, 5, 90.0);

        verify(videoHighlightRepository).deleteByVideoIdAndSource(42L, "AI");
        verify(videoHighlightRepository, never()).deleteByVideoIdAndSource(42L, "USER");

        @SuppressWarnings("unchecked")
        ArgumentCaptor<List<VideoHighlightEntity>> savedCaptor = ArgumentCaptor.forClass(List.class);
        verify(videoHighlightRepository).saveAll(savedCaptor.capture());
        Assertions.assertEquals(1, savedCaptor.getValue().size());
        Assertions.assertEquals("AI", savedCaptor.getValue().get(0).getSource());
        Assertions.assertEquals(2, result.size());
    }

    @Test
    void generateHighlights_throws422WhenTranscriptNotReady() {
        VideoEntity video = new VideoEntity("khong_co_transcript_xyz.mp4", "no_tr_hash", "UPLOADED", 1000L);
        video.setId(99L);
        when(videoRepository.findById(99L)).thenReturn(Optional.of(video));
        when(transcriptRepository.findByVideoIdOrderByStartTimeAsc(99L)).thenReturn(List.of());

        HighlightService.HighlightApiException ex = Assertions.assertThrows(
                HighlightService.HighlightApiException.class,
                () -> service.generateHighlights(99L, 5, 90.0)
        );

        Assertions.assertEquals(422, ex.getStatus().value());
        Assertions.assertEquals("TRANSCRIPT_NOT_READY", ex.getCode());
    }

    @Test
    void createAndPatchHighlight_validatesRangeAndUpdatesSelection() {
        when(videoRepository.existsById(42L)).thenReturn(true);

        HighlightService.HighlightApiException invalidRange = Assertions.assertThrows(
                HighlightService.HighlightApiException.class,
                () -> service.createManualHighlight(42L, "Lỗi", "Ngược", 50.0, 20.0, null, null)
        );
        Assertions.assertEquals(422, invalidRange.getStatus().value());
        Assertions.assertEquals("HIGHLIGHT_INVALID_RANGE", invalidRange.getCode());

        VideoHighlightEntity existing = new VideoHighlightEntity(
                42L, "Cũ", "Lý do", 80, null, null, 10.0, 25.0, "USER", true
        );
        existing.setId(101L);
        when(videoHighlightRepository.findById(101L)).thenReturn(Optional.of(existing));
        when(videoHighlightRepository.save(any(VideoHighlightEntity.class))).thenAnswer(inv -> inv.getArgument(0));

        VideoHighlightEntity updated = service.updateHighlight(42L, 101L, false, "Mới", 12.0, 30.0);
        Assertions.assertFalse(updated.getSelected());
        Assertions.assertEquals("Mới", updated.getTitle());
        Assertions.assertEquals(12.0, updated.getStartSec());
        Assertions.assertEquals(30.0, updated.getEndSec());
    }

    @Test
    void updateHighlight_fromDifferentVideo_throws404() {
        VideoHighlightEntity otherVideosHighlight = new VideoHighlightEntity(
                999L, "Khác video", "", 80, null, null, 5.0, 15.0, "AI", true
        );
        otherVideosHighlight.setId(55L);
        when(videoHighlightRepository.findById(55L)).thenReturn(Optional.of(otherVideosHighlight));

        HighlightService.HighlightApiException ex = Assertions.assertThrows(
                HighlightService.HighlightApiException.class,
                () -> service.updateHighlight(42L, 55L, false, null, null, null)
        );

        Assertions.assertEquals(404, ex.getStatus().value());
        Assertions.assertEquals("HIGHLIGHT_NOT_FOUND", ex.getCode());
    }

    @Test
    void exportHighlightReel_throws400WhenNoHighlightSelected() {
        VideoEntity video = new VideoEntity("demo.mp4", "h1", "UPLOADED", 1000L);
        video.setId(42L);
        when(videoRepository.findById(42L)).thenReturn(Optional.of(video));
        when(videoHighlightRepository.findByVideoIdAndSelectedTrueOrderByStartSecAsc(42L)).thenReturn(List.of());

        HighlightService.HighlightApiException ex = Assertions.assertThrows(
                HighlightService.HighlightApiException.class,
                () -> service.exportHighlightReel(42L, "reel.mp4")
        );

        Assertions.assertEquals(400, ex.getStatus().value());
        Assertions.assertEquals("NO_HIGHLIGHTS_SELECTED", ex.getCode());
    }

    @Test
    void exportHighlightReel_rejectsPathTraversalOutputName() throws Exception {
        Path tempSrc = Files.createTempFile("hl_src_", ".mp4");
        try {
            VideoEntity video = new VideoEntity("demo.mp4", "h2", "UPLOADED", 1000L);
            video.setId(42L);
            video.setFilePath(tempSrc.toAbsolutePath().toString());
            when(videoRepository.findById(42L)).thenReturn(Optional.of(video));
            when(videoHighlightRepository.findByVideoIdAndSelectedTrueOrderByStartSecAsc(42L)).thenReturn(List.of(
                    new VideoHighlightEntity(42L, "Clip 1", "", 90, "S0001", "S0002", 5.0, 20.0, "AI", true)
            ));

            Assertions.assertThrows(
                    PathOutsideRootException.class,
                    () -> service.exportHighlightReel(42L, "../evil.mp4")
            );
        } finally {
            Files.deleteIfExists(tempSrc);
        }
    }

    @Test
    void exportHighlightReel_cutsSelectedClipsInOrderAndConcats() throws Exception {
        Path tempSrc = Files.createTempFile("hl_src_ok_", ".mp4");
        try {
            VideoEntity video = new VideoEntity("demo.mp4", "h3", "UPLOADED", 2000L);
            video.setId(42L);
            video.setFilePath(tempSrc.toAbsolutePath().toString());
            when(videoRepository.findById(42L)).thenReturn(Optional.of(video));

            VideoHighlightEntity c1 = new VideoHighlightEntity(42L, "Clip 1", "", 90, "S0001", "S0002", 5.0, 20.0, "AI", true);
            VideoHighlightEntity c2 = new VideoHighlightEntity(42L, "Clip 2", "", 85, "S0005", "S0006", 40.0, 55.0, "USER", true);
            when(videoHighlightRepository.findByVideoIdAndSelectedTrueOrderByStartSecAsc(42L))
                    .thenReturn(List.of(c1, c2));

            when(videoCutter.cut(any(File.class), any(File.class), anyDouble(), anyDouble()))
                    .thenAnswer(inv -> {
                        File out = inv.getArgument(1);
                        Files.writeString(out.toPath(), "part");
                        return CutResult.success(tempSrc.toString(), out.getAbsolutePath(),
                                inv.getArgument(2), inv.getArgument(3), 10L, 4L);
                    });
            when(videoConcat.concat(anyList(), any(File.class)))
                    .thenAnswer(inv -> {
                        File out = inv.getArgument(1);
                        Files.writeString(out.toPath(), "merged");
                        return ConcatResult.success(List.of("p1", "p2"), out.getAbsolutePath(), 20L, 6L);
                    });

            Map<String, Object> result = service.exportHighlightReel(42L, "my_reel.mp4");

            Assertions.assertEquals("EXPORTED", result.get("status"));
            Assertions.assertEquals(2, result.get("clipCount"));
            Assertions.assertEquals(30.0, (Double) result.get("totalDurationSec"), 0.01);
            verify(videoCutter, times(2)).cut(any(File.class), any(File.class), anyDouble(), anyDouble());
            verify(videoConcat, times(1)).concat(anyList(), any(File.class));

            Object outPathObj = result.get("outputPath");
            if (outPathObj != null) {
                Files.deleteIfExists(Path.of(String.valueOf(outPathObj)));
            }
        } finally {
            Files.deleteIfExists(tempSrc);
        }
    }
}
