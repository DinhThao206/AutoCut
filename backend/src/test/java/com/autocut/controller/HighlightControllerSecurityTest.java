package com.autocut.controller;

import com.autocut.auth.AccessService;
import com.autocut.auth.AuthException;
import com.autocut.auth.AuthPrincipal;
import com.autocut.auth.Permission;
import com.autocut.service.HighlightService;
import org.junit.jupiter.api.Assertions;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.http.HttpStatus;

import java.util.List;
import java.util.Map;

import static org.mockito.Mockito.*;

@ExtendWith(MockitoExtension.class)
class HighlightControllerSecurityTest {

    @Mock
    private AccessService accessService;
    @Mock
    private HighlightService highlightService;

    @InjectMocks
    private HighlightController controller;

    private static AuthPrincipal user(long id) {
        return new AuthPrincipal(id, "user" + id, "USER", false, "FREE");
    }

    @Test
    void listHighlights_requiresViewPermission_andRejectsUnauthorized() {
        AuthPrincipal stranger = user(999L);
        doThrow(new AuthException(HttpStatus.NOT_FOUND, "VIDEO_NOT_FOUND", "Không tìm thấy video"))
                .when(accessService).require(stranger, 42L, Permission.VIEW);

        AuthException ex = Assertions.assertThrows(
                AuthException.class,
                () -> controller.list(stranger, 42L)
        );

        Assertions.assertEquals(HttpStatus.NOT_FOUND, ex.getStatus());
        verifyNoInteractions(highlightService);
    }

    @Test
    void mutateEndpoints_requireEditPermission() {
        AuthPrincipal viewer = user(200L);
        doThrow(new AuthException(HttpStatus.FORBIDDEN, "FORBIDDEN_ACTION", "Thiếu quyền EDIT"))
                .when(accessService).require(viewer, 42L, Permission.EDIT);

        Assertions.assertThrows(AuthException.class,
                () -> controller.generate(viewer, 42L, Map.of("maxClips", 5)));
        Assertions.assertThrows(AuthException.class,
                () -> controller.create(viewer, 42L, Map.of("title", "A", "startSec", 0, "endSec", 10)));
        Assertions.assertThrows(AuthException.class,
                () -> controller.patch(viewer, 42L, 10L, Map.of("selected", false)));
        Assertions.assertThrows(AuthException.class,
                () -> controller.delete(viewer, 42L, 10L));
        Assertions.assertThrows(AuthException.class,
                () -> controller.export(viewer, 42L, Map.of("outputName", "reel.mp4")));

        verifyNoInteractions(highlightService);
    }

    @Test
    void listHighlights_returnsDataWhenViewAllowed() {
        AuthPrincipal owner = user(100L);
        when(highlightService.listHighlights(42L)).thenReturn(List.of());

        var res = controller.list(owner, 42L);
        Assertions.assertEquals(HttpStatus.OK, res.getStatusCode());
        verify(accessService).require(owner, 42L, Permission.VIEW);
        verify(highlightService).listHighlights(42L);
    }
}
