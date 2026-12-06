package com.example.ai_receiver.ui.dataupload;

import android.Manifest;
import android.content.ContentResolver;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.EditText;
import android.widget.HorizontalScrollView;
import android.widget.ImageButton;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;
import androidx.fragment.app.Fragment;

import com.example.ai_receiver.R;
import com.example.ai_receiver.api.ApiClient;
import com.example.ai_receiver.api.ApiService;
import com.google.android.material.button.MaterialButton;
import com.google.android.material.card.MaterialCardView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicBoolean;

import okhttp3.MediaType;
import okhttp3.MultipartBody;
import okhttp3.RequestBody;
import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.Response;

/**
 * Lightweight quick note: text (+ optional images) into current ~30min timeline window.
 * Source {@code mobile_quick}; full day editing lives on TimelineFragment.
 */
public class DataUploadFragment extends Fragment {

    private static final int MAX_IMAGES_PER_BATCH = 12;
    private static final long MAX_BYTES_PER_FILE = 8L * 1024L * 1024L;
    private static final long MAX_BYTES_PER_BATCH = 40L * 1024L * 1024L;
    private static final int MAX_TEXT_CHARS = 800;

    private EditText etNote;
    private MaterialButton btnSendText;
    private MaterialButton btnAddImages;
    private ImageButton btnVoice;
    private TextView tvUploadStatus;
    private ProgressBar progressUpload;
    private HorizontalScrollView scrollThumbs;
    private LinearLayout layoutThumbs;

    private ActivityResultLauncher<String> requestPermissionLauncher;
    private ActivityResultLauncher<String> pickImagesLauncher;

    private final ExecutorService uploadExecutor = Executors.newSingleThreadExecutor();
    private final AtomicBoolean busy = new AtomicBoolean(false);
    @Nullable
    private Call<ResponseBody> activeCall;
    @Nullable
    private Future<?> activeFuture;

    private final List<Uri> pendingImageUris = new ArrayList<>();

    @Override
    public void onCreate(@Nullable Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        requestPermissionLauncher = registerForActivityResult(
                new ActivityResultContracts.RequestPermission(),
                granted -> {
                    if (granted) {
                        openImagePicker();
                    } else {
                        Toast.makeText(requireContext(), "需要相册权限", Toast.LENGTH_SHORT).show();
                    }
                }
        );

        pickImagesLauncher = registerForActivityResult(
                new ActivityResultContracts.GetMultipleContents(),
                uris -> {
                    if (uris == null || uris.isEmpty()) {
                        return;
                    }
                    addPendingImages(uris);
                }
        );
    }

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container,
                             @Nullable Bundle savedInstanceState) {
        View view = inflater.inflate(R.layout.fragment_data_upload, container, false);

        etNote = view.findViewById(R.id.etNote);
        btnSendText = view.findViewById(R.id.btnSendText);
        btnAddImages = view.findViewById(R.id.btnAddImages);
        btnVoice = view.findViewById(R.id.btnVoice);
        tvUploadStatus = view.findViewById(R.id.tvUploadStatus);
        progressUpload = view.findViewById(R.id.progressUpload);
        scrollThumbs = view.findViewById(R.id.scrollThumbs);
        layoutThumbs = view.findViewById(R.id.layoutThumbs);

        btnSendText.setOnClickListener(v -> onSendClicked());
        btnAddImages.setOnClickListener(v -> onAddImagesClicked());
        if (btnVoice != null) {
            btnVoice.setOnClickListener(v ->
                    Toast.makeText(requireContext(), "语音即将支持", Toast.LENGTH_SHORT).show());
        }

        return view;
    }

    @Override
    public void onResume() {
        super.onResume();
        refreshStatus();
    }

    @Override
    public void onDestroyView() {
        cancelActive();
        super.onDestroyView();
    }

    @Override
    public void onDestroy() {
        cancelActive();
        uploadExecutor.shutdownNow();
        super.onDestroy();
    }

    private void onSendClicked() {
        if (busy.get()) {
            Toast.makeText(requireContext(), "正在发送，请稍候", Toast.LENGTH_SHORT).show();
            return;
        }
        String text = etNote != null ? etNote.getText().toString().trim() : "";
        boolean hasText = !text.isEmpty();
        boolean hasImages = !pendingImageUris.isEmpty();
        if (!hasText && !hasImages) {
            Toast.makeText(requireContext(), "写点什么，或附加图片", Toast.LENGTH_SHORT).show();
            return;
        }
        if (hasText && text.length() > MAX_TEXT_CHARS) {
            Toast.makeText(requireContext(), "文字请控制在 " + MAX_TEXT_CHARS + " 字内", Toast.LENGTH_SHORT).show();
            return;
        }
        if (hasImages) {
            // Send images first, then text if any (same day batch).
            final String note = text;
            List<Uri> copy = new ArrayList<>(pendingImageUris);
            uploadImages(copy, () -> {
                if (note != null && !note.isEmpty()) {
                    sendText(note, true);
                } else {
                    postUi(() -> {
                        clearPendingImages();
                        refreshStatus();
                    });
                }
            });
        } else {
            sendText(text, false);
        }
    }

    private void onAddImagesClicked() {
        if (busy.get()) {
            Toast.makeText(requireContext(), "正在发送，请稍候", Toast.LENGTH_SHORT).show();
            return;
        }
        if (needsReadPermission() && !hasReadPermission()) {
            requestPermissionLauncher.launch(permissionForImages());
            return;
        }
        openImagePicker();
    }

    private void addPendingImages(@NonNull List<Uri> uris) {
        int room = MAX_IMAGES_PER_BATCH - pendingImageUris.size();
        if (room <= 0) {
            Toast.makeText(requireContext(), "最多附加 " + MAX_IMAGES_PER_BATCH + " 张", Toast.LENGTH_SHORT).show();
            return;
        }
        int added = 0;
        for (Uri uri : uris) {
            if (added >= room) break;
            if (uri == null) continue;
            if (pendingImageUris.contains(uri)) continue;
            pendingImageUris.add(uri);
            added++;
        }
        if (uris.size() > room) {
            Toast.makeText(requireContext(), "已达上限，只保留前 " + MAX_IMAGES_PER_BATCH + " 张", Toast.LENGTH_SHORT).show();
        }
        renderThumbs();
        if (added > 0) {
            Toast.makeText(requireContext(), "已附加 " + pendingImageUris.size() + " 张，点发送一并送出", Toast.LENGTH_SHORT).show();
        }
    }

    private void clearPendingImages() {
        pendingImageUris.clear();
        renderThumbs();
    }

    private void renderThumbs() {
        if (layoutThumbs == null || scrollThumbs == null) return;
        layoutThumbs.removeAllViews();
        if (pendingImageUris.isEmpty()) {
            scrollThumbs.setVisibility(View.GONE);
            return;
        }
        scrollThumbs.setVisibility(View.VISIBLE);
        int size = (int) (72 * getResources().getDisplayMetrics().density);
        int margin = (int) (8 * getResources().getDisplayMetrics().density);
        for (int i = 0; i < pendingImageUris.size(); i++) {
            final int index = i;
            Uri uri = pendingImageUris.get(i);
            MaterialCardView card = new MaterialCardView(requireContext());
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(size, size);
            lp.setMarginEnd(margin);
            card.setLayoutParams(lp);
            card.setRadius(size * 0.2f);
            card.setCardElevation(0f);
            card.setStrokeWidth(1);
            card.setStrokeColor(ContextCompat.getColor(requireContext(), R.color.ai_outline_soft));

            android.widget.ImageView iv = new android.widget.ImageView(requireContext());
            iv.setLayoutParams(new ViewGroup.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
            iv.setScaleType(android.widget.ImageView.ScaleType.CENTER_CROP);
            iv.setImageURI(uri);
            card.addView(iv);
            card.setOnLongClickListener(v -> {
                if (index >= 0 && index < pendingImageUris.size()) {
                    pendingImageUris.remove(index);
                    renderThumbs();
                    Toast.makeText(requireContext(), "已移除", Toast.LENGTH_SHORT).show();
                }
                return true;
            });
            layoutThumbs.addView(card);
        }
    }

    private void setBusy(boolean value) {
        busy.set(value);
        if (progressUpload != null) {
            progressUpload.setVisibility(value ? View.VISIBLE : View.GONE);
        }
        if (btnSendText != null) btnSendText.setEnabled(!value);
        if (btnAddImages != null) btnAddImages.setEnabled(!value);
        if (etNote != null) etNote.setEnabled(!value);
    }

    private void cancelActive() {
        Call<ResponseBody> call = activeCall;
        if (call != null) call.cancel();
        activeCall = null;
        Future<?> future = activeFuture;
        if (future != null) future.cancel(true);
        activeFuture = null;
        busy.set(false);
    }

    private void sendText(@NonNull String text, boolean afterImages) {
        setBusy(true);
        if (!afterImages) {
            tvUploadStatus.setText("发送中…");
        }
        final String payloadText = text;
        activeFuture = uploadExecutor.submit(() -> {
            try {
                ApiService api = ApiClient.getApiService(requireContext());
                Map<String, Object> body = new HashMap<>();
                body.put("text", payloadText);
                body.put("source", "mobile_quick");
                body.put("event_date", todayIso());
                // ~30min window around now
                java.util.Calendar cal = java.util.Calendar.getInstance();
                int nowMin = cal.get(java.util.Calendar.HOUR_OF_DAY) * 60 + cal.get(java.util.Calendar.MINUTE);
                int startMin = Math.max(0, nowMin - 10);
                int endMin = Math.min(24 * 60 - 1, startMin + 30);
                body.put("time_start", String.format(Locale.US, "%02d:%02d", startMin / 60, startMin % 60));
                body.put("time_end", String.format(Locale.US, "%02d:%02d", endMin / 60, endMin % 60));
                body.put("client_batch_id", UUID.randomUUID().toString().replace("-", "").substring(0, 16));

                Call<ResponseBody> call = api.ingestLifeText(body);
                activeCall = call;
                Response<ResponseBody> response = call.execute();
                if (Thread.currentThread().isInterrupted() || call.isCanceled()) return;

                String responseText = readBody(response);
                ParseResult parsed = parseIngestResponse(responseText);
                final boolean ok = response.isSuccessful() && parsed.ok;
                final String err = buildError(parsed, response.code());

                postUi(() -> {
                    setBusy(false);
                    activeCall = null;
                    if (ok) {
                        if (etNote != null) etNote.setText("");
                        clearPendingImages();
                        tvUploadStatus.setText("已记到当前时段");
                        Toast.makeText(requireContext(), "已速记", Toast.LENGTH_SHORT).show();
                        refreshStatus();
                    } else {
                        tvUploadStatus.setText(err);
                        Toast.makeText(requireContext(), err, Toast.LENGTH_LONG).show();
                    }
                });
            } catch (Exception e) {
                if (Thread.currentThread().isInterrupted()) return;
                final String err = e.getMessage() == null ? "网络异常" : e.getMessage();
                postUi(() -> {
                    setBusy(false);
                    activeCall = null;
                    tvUploadStatus.setText("发送失败：" + err);
                });
            }
        });
    }

    private void uploadImages(@NonNull List<Uri> uris, @Nullable Runnable onSuccessContinue) {
        setBusy(true);
        tvUploadStatus.setText("正在上传图片…");
        activeFuture = uploadExecutor.submit(() -> {
            List<File> tempFiles = new ArrayList<>();
            long batchBytes = 0L;
            List<String> skipNotes = new ArrayList<>();
            try {
                for (Uri uri : uris) {
                    if (Thread.currentThread().isInterrupted()) return;
                    PreparedFile prepared = copyUriToCache(uri);
                    if (prepared == null) {
                        skipNotes.add("无法读取文件");
                        continue;
                    }
                    if (prepared.unsupported) {
                        skipNotes.add(prepared.displayName + " 格式不支持");
                        // noinspection ResultOfMethodCallIgnored
                        prepared.file.delete();
                        continue;
                    }
                    long size = prepared.file.length();
                    if (size <= 0 || size > MAX_BYTES_PER_FILE) {
                        skipNotes.add(prepared.displayName + (size > MAX_BYTES_PER_FILE ? " 超过 8MB" : " 空文件"));
                        // noinspection ResultOfMethodCallIgnored
                        prepared.file.delete();
                        continue;
                    }
                    if (batchBytes + size > MAX_BYTES_PER_BATCH) {
                        skipNotes.add("批次过大，已截断");
                        // noinspection ResultOfMethodCallIgnored
                        prepared.file.delete();
                        break;
                    }
                    batchBytes += size;
                    tempFiles.add(prepared.file);
                }
                if (tempFiles.isEmpty()) {
                    postUi(() -> {
                        setBusy(false);
                        String msg = skipNotes.isEmpty() ? "没有可上传图片" : joinNotes(skipNotes);
                        tvUploadStatus.setText(msg);
                        Toast.makeText(requireContext(), msg, Toast.LENGTH_LONG).show();
                    });
                    return;
                }

                ApiService api = ApiClient.getApiService(requireContext());
                List<MultipartBody.Part> parts = new ArrayList<>();
                for (File file : tempFiles) {
                    RequestBody body = RequestBody.create(MediaType.parse(mimeFromName(file.getName())), file);
                    parts.add(MultipartBody.Part.createFormData("files", file.getName(), body));
                }
                RequestBody sourceBody = RequestBody.create(MediaType.parse("text/plain"), "mobile_album");
                String batchId = UUID.randomUUID().toString().replace("-", "").substring(0, 16);
                RequestBody batchBody = RequestBody.create(MediaType.parse("text/plain"), batchId);
                RequestBody dateBody = RequestBody.create(MediaType.parse("text/plain"), todayIso());

                Call<ResponseBody> call = api.ingestLifeImages(parts, sourceBody, batchBody, dateBody);
                activeCall = call;
                Response<ResponseBody> response = call.execute();
                if (Thread.currentThread().isInterrupted() || call.isCanceled()) return;

                String responseText = readBody(response);
                ParseResult parsed = parseIngestResponse(responseText);
                final boolean ok = response.isSuccessful() && parsed.ok;
                final String err = buildError(parsed, response.code());

                postUi(() -> {
                    activeCall = null;
                    if (ok) {
                        clearPendingImages();
                        if (onSuccessContinue != null) {
                            // keep busy for text follow-up
                            onSuccessContinue.run();
                        } else {
                            setBusy(false);
                            tvUploadStatus.setText(parsed.accepted > 0
                                    ? ("已送 " + parsed.accepted + " 张图片")
                                    : "已送到主机");
                            Toast.makeText(requireContext(), "图片已送出", Toast.LENGTH_SHORT).show();
                            refreshStatus();
                        }
                    } else {
                        setBusy(false);
                        tvUploadStatus.setText(err);
                        Toast.makeText(requireContext(), err, Toast.LENGTH_LONG).show();
                    }
                });
            } catch (Exception e) {
                if (Thread.currentThread().isInterrupted()) return;
                final String err = e.getMessage() == null ? "网络异常" : e.getMessage();
                postUi(() -> {
                    setBusy(false);
                    activeCall = null;
                    tvUploadStatus.setText("上传失败：" + err);
                });
            } finally {
                for (File f : tempFiles) {
                    // noinspection ResultOfMethodCallIgnored
                    f.delete();
                }
            }
        });
    }

    private static String readBody(Response<ResponseBody> response) throws Exception {
        if (response.body() != null) return response.body().string();
        if (response.errorBody() != null) return response.errorBody().string();
        return "";
    }

    private static String buildError(ParseResult parsed, int code) {
        if (parsed.errorMessage != null && !parsed.errorMessage.isEmpty()) {
            return parsed.errorMessage;
        }
        if (parsed.errors != null && !parsed.errors.isEmpty()) {
            return joinNotes(parsed.errors);
        }
        return "失败 HTTP " + code;
    }

    private static String joinNotes(List<String> notes) {
        StringBuilder sb = new StringBuilder();
        int n = Math.min(notes.size(), 4);
        for (int i = 0; i < n; i++) {
            if (i > 0) sb.append("；");
            sb.append(notes.get(i));
        }
        if (notes.size() > n) sb.append("…");
        return sb.toString();
    }

    private static class ParseResult {
        boolean ok;
        int accepted;
        @Nullable String errorMessage;
        @Nullable List<String> errors;
    }

    private ParseResult parseIngestResponse(String jsonText) {
        ParseResult result = new ParseResult();
        try {
            JSONObject obj = new JSONObject(jsonText == null ? "{}" : jsonText);
            result.ok = obj.optBoolean("ok", false);
            result.accepted = obj.optInt("accepted", 0);
            if (obj.has("error") && !obj.isNull("error")) {
                result.errorMessage = obj.optString("error", "");
            }
            JSONArray arr = obj.optJSONArray("errors");
            if (arr != null) {
                List<String> list = new ArrayList<>();
                for (int i = 0; i < arr.length(); i++) {
                    String e = arr.optString(i, "");
                    if (!e.isEmpty()) list.add(e);
                }
                result.errors = list;
            }
            if (!result.ok && result.accepted > 0) result.ok = true;
        } catch (Exception e) {
            result.errorMessage = "无法解析响应";
        }
        return result;
    }

    private void refreshStatus() {
        if (!isAdded()) return;
        uploadExecutor.execute(() -> {
            try {
                ApiService api = ApiClient.getApiService(requireContext());
                Response<ResponseBody> response = api.getLifeStatus(null).execute();
                if (!response.isSuccessful() || response.body() == null) return;
                String text = response.body().string();
                JSONObject obj = new JSONObject(text);
                final String label = buildStatusLabel(obj);
                if (label.isEmpty()) return;
                postUi(() -> {
                    if (!busy.get()) tvUploadStatus.setText(label);
                });
            } catch (Exception ignored) {
            }
        });
    }

    private String buildStatusLabel(JSONObject obj) {
        String label = obj.optString("label", "");
        JSONObject counts = obj.optJSONObject("counts");
        if (counts == null) return label;
        int failed = counts.optInt("ocr_failed", 0);
        int pending = counts.optInt("ocr_pending", 0) + counts.optInt("ocr_running", 0);
        if (failed > 0 && !label.contains("失败")) {
            label = (label.isEmpty() ? "今日有记录" : label) + " · OCR失败 " + failed;
        } else if (pending > 0 && !label.contains("识别") && !label.contains("待")) {
            label = (label.isEmpty() ? "今日有记录" : label) + " · 识别中";
        }
        return label;
    }

    private boolean needsReadPermission() {
        return Build.VERSION.SDK_INT < Build.VERSION_CODES.Q;
    }

    private String permissionForImages() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            return Manifest.permission.READ_MEDIA_IMAGES;
        }
        return Manifest.permission.READ_EXTERNAL_STORAGE;
    }

    private boolean hasReadPermission() {
        return ContextCompat.checkSelfPermission(requireContext(), permissionForImages())
                == PackageManager.PERMISSION_GRANTED;
    }

    private void openImagePicker() {
        pickImagesLauncher.launch("image/*");
    }

    private static String todayIso() {
        return new SimpleDateFormat("yyyy-MM-dd", Locale.US).format(new Date());
    }

    private static class PreparedFile {
        File file;
        String displayName;
        boolean unsupported;
    }

    @Nullable
    private PreparedFile copyUriToCache(@NonNull Uri uri) {
        try {
            ContentResolver resolver = requireContext().getContentResolver();
            String name = queryDisplayName(resolver, uri);
            if (name == null || name.trim().isEmpty()) {
                name = "image_" + System.currentTimeMillis() + ".jpg";
            }
            String lower = name.toLowerCase(Locale.US);
            File dir = new File(requireContext().getCacheDir(), "life_upload");
            if (!dir.exists()) {
                // noinspection ResultOfMethodCallIgnored
                dir.mkdirs();
            }
            if (lower.endsWith(".heic") || lower.endsWith(".heif")) {
                PreparedFile u = new PreparedFile();
                File stub = new File(dir, "unsupported_" + UUID.randomUUID() + ".tmp");
                // noinspection ResultOfMethodCallIgnored
                stub.createNewFile();
                u.file = stub;
                u.displayName = name;
                u.unsupported = true;
                return u;
            }
            String safe = name.replaceAll("[^a-zA-Z0-9._-]", "_");
            File out = new File(dir, UUID.randomUUID().toString().replace("-", "") + "_" + safe);
            try (InputStream in = resolver.openInputStream(uri);
                 FileOutputStream fos = new FileOutputStream(out)) {
                if (in == null) return null;
                byte[] buf = new byte[8192];
                int n;
                while ((n = in.read(buf)) >= 0) fos.write(buf, 0, n);
            }
            PreparedFile prepared = new PreparedFile();
            prepared.file = out;
            prepared.displayName = name;
            prepared.unsupported = false;
            return prepared;
        } catch (Exception e) {
            return null;
        }
    }

    private static String mimeFromName(String name) {
        String lower = name == null ? "" : name.toLowerCase(Locale.US);
        if (lower.endsWith(".png")) return "image/png";
        if (lower.endsWith(".webp")) return "image/webp";
        if (lower.endsWith(".gif")) return "image/gif";
        if (lower.endsWith(".bmp")) return "image/bmp";
        return "image/jpeg";
    }

    @Nullable
    private String queryDisplayName(@NonNull ContentResolver resolver, @NonNull Uri uri) {
        try (Cursor cursor = resolver.query(uri, null, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                int index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (index >= 0) return cursor.getString(index);
            }
        } catch (Exception ignored) {
        }
        return null;
    }

    private void postUi(@NonNull Runnable runnable) {
        if (!isAdded()) return;
        requireActivity().runOnUiThread(runnable);
    }
}
