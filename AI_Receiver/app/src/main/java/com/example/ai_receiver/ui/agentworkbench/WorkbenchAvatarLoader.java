package com.example.ai_receiver.ui.agentworkbench;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Handler;
import android.os.Looper;
import android.widget.ImageView;

import com.example.ai_receiver.api.ApiClient;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Collections;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class WorkbenchAvatarLoader {
    private static final Map<String, Bitmap> CACHE = Collections.synchronizedMap(new HashMap<>());
    private static final ExecutorService EXECUTOR = Executors.newFixedThreadPool(2);
    private static final Handler MAIN_HANDLER = new Handler(Looper.getMainLooper());

    private WorkbenchAvatarLoader() {
    }

    public static void load(ImageView imageView, String avatarUrl, int fallbackResId) {
        if (imageView == null) {
            return;
        }
        imageView.setImageResource(fallbackResId);
        String url = toAbsoluteUrl(imageView.getContext(), avatarUrl);
        if (url.isEmpty()) {
            imageView.setTag(null);
            return;
        }
        imageView.setTag(url);
        Bitmap cached = CACHE.get(url);
        if (cached != null) {
            imageView.setImageBitmap(cached);
            return;
        }
        EXECUTOR.execute(() -> {
            Bitmap bitmap = downloadBitmap(url);
            if (bitmap != null) {
                CACHE.put(url, bitmap);
                MAIN_HANDLER.post(() -> {
                    Object tag = imageView.getTag();
                    if (url.equals(tag)) {
                        imageView.setImageBitmap(bitmap);
                    }
                });
            }
        });
    }

    private static String toAbsoluteUrl(Context context, String rawUrl) {
        String value = rawUrl == null ? "" : rawUrl.trim();
        if (value.isEmpty()) {
            return "";
        }
        if (value.startsWith("http://") || value.startsWith("https://")) {
            return value;
        }
        String baseUrl = ApiClient.getBaseUrlFromPreferences(context);
        if (baseUrl == null || baseUrl.trim().isEmpty()) {
            return "";
        }
        String base = baseUrl.trim();
        if (value.startsWith("/")) {
            while (base.endsWith("/")) {
                base = base.substring(0, base.length() - 1);
            }
            return base + value;
        }
        if (!base.endsWith("/")) {
            base += "/";
        }
        return base + value;
    }

    private static Bitmap downloadBitmap(String url) {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(url).openConnection();
            connection.setConnectTimeout(8000);
            connection.setReadTimeout(12000);
            connection.setInstanceFollowRedirects(true);
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                return null;
            }
            try (InputStream inputStream = connection.getInputStream()) {
                return BitmapFactory.decodeStream(inputStream);
            }
        } catch (Exception ignored) {
            return null;
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }
}