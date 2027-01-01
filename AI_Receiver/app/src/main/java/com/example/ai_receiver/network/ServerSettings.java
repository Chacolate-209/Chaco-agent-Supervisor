package com.example.ai_receiver.network;

import android.content.Context;
import android.content.SharedPreferences;

/** Persistent access to the one server endpoint setting used by non-voice features. */
public final class ServerSettings {
    public static final String PREFERENCES_NAME = "AppSettings";
    public static final String CONNECT_URL_KEY = "BASE_URL";
    private static final String LIFE_INGEST_TOKEN_KEY = "LIFE_INGEST_TOKEN";
    // Never connect to the old placeholder domain on a new installation.
    public static final String LEGACY_DEFAULT_CONNECT_URL = "http://defaulturl.com:7000/api/connect/";

    public static final String UNCONFIGURED = "http://unconfigured.invalid:7000/api/connect/";

    private ServerSettings() {
    }

    public static String getConnectUrl(Context context) {
        SharedPreferences preferences = context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE);
        String savedValue = preferences.getString(CONNECT_URL_KEY, LEGACY_DEFAULT_CONNECT_URL);
        try {
            String url = ServerEndpoint.normalizeConnectUrl(savedValue);
            return LEGACY_DEFAULT_CONNECT_URL.equals(url) ? UNCONFIGURED : url;
        } catch (IllegalArgumentException ignored) {
            return UNCONFIGURED;
        }
    }

    public static void saveConnectUrl(SharedPreferences.Editor editor, String userValue) {
        editor.putString(CONNECT_URL_KEY, ServerEndpoint.normalizeConnectUrl(userValue));
    }

    public static String getLifeIngestToken(Context context, String url) {
        if (UNCONFIGURED.equals(url)) return "";
        String token = tokenForHost(context, url);
        if (!token.isEmpty() || !url.equals(getConnectUrl(context))) return token;
        // Existing installations have one unscoped token, for their original server only.
        return EncryptedSecretStore.read(context, LIFE_INGEST_TOKEN_KEY);
    }

    public static boolean saveLifeIngestToken(Context context, String url, String token) {
        String oldUrl = getConnectUrl(context);
        String legacy = EncryptedSecretStore.read(context, LIFE_INGEST_TOKEN_KEY);
        if (!legacy.isEmpty()) {
            if (!UNCONFIGURED.equals(oldUrl) && tokenForHost(context, oldUrl).isEmpty()
                    && !EncryptedSecretStore.write(context, LIFE_INGEST_TOKEN_KEY + ":" + oldUrl, legacy)) {
                return false;
            }
            if (!EncryptedSecretStore.write(context, LIFE_INGEST_TOKEN_KEY, "")) return false;
        }
        return EncryptedSecretStore.write(context, LIFE_INGEST_TOKEN_KEY + ":" + url, token);
    }

    public static String tokenForHost(Context context, String url) {
        return EncryptedSecretStore.read(context, LIFE_INGEST_TOKEN_KEY + ":" + url);
    }
}
