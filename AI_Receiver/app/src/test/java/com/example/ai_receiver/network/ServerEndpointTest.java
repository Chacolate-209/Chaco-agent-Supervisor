package com.example.ai_receiver.network;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertThrows;

import org.junit.Test;

public class ServerEndpointTest {
    @Test
    public void normalizesHostnameAndAddsLegacyConnectPath() {
        assertEquals(
                "http://192.168.1.42:7000/api/connect/",
                ServerEndpoint.normalizeConnectUrl("192.168.1.42")
        );
    }

    @Test
    public void preservesHttpsAndExplicitPort() {
        assertEquals(
                "https://server.example:8443/api/connect/",
                ServerEndpoint.normalizeConnectUrl("https://server.example:8443/anything")
        );
    }

    @Test
    public void derivesRootAndMobileEventsUrl() {
        String connectUrl = "http://10.0.2.2:7000/api/connect/";
        assertEquals("http://10.0.2.2:7000/", ServerEndpoint.serverRoot(connectUrl));
        assertEquals(
                "http://10.0.2.2:7000/api/connect/mobile-events?client_id=android_notification_service",
                ServerEndpoint.mobileEventsUrl(connectUrl, "android_notification_service")
        );
    }

    @Test
    public void rejectsNonHttpScheme() {
        assertThrows(IllegalArgumentException.class, () -> ServerEndpoint.normalizeConnectUrl("ftp://example.com"));
    }
}
