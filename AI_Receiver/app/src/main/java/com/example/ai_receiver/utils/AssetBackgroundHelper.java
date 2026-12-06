package com.example.ai_receiver.utils;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.drawable.BitmapDrawable;
import android.graphics.drawable.Drawable;
import android.util.Log;
import android.view.Gravity;
import android.view.View;

import java.io.InputStream;

public final class AssetBackgroundHelper {
    private static final String TAG = "AssetBackgroundHelper";
    private static final String BACKGROUND_ASSET_NAME = "background.png";
    private static final Object BITMAP_LOCK = new Object();
    private static Bitmap cachedBackgroundBitmap;

    private AssetBackgroundHelper() {
    }

    public static void applyBackground(View targetView) {
        if (targetView == null) {
            return;
        }
        Drawable drawable = createBackgroundDrawable(targetView.getContext());
        if (drawable != null) {
            targetView.setBackground(drawable);
        }
    }

    private static Drawable createBackgroundDrawable(Context context) {
        Bitmap bitmap = getBackgroundBitmap(context);
        if (bitmap == null) {
            return null;
        }
        BitmapDrawable drawable = new BitmapDrawable(context.getResources(), bitmap);
        drawable.setGravity(Gravity.FILL);
        drawable.setDither(true);
        drawable.setAntiAlias(true);
        return drawable;
    }

    private static Bitmap getBackgroundBitmap(Context context) {
        synchronized (BITMAP_LOCK) {
            if (cachedBackgroundBitmap != null && !cachedBackgroundBitmap.isRecycled()) {
                return cachedBackgroundBitmap;
            }
            try (InputStream inputStream = context.getApplicationContext()
                    .getAssets()
                    .open(BACKGROUND_ASSET_NAME)) {
                cachedBackgroundBitmap = BitmapFactory.decodeStream(inputStream);
            } catch (Exception exception) {
                Log.e(TAG, "Failed to load assets/background.png", exception);
                return null;
            }
            return cachedBackgroundBitmap;
        }
    }
}
