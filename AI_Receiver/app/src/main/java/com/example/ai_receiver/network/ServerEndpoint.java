package com.example.ai_receiver.network;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.Locale;

/**
 * The single definition of the mobile-to-server endpoint contract.
 *
 * <p>The app talks to relative legacy endpoints below {@code /api/connect/}, while a
 * few newer endpoints are rooted at {@code /api/...}. Keeping both derived from one
 * value prevents individual screens from silently using different hosts or ports.</p>
 */
public final class ServerEndpoint {
    public static final String CONNECT_PATH = "/api/connect/";

    private ServerEndpoint() {
    }

    /**
     * Normalizes an address entered as either an IP/hostname or a full server URL.
     * A port is optional and defaults to the Chaco server port (7000).
     *
     * @throws IllegalArgumentException when the address is not an HTTP(S) server URL
     */
    public static String normalizeConnectUrl(String value) {
        if (value == null || value.trim().isEmpty()) {
            throw new IllegalArgumentException("服务器地址不能为空");
        }

        String candidate = value.trim();
        if (!candidate.matches("^[a-zA-Z][a-zA-Z0-9+.-]*://.*")) {
            candidate = "http://" + candidate;
        }

        try {
            URI uri = new URI(candidate);
            String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
            if (!("http".equals(scheme) || "https".equals(scheme))) {
                throw new IllegalArgumentException("服务器地址必须使用 http 或 https");
            }
            if (uri.getHost() == null || uri.getHost().trim().isEmpty()) {
                throw new IllegalArgumentException("服务器地址缺少主机名或 IP 地址");
            }
            if (uri.getUserInfo() != null) {
                throw new IllegalArgumentException("服务器地址不能包含用户名或密码");
            }

            String host = uri.getHost();
            // URI omits the brackets around an IPv6 literal; put them back for a URL.
            if (host.indexOf(':') >= 0 && !host.startsWith("[")) {
                host = "[" + host + "]";
            }
            int port = uri.getPort() == -1 ? 7000 : uri.getPort();
            if (port < 1 || port > 65535) {
                throw new IllegalArgumentException("服务器端口应在 1 到 65535 之间");
            }
            return scheme + "://" + host + ":" + port + CONNECT_PATH;
        } catch (URISyntaxException exception) {
            throw new IllegalArgumentException("服务器地址格式不正确", exception);
        }
    }

    /** Returns the server root used by absolute API routes and server-sent events. */
    public static String serverRoot(String connectUrl) {
        String normalized = normalizeConnectUrl(connectUrl);
        return normalized.substring(0, normalized.length() - CONNECT_PATH.length() + 1);
    }

    /** Workbench returns root-relative /api/... URLs, independent of the connect prefix. */
    public static String avatarUrl(String connectUrl, String value) {
        String path = value == null ? "" : value.trim();
        if (path.isEmpty() || path.startsWith("http://") || path.startsWith("https://")) {
            return path;
        }
        return serverRoot(connectUrl) + (path.startsWith("/") ? path.substring(1) : path);
    }

    public static String mobileEventsUrl(String connectUrl, String clientId) {
        if (clientId == null || !clientId.matches("^[A-Za-z0-9._-]+$")) {
            throw new IllegalArgumentException("客户端标识格式不正确");
        }
        return serverRoot(connectUrl) + "api/connect/mobile-events?client_id=" + clientId;
    }
}
