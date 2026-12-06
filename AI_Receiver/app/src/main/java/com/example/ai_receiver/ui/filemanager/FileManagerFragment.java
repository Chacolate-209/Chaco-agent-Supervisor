package com.example.ai_receiver.ui.filemanager;

import android.app.Activity;
import android.content.Intent;
import android.database.Cursor;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.provider.OpenableColumns;
import android.util.Log;
import android.view.Gravity;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.appcompat.app.AlertDialog;
import androidx.core.content.ContextCompat;
import androidx.fragment.app.Fragment;

import com.example.ai_receiver.R;
import com.example.ai_receiver.api.ApiClient;
import com.example.ai_receiver.data.workspace.WorkspaceRepository;
import com.google.android.material.progressindicator.CircularProgressIndicator;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

import okhttp3.MediaType;
import okhttp3.MultipartBody;
import okhttp3.RequestBody;
import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

public class FileManagerFragment extends Fragment {

    private static final String TAG = "FileManagerFragment";
    private static final String DESTINATION_LIBRARY = "library";
    private static final String DESTINATION_CURRENT_WORK = "temp";

    private static final int[] PIE_COLORS = {
            0xFF2F78E8, 0xFF18A566, 0xFFA2ABFF, 0xFF5AB6E6,
            0xFFF59E0B, 0xFFE5484D, 0xFF76B8FF, 0xFF8B5CF6,
    };

    private SimplePieView pieChart;
    private LinearLayout legendContainer;
    private TextView statsSummary;
    private View viewAllFilesButton;
    private View uploadButton;
    private CircularProgressIndicator progressBar;

    private File selectedFile;
    private Uri selectedFileUri;
    private String pendingUploadDestination = DESTINATION_CURRENT_WORK;
    private ActivityResultLauncher<Intent> selectFileLauncher;

    @Override
    public void onCreate(@Nullable Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        selectFileLauncher = registerForActivityResult(
                new ActivityResultContracts.StartActivityForResult(),
                result -> {
                    if (result.getResultCode() != Activity.RESULT_OK || result.getData() == null) {
                        return;
                    }
                    try {
                        selectedFileUri = result.getData().getData();
                        if (selectedFileUri == null) {
                            return;
                        }
                        selectedFile = createTempFile();
                        copyFileToTemp(selectedFileUri, selectedFile);
                        uploadFile();
                    } catch (Exception e) {
                        Log.e(TAG, "处理文件失败", e);
                        Toast.makeText(requireContext(), "处理文件失败: " + e.getMessage(), Toast.LENGTH_SHORT).show();
                    }
                });
    }

    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, ViewGroup container, Bundle savedInstanceState) {
        View rootView = inflater.inflate(R.layout.fragment_file_manager, container, false);

        pieChart = rootView.findViewById(R.id.pieChart);
        legendContainer = rootView.findViewById(R.id.legendContainer);
        statsSummary = rootView.findViewById(R.id.statsSummary);
        viewAllFilesButton = rootView.findViewById(R.id.viewAllFilesButton);
        uploadButton = rootView.findViewById(R.id.uploadButton);
        progressBar = rootView.findViewById(R.id.progressBar);

        viewAllFilesButton.setOnClickListener(v -> {
            Intent intent = new Intent(requireContext(), FileListActivity.class);
            startActivity(intent);
        });
        uploadButton.setOnClickListener(v -> showUploadDestinationDialog());

        loadWorkspaceOverview();
        return rootView;
    }

    @Override
    public void onResume() {
        super.onResume();
        if (isAdded()) {
            loadWorkspaceOverview();
        }
    }

    private void loadWorkspaceOverview() {
        progressBar.setVisibility(View.VISIBLE);

        new WorkspaceRepository(requireContext()).loadOverview(result -> {
            if (!isAdded()) {
                return;
            }
            progressBar.setVisibility(View.GONE);
            if (!result.isSuccess()) {
                statsSummary.setText(result.getErrorMessage());
                return;
            }

            List<SimplePieView.PieEntry> entries = new ArrayList<>();
            int libraryCount = 0;
            int currentWorkCount = 0;
            for (com.example.ai_receiver.data.workspace.WorkspaceModels.Zone zone : result.getData().zones) {
                if (DESTINATION_LIBRARY.equals(zone.key)) {
                    libraryCount = zone.count;
                } else if (DESTINATION_CURRENT_WORK.equals(zone.key)) {
                    currentWorkCount = zone.count;
                }
                if (zone.count > 0) {
                    entries.add(new SimplePieView.PieEntry(zone.label, zone.count));
                }
            }
            pieChart.setData(entries);
            buildLegend(entries);
            statsSummary.setText(String.format(
                    Locale.getDefault(),
                    "共 %d 个文件  ·  资料库 %d  ·  待审核 %d  ·  %.1f MB",
                    result.getData().totalFiles,
                    libraryCount,
                    currentWorkCount,
                    result.getData().totalSizeMb
            ));
        });
    }

    private void buildLegend(List<SimplePieView.PieEntry> entries) {
        legendContainer.removeAllViews();
        if (entries == null || entries.isEmpty()) {
            TextView emptyView = new TextView(requireContext());
            emptyView.setText("当前没有可展示的文件");
            emptyView.setTextSize(12);
            emptyView.setTextColor(ContextCompat.getColor(requireContext(), R.color.ai_on_surface_muted));
            legendContainer.addView(emptyView);
            return;
        }

        for (int i = 0; i < entries.size(); i++) {
            SimplePieView.PieEntry entry = entries.get(i);
            LinearLayout row = new LinearLayout(requireContext());
            row.setOrientation(LinearLayout.HORIZONTAL);
            row.setGravity(Gravity.CENTER_VERTICAL);
            row.setPadding(0, dp(3), 0, dp(3));

            View dot = new View(requireContext());
            LinearLayout.LayoutParams dotParams = new LinearLayout.LayoutParams(dp(10), dp(10));
            dotParams.setMarginEnd(dp(10));
            dot.setLayoutParams(dotParams);
            GradientDrawable dotBg = new GradientDrawable();
            dotBg.setShape(GradientDrawable.OVAL);
            dotBg.setColor(PIE_COLORS[i % PIE_COLORS.length]);
            dot.setBackground(dotBg);
            row.addView(dot);

            TextView label = new TextView(requireContext());
            label.setText(entry.label + "  ");
            label.setTextSize(12);
            label.setTextColor(ContextCompat.getColor(requireContext(), R.color.ai_on_surface_muted));
            row.addView(label);

            TextView val = new TextView(requireContext());
            val.setText(String.valueOf(entry.value));
            val.setTextSize(12);
            val.setTextColor(PIE_COLORS[i % PIE_COLORS.length]);
            row.addView(val);

            legendContainer.addView(row);
        }
    }

    private void showUploadDestinationDialog() {
        pendingUploadDestination = DESTINATION_CURRENT_WORK;
        openFileSelector();
    }

    private void openFileSelector() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("*/*");
        intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                "*/*",
                "application/zip",
                "application/x-zip-compressed",
                "application/octet-stream",
                "application/pdf",
                "image/*",
                "video/*",
                "audio/*",
                "text/*"
        });
        selectFileLauncher.launch(intent);
    }

    private File createTempFile() throws IOException {
        String timeStamp = new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.getDefault()).format(new Date());
        File storageDir = requireActivity().getExternalFilesDir(Environment.DIRECTORY_DOCUMENTS);
        if (storageDir == null) {
            storageDir = requireActivity().getCacheDir();
        }
        return File.createTempFile("temp_" + timeStamp, ".tmp", storageDir);
    }

    private void copyFileToTemp(Uri uri, File destFile) throws IOException {
        try (InputStream is = requireActivity().getContentResolver().openInputStream(uri);
             FileOutputStream os = new FileOutputStream(destFile)) {
            if (is == null) {
                throw new IOException("无法打开输入流");
            }
            byte[] buf = new byte[4096];
            int len;
            while ((len = is.read(buf)) != -1) {
                os.write(buf, 0, len);
            }
            os.flush();
        }
    }

    private String getOriginalFileName() {
        if (selectedFileUri == null) {
            return "upload_file";
        }

        Cursor cursor = null;
        try {
            cursor = requireActivity().getContentResolver().query(
                    selectedFileUri,
                    new String[]{OpenableColumns.DISPLAY_NAME},
                    null,
                    null,
                    null
            );
            if (cursor != null && cursor.moveToFirst()) {
                int columnIndex = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (columnIndex >= 0) {
                    String displayName = cursor.getString(columnIndex);
                    if (displayName != null && !displayName.trim().isEmpty()) {
                        return displayName.trim();
                    }
                }
            }
        } catch (Exception e) {
            Log.w(TAG, "读取文件名失败", e);
        } finally {
            if (cursor != null) {
                cursor.close();
            }
        }

        String fallback = selectedFileUri.getLastPathSegment();
        if (fallback != null && !fallback.trim().isEmpty()) {
            int slash = fallback.lastIndexOf('/');
            return slash >= 0 ? fallback.substring(slash + 1) : fallback;
        }
        return "upload_file";
    }

    private void uploadFile() {
        if (selectedFile == null || !selectedFile.exists()) {
            Toast.makeText(requireContext(), "请先选择文件", Toast.LENGTH_SHORT).show();
            return;
        }

        final String uploadDestination = pendingUploadDestination;
        Toast.makeText(
                requireContext(),
                "正在提交到主系统仓库审核...",
                Toast.LENGTH_SHORT
        ).show();

        RequestBody body = RequestBody.create(MediaType.parse("application/octet-stream"), selectedFile);
        MultipartBody.Part part = MultipartBody.Part.createFormData("file", getOriginalFileName(), body);
        RequestBody destination = RequestBody.create(MediaType.parse("text/plain"), uploadDestination);

        ApiClient.getTransferApiService(requireContext()).uploadMobileFile(part, destination)
                .enqueue(new Callback<ResponseBody>() {
                    @Override
                    public void onResponse(Call<ResponseBody> call, Response<ResponseBody> response) {
                        cleanupSelectedFile();
                        if (!isAdded()) {
                            return;
                        }
                        try {
                            String raw = response.body() != null
                                    ? response.body().string()
                                    : (response.errorBody() != null ? response.errorBody().string() : "");
                            JSONObject obj = raw == null || raw.trim().isEmpty()
                                    ? new JSONObject()
                                    : new JSONObject(raw);
                            boolean ok = response.isSuccessful() && obj.optBoolean("success", response.isSuccessful());
                            if (ok) {
                                Toast.makeText(
                                        requireContext(),
                                        "已提交，等待主系统仓库审核",
                                        Toast.LENGTH_SHORT
                                ).show();
                                loadWorkspaceOverview();
                            } else {
                                String err = firstNonEmpty(
                                        obj.optString("message", ""),
                                        obj.optString("error", ""),
                                        "上传失败: " + response.code()
                                );
                                Toast.makeText(requireContext(), err, Toast.LENGTH_LONG).show();
                            }
                        } catch (Exception e) {
                            Log.e(TAG, "解析上传结果失败", e);
                            Toast.makeText(
                                    requireContext(),
                                    response.isSuccessful() ? "上传完成，但结果解析失败" : ("上传失败: " + response.code()),
                                    Toast.LENGTH_SHORT
                            ).show();
                        }
                    }

                    @Override
                    public void onFailure(Call<ResponseBody> call, Throwable t) {
                        cleanupSelectedFile();
                        if (!isAdded()) {
                            return;
                        }
                        Toast.makeText(requireContext(), "上传失败: " + t.getMessage(), Toast.LENGTH_SHORT).show();
                    }
                });
    }

    private static String firstNonEmpty(String... values) {
        if (values == null) {
            return "";
        }
        for (String value : values) {
            if (value != null && !value.trim().isEmpty()) {
                return value.trim();
            }
        }
        return "";
    }

    private void cleanupSelectedFile() {
        if (selectedFile != null && selectedFile.exists()) {
            selectedFile.delete();
        }
        selectedFile = null;
        selectedFileUri = null;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
