package com.example.ai_receiver.utils;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Matrix;
import android.media.ExifInterface;
import android.net.Uri;
import android.widget.ImageView;

import androidx.annotation.DrawableRes;
import androidx.annotation.Nullable;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;

public final class AvatarStore {

    private static final String ASSISTANT_AVATAR_FILE_NAME = "assistant_avatar.jpg";
    private static final int ASSISTANT_AVATAR_SIZE_PX = 512;

    private static final Object CACHE_LOCK = new Object();
    @Nullable
    private static Bitmap cachedAssistantAvatar;
    private static long cachedAssistantAvatarLastModified = -1L;

    private AvatarStore() {
    }

    public static File getAssistantAvatarFile(Context context) {
        return new File(context.getFilesDir(), ASSISTANT_AVATAR_FILE_NAME);
    }

    public static boolean hasAssistantAvatar(Context context) {
        return getAssistantAvatarFile(context).exists();
    }

    public static void clearAssistantAvatar(Context context) {
        File file = getAssistantAvatarFile(context);
        if (file.exists()) {
            //noinspection ResultOfMethodCallIgnored
            file.delete();
        }
        synchronized (CACHE_LOCK) {
            cachedAssistantAvatar = null;
            cachedAssistantAvatarLastModified = -1L;
        }
    }

    public static boolean saveAssistantAvatarFromUri(Context context, Uri uri) {
        try {
            BitmapFactory.Options bounds = new BitmapFactory.Options();
            bounds.inJustDecodeBounds = true;
            try (InputStream in = context.getContentResolver().openInputStream(uri)) {
                if (in == null) {
                    return false;
                }
                BitmapFactory.decodeStream(in, null, bounds);
            }

            int inSampleSize = calculateInSampleSize(bounds, ASSISTANT_AVATAR_SIZE_PX, ASSISTANT_AVATAR_SIZE_PX);
            BitmapFactory.Options opts = new BitmapFactory.Options();
            opts.inSampleSize = inSampleSize;
            opts.inPreferredConfig = Bitmap.Config.ARGB_8888;

            Bitmap decoded;
            try (InputStream in = context.getContentResolver().openInputStream(uri)) {
                if (in == null) {
                    return false;
                }
                decoded = BitmapFactory.decodeStream(in, null, opts);
            }
            if (decoded == null) {
                return false;
            }

            Bitmap rotated = rotateIfRequired(context, uri, decoded);
            if (rotated != decoded) {
                decoded.recycle();
            }

            Bitmap square = cropCenterSquare(rotated);
            if (square != rotated) {
                rotated.recycle();
            }

            Bitmap scaled = Bitmap.createScaledBitmap(square, ASSISTANT_AVATAR_SIZE_PX, ASSISTANT_AVATAR_SIZE_PX, true);
            if (scaled != square) {
                square.recycle();
            }

            File outFile = getAssistantAvatarFile(context);
            File tmpFile = new File(outFile.getParentFile(), outFile.getName() + ".tmp");

            try (FileOutputStream fos = new FileOutputStream(tmpFile)) {
                if (!scaled.compress(Bitmap.CompressFormat.JPEG, 90, fos)) {
                    scaled.recycle();
                    //noinspection ResultOfMethodCallIgnored
                    tmpFile.delete();
                    return false;
                }
            }

            if (outFile.exists()) {
                //noinspection ResultOfMethodCallIgnored
                outFile.delete();
            }

            boolean renamed = tmpFile.renameTo(outFile);
            if (!renamed) {
                //noinspection ResultOfMethodCallIgnored
                tmpFile.delete();
                scaled.recycle();
                return false;
            }

            synchronized (CACHE_LOCK) {
                cachedAssistantAvatar = scaled;
                cachedAssistantAvatarLastModified = outFile.lastModified();
            }

            return true;
        } catch (Exception e) {
            return false;
        }
    }

    @Nullable
    public static Bitmap getAssistantAvatarBitmap(Context context) {
        File file = getAssistantAvatarFile(context);
        if (!file.exists()) {
            synchronized (CACHE_LOCK) {
                cachedAssistantAvatar = null;
                cachedAssistantAvatarLastModified = -1L;
            }
            return null;
        }

        long lastModified = file.lastModified();
        synchronized (CACHE_LOCK) {
            if (cachedAssistantAvatar != null && cachedAssistantAvatarLastModified == lastModified) {
                return cachedAssistantAvatar;
            }
        }

        Bitmap bitmap = BitmapFactory.decodeFile(file.getAbsolutePath());
        synchronized (CACHE_LOCK) {
            cachedAssistantAvatar = bitmap;
            cachedAssistantAvatarLastModified = lastModified;
        }
        return bitmap;
    }

    public static void applyAssistantAvatar(ImageView imageView, @DrawableRes int fallbackResId) {
        applyAssistantAvatar(imageView, fallbackResId, 6);
    }

    public static void applyAssistantAvatar(ImageView imageView, @DrawableRes int fallbackResId, int fallbackPaddingDp) {
        Bitmap bitmap = getAssistantAvatarBitmap(imageView.getContext());
        if (bitmap != null) {
            imageView.setImageBitmap(bitmap);
            imageView.setPadding(0, 0, 0, 0);
            imageView.setScaleType(ImageView.ScaleType.CENTER_CROP);
            return;
        }

        int paddingPx = dpToPx(imageView.getContext(), fallbackPaddingDp);
        imageView.setImageResource(fallbackResId);
        imageView.setPadding(paddingPx, paddingPx, paddingPx, paddingPx);
        imageView.setScaleType(ImageView.ScaleType.FIT_CENTER);
    }

    private static int dpToPx(Context context, int dp) {
        float density = context.getResources().getDisplayMetrics().density;
        return Math.round(dp * density);
    }

    private static int calculateInSampleSize(BitmapFactory.Options options, int reqWidth, int reqHeight) {
        int height = options.outHeight;
        int width = options.outWidth;
        int inSampleSize = 1;

        if (height > reqHeight || width > reqWidth) {
            int halfHeight = height / 2;
            int halfWidth = width / 2;

            while ((halfHeight / inSampleSize) >= reqHeight && (halfWidth / inSampleSize) >= reqWidth) {
                inSampleSize *= 2;
            }
        }

        return Math.max(1, inSampleSize);
    }

    private static Bitmap cropCenterSquare(Bitmap bitmap) {
        int size = Math.min(bitmap.getWidth(), bitmap.getHeight());
        int x = (bitmap.getWidth() - size) / 2;
        int y = (bitmap.getHeight() - size) / 2;
        if (x == 0 && y == 0 && bitmap.getWidth() == bitmap.getHeight()) {
            return bitmap;
        }
        return Bitmap.createBitmap(bitmap, x, y, size, size);
    }

    private static Bitmap rotateIfRequired(Context context, Uri uri, Bitmap bitmap) {
        try (InputStream in = context.getContentResolver().openInputStream(uri)) {
            if (in == null) {
                return bitmap;
            }

            ExifInterface exif = new ExifInterface(in);
            int orientation = exif.getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL);
            int degrees = exifToDegrees(orientation);
            if (degrees == 0) {
                return bitmap;
            }
            return rotate(bitmap, degrees);
        } catch (Exception e) {
            return bitmap;
        }
    }

    private static int exifToDegrees(int exifOrientation) {
        if (exifOrientation == ExifInterface.ORIENTATION_ROTATE_90) {
            return 90;
        }
        if (exifOrientation == ExifInterface.ORIENTATION_ROTATE_180) {
            return 180;
        }
        if (exifOrientation == ExifInterface.ORIENTATION_ROTATE_270) {
            return 270;
        }
        return 0;
    }

    private static Bitmap rotate(Bitmap source, int degrees) {
        Matrix matrix = new Matrix();
        matrix.postRotate(degrees);
        return Bitmap.createBitmap(source, 0, 0, source.getWidth(), source.getHeight(), matrix, true);
    }
}

