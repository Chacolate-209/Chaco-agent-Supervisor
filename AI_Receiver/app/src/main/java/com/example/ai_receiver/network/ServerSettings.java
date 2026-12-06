package com.example.ai_receiver.network;

import android.content.Context;
import android.content.SharedPreferences;

/** Persistent access to the one server endpoint setting used by non-voice features. */
public final class ServerSettings {
    public static final String PREFERENCES_NAME = "AppSettings";
    public static final String CONNECT_URL_KEY = "BASE_URL";
    private static final String LIFE_INGEST_TOKEN_KEY = "LIFE_INGEST_TOKEN";
    // Kept only for first-run compatibility. Users must replace this placeholder in Settings.
    public static final String LEGACY_DEFAULT_CONNECT_URL = "http://defaulturl.com:7000/api/connect/";

    private ServerSettings() {
    }

    public static String getConnectUrl(Context context) {
        SharedPreferences preferences = context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE);
        String savedValue = preferences.getString(CONNECT_URL_KEY, LEGACY_DEFAULT_CONNECT_URL);
        try {
            return ServerEndpoint.normalizeConnectUrl(savedValue);
        } catch (IllegalArgumentException ignored) {
            return LEGACY_DEFAULT_CONNECT_URL;
        }
    }

    public static void saveConnectUrl(SharedPreferences.Editor editor, String userValue) {
        editor.putString(CONNECT_URL_KEY, ServerEndpoint.normalizeConnectUrl(userValue));
    }

    public static String getLifeIngestToken(Context context) {
        return EncryptedSecretStore.read(context, LIFE_INGEST_TOKEN_KEY);
    }

    public static boolean saveLifeIngestToken(Context context, String token) {
        return EncryptedSecretStore.write(context, LIFE_INGEST_TOKEN_KEY, token);
    }
}
