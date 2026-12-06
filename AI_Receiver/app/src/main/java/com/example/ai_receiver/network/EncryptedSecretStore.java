package com.example.ai_receiver.network;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.util.Log;

import java.nio.charset.StandardCharsets;
import java.security.KeyStore;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Stores small credentials encrypted with an Android Keystore-backed AES key. */
final class EncryptedSecretStore {
    private static final String TAG = "EncryptedSecretStore";
    private static final String KEYSTORE_PROVIDER = "AndroidKeyStore";
    private static final String KEY_ALIAS = "chaco.mobile.secrets.v1";
    private static final String TRANSFORMATION = "AES/GCM/NoPadding";
    private static final String SEPARATOR = ":";

    private EncryptedSecretStore() {
    }

    static String read(Context context, String key) {
        String encoded = preferences(context).getString(key, "");
        if (encoded == null || encoded.isEmpty()) {
            return "";
        }
        try {
            String[] parts = encoded.split(SEPARATOR, -1);
            if (parts.length != 2) {
                return "";
            }
            Cipher cipher = Cipher.getInstance(TRANSFORMATION);
            cipher.init(
                    Cipher.DECRYPT_MODE,
                    getOrCreateKey(),
                    new GCMParameterSpec(128, Base64.decode(parts[0], Base64.NO_WRAP))
            );
            byte[] plainText = cipher.doFinal(Base64.decode(parts[1], Base64.NO_WRAP));
            return new String(plainText, StandardCharsets.UTF_8);
        } catch (Exception exception) {
            Log.w(TAG, "Unable to read protected setting", exception);
            return "";
        }
    }

    static boolean write(Context context, String key, String value) {
        String normalizedValue = value == null ? "" : value.trim();
        if (normalizedValue.isEmpty()) {
            return preferences(context).edit().remove(key).commit();
        }
        try {
            Cipher cipher = Cipher.getInstance(TRANSFORMATION);
            cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey());
            String encoded = Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP)
                    + SEPARATOR
                    + Base64.encodeToString(
                            cipher.doFinal(normalizedValue.getBytes(StandardCharsets.UTF_8)),
                            Base64.NO_WRAP
                    );
            return preferences(context).edit().putString(key, encoded).commit();
        } catch (Exception exception) {
            Log.e(TAG, "Unable to save protected setting", exception);
            return false;
        }
    }

    private static SharedPreferences preferences(Context context) {
        return context.getSharedPreferences(ServerSettings.PREFERENCES_NAME, Context.MODE_PRIVATE);
    }

    private static SecretKey getOrCreateKey() throws Exception {
        KeyStore keyStore = KeyStore.getInstance(KEYSTORE_PROVIDER);
        keyStore.load(null);
        SecretKey existing = (SecretKey) keyStore.getKey(KEY_ALIAS, null);
        if (existing != null) {
            return existing;
        }

        KeyGenerator keyGenerator = KeyGenerator.getInstance(
                KeyProperties.KEY_ALGORITHM_AES,
                KEYSTORE_PROVIDER
        );
        keyGenerator.init(new KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT
        ).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build());
        return keyGenerator.generateKey();
    }
}
