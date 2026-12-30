package com.example.ai_receiver.ui.filemanager;

import android.app.AlertDialog;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.ContextCompat;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import com.example.ai_receiver.R;
import com.example.ai_receiver.adapter.FileListAdapter;
import com.example.ai_receiver.api.ApiClient;
import com.example.ai_receiver.data.workspace.WorkspaceModels;
import com.example.ai_receiver.data.workspace.WorkspaceRepository;
import com.google.android.material.progressindicator.CircularProgressIndicator;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

public class FileListActivity extends AppCompatActivity {

    private static final String TAG = "FileListActivity";
    private static final String SCOPE_LIBRARY = "library";
    private static final String SCOPE_CURRENT_WORK = "temp";
    private static final String PREFS_NAME = "AppSettings";
    private static final String PREF_LAST_FILE_CARDS = "LAST_FILE_CARDS";

    private RecyclerView fileRecyclerView;
    private FileListAdapter adapter;
    private CircularProgressIndicator loadingProgress;
    private TextView emptyText;
    private LinearLayout emptyContainer;
    private LinearLayout scopeChipContainer;
    private EditText searchInput;
    private TextView currentDirButton;
    private TextView fileCountBadge;

    private String currentScope = SCOPE_LIBRARY;
    private String currentDir = ".";
    private boolean showingSearchResults = false;
    private String currentSearch = "";
    private final List<String> directories = new ArrayList<>();
    private WorkspaceRepository workspaceRepository;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_file_list);
        workspaceRepository = new WorkspaceRepository(this);

        fileRecyclerView = findViewById(R.id.fileRecyclerView);
        loadingProgress = findViewById(R.id.loadingProgress);
        emptyText = findViewById(R.id.emptyText);
        emptyContainer = findViewById(R.id.emptyContainer);
        scopeChipContainer = findViewById(R.id.scopeChipContainer);
        searchInput = findViewById(R.id.searchInput);
        currentDirButton = findViewById(R.id.currentDirButton);
        fileCountBadge = findViewById(R.id.fileCountBadge);
        ImageView btnBack = findViewById(R.id.btnBack);

        btnBack.setOnClickListener(v -> finish());

        adapter = new FileListAdapter();
        adapter.setOnFileClickListener(this::onFileClick);
        setupSearchAndDirectoryControls();
        fileRecyclerView.setLayoutManager(new LinearLayoutManager(this));
        fileRecyclerView.setAdapter(adapter);

        buildScopeChips();
        if (!showStoredFileCards()) {
            loadFiles(".");
        }
    }

    private void loadFiles(String dir) {
        showingSearchResults = false;
        currentDir = dir;
        loadingProgress.setVisibility(android.view.View.VISIBLE);
        if (emptyContainer != null) {
            emptyContainer.setVisibility(android.view.View.GONE);
        }

        workspaceRepository.listFiles(currentScope, dir, 400, currentSearch.isEmpty() ? null : currentSearch, result -> {
            loadingProgress.setVisibility(android.view.View.GONE);
            if (!result.isSuccess()) {
                showEmpty(result.getErrorMessage());
                return;
            }
            List<FileListAdapter.FileItem> fileItems = new ArrayList<>();
            for (WorkspaceModels.FileItem item : result.getData().items) {
                fileItems.add(new FileListAdapter.FileItem(
                        item.path,
                        item.name,
                        item.directory,
                        item.size,
                        item.modifiedAt,
                        item.category,
                        item.summary,
                        item.canArchive
                ));
            }
            adapter.setData(fileItems);
            String countPrefix = currentSearch.isEmpty() ? scopeLabel(currentScope) : scopeLabel(currentScope) + " · 搜索";
            fileCountBadge.setText(countPrefix + " · " + fileItems.size() + " 个文件");
            if (fileItems.isEmpty()) {
                showEmpty(currentSearch.isEmpty() ? "当前范围暂无文件" : "没有匹配的文件");
            } else if (emptyContainer != null) {
                emptyContainer.setVisibility(android.view.View.GONE);
            }
            directories.clear();
            directories.add(".");
            for (String directory : result.getData().directories) {
                if (directory != null && !directory.isEmpty() && !".".equals(directory) && !directories.contains(directory)) {
                    directories.add(directory);
                }
            }
            updateDirectoryButton();
        });
    }

    private boolean showStoredFileCards() {
        SharedPreferences preferences = getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        String raw = preferences.getString(PREF_LAST_FILE_CARDS, "");
        if (raw == null || raw.trim().isEmpty()) {
            return false;
        }

        try {
            JSONObject data = new JSONObject(raw);
            JSONArray cards = data.optJSONArray("cards");
            if (cards == null || cards.length() == 0) {
                return false;
            }

            List<FileListAdapter.FileItem> fileItems = new ArrayList<>();
            for (int i = 0; i < cards.length(); i++) {
                JSONObject card = cards.getJSONObject(i);
                String path = firstNonEmpty(
                        card.optString("file_path", ""),
                        card.optString("path", ""),
                        card.optString("download_path", "")
                );
                String name = firstNonEmpty(
                        card.optString("file_name", ""),
                        card.optString("title", ""),
                        lastPathSegment(path)
                );
                if (path.isEmpty() && name.isEmpty()) {
                    continue;
                }
                String description = firstNonEmpty(
                        card.optString("summary", ""),
                        card.optString("use_case", ""),
                        card.optString("description", "")
                );
                fileItems.add(new FileListAdapter.FileItem(
                        path,
                        name,
                        parentPath(path),
                        0,
                        "",
                        firstNonEmpty(card.optString("category", ""), inferCategory(name, path)),
                        description,
                        card.optBoolean("can_archive", false) || path.replace("\\", "/").startsWith("temp/") || path.replace("\\", "/").startsWith("current_work/")
                ));
            }

            if (fileItems.isEmpty()) {
                return false;
            }

            showingSearchResults = true;
            loadingProgress.setVisibility(android.view.View.GONE);
            if (emptyContainer != null) {
                emptyContainer.setVisibility(android.view.View.GONE);
            }
            adapter.setData(fileItems);
            fileCountBadge.setText("最新检索 · " + fileItems.size() + " 个文件");
            directories.clear();
            buildScopeChips();
            updateDirectoryButton();
            return true;
        } catch (Exception e) {
            Log.e(TAG, "解析检索文件卡片失败", e);
            return false;
        }
    }

    private boolean hasStoredFileCards() {
        SharedPreferences preferences = getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        String raw = preferences.getString(PREF_LAST_FILE_CARDS, "");
        return raw != null && raw.contains("\"cards\"");
    }

    private String firstNonEmpty(String... values) {
        for (String value : values) {
            if (value != null && !value.trim().isEmpty()) {
                return value.trim();
            }
        }
        return "";
    }

    private String lastPathSegment(String path) {
        String normalized = path == null ? "" : path.replace("\\", "/");
        int index = normalized.lastIndexOf('/');
        return index >= 0 ? normalized.substring(index + 1) : normalized;
    }

    private String parentPath(String path) {
        String normalized = path == null ? "" : path.replace("\\", "/");
        int index = normalized.lastIndexOf('/');
        if (index <= 0) {
            return ".";
        }
        return normalized.substring(0, index);
    }

    private String inferCategory(String name, String path) {
        String text = (name + " " + path).toLowerCase();
        String suffix = "";
        int dot = text.lastIndexOf('.');
        if (dot >= 0 && dot < text.length() - 1) {
            suffix = text.substring(dot + 1).trim();
        }
        switch (suffix) {
            case "png":
            case "jpg":
            case "jpeg":
            case "gif":
            case "webp":
                return "图片";
            case "xlsx":
            case "xls":
            case "csv":
                return "表格";
            case "py":
            case "js":
            case "ts":
            case "vue":
            case "java":
            case "kt":
            case "json":
            case "yaml":
            case "yml":
                return "代码文件";
            case "mp3":
            case "wav":
            case "m4a":
                return "音频";
            case "mp4":
            case "mov":
            case "mkv":
                return "视频";
            case "pdf":
            case "doc":
            case "docx":
            case "ppt":
            case "pptx":
            case "txt":
            case "md":
                return "文档";
            default:
                return "其他";
        }
    }

    private void showEmpty(String text) {
        if (emptyContainer != null) {
            emptyContainer.setVisibility(android.view.View.VISIBLE);
        }
        if (emptyText != null) {
            emptyText.setText(text);
        }
    }

    private void buildScopeChips() {
        scopeChipContainer.removeAllViews();
        if (hasStoredFileCards()) {
            scopeChipContainer.addView(createChip("最新检索", showingSearchResults, this::showStoredFileCards));
        }
        scopeChipContainer.addView(createChip("资料库", !showingSearchResults && SCOPE_LIBRARY.equals(currentScope), () -> switchScope(SCOPE_LIBRARY)));
        scopeChipContainer.addView(createChip("待审核", !showingSearchResults && SCOPE_CURRENT_WORK.equals(currentScope), () -> switchScope(SCOPE_CURRENT_WORK)));
    }

    private void updateDirectoryButton() {
        if (currentDirButton == null) {
            return;
        }
        if (showingSearchResults) {
            currentDirButton.setText("目录：最新检索结果");
            return;
        }
        currentDirButton.setText("目录：" + (".".equals(currentDir) ? "全部" : currentDir));
    }

    private void showDirectoryDialog() {
        if (showingSearchResults) {
            showingSearchResults = false;
            buildScopeChips();
            loadFiles(".");
            return;
        }
        if (directories.isEmpty()) {
            Toast.makeText(this, "暂无可选目录", Toast.LENGTH_SHORT).show();
            return;
        }
        String[] labels = new String[directories.size()];
        int checked = 0;
        for (int i = 0; i < directories.size(); i++) {
            String dir = directories.get(i);
            labels[i] = ".".equals(dir) ? "全部" : dir;
            if (dir.equals(currentDir)) {
                checked = i;
            }
        }
        new AlertDialog.Builder(this)
                .setTitle("选择目录")
                .setSingleChoiceItems(labels, checked, (dialog, which) -> {
                    dialog.dismiss();
                    loadFiles(directories.get(which));
                })
                .setNegativeButton("取消", null)
                .show();
    }

    private TextView createChip(String label, boolean selected, Runnable action) {
        TextView chip = new TextView(this);
        chip.setText(label);
        chip.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        chip.setPadding(dp(14), dp(8), dp(14), dp(8));
        chip.setMinHeight(dp(44));
        chip.setGravity(Gravity.CENTER);

        if (selected) {
            chip.setBackgroundResource(R.drawable.file_chip_selected);
            chip.setTextColor(ContextCompat.getColor(this, R.color.ai_on_primary_container));
        } else {
            chip.setBackgroundResource(R.drawable.file_chip_normal);
            chip.setTextColor(ContextCompat.getColor(this, R.color.ai_on_surface_muted));
        }

        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
        );
        params.setMarginEnd(dp(8));
        chip.setLayoutParams(params);
        chip.setOnClickListener(v -> action.run());
        return chip;
    }

    private void switchScope(String scope) {
        if (scope.equals(currentScope) && !showingSearchResults) {
            return;
        }
        showingSearchResults = false;
        currentScope = scope;
        currentDir = ".";
        currentSearch = "";
        if (searchInput != null) {
            searchInput.setText("");
        }
        buildScopeChips();
        loadFiles(".");
    }

    private void onFileClick(FileListAdapter.FileItem item) {
        new AlertDialog.Builder(this)
                .setTitle("下载文件")
                .setMessage("是否下载 “" + item.name + "”？")
                .setPositiveButton("下载", (d, w) -> downloadFile(item))
                .setNegativeButton("取消", null)
                .show();
    }

    private void downloadFile(FileListAdapter.FileItem item) {
        if (item == null || item.path == null || item.path.trim().isEmpty()) {
            Toast.makeText(this, "文件路径为空", Toast.LENGTH_SHORT).show();
            return;
        }
        EditText passwordInput = new EditText(this);
        passwordInput.setHint("主系统登录密码");
        passwordInput.setSingleLine(true);
        passwordInput.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        int padding = dp(20);
        LinearLayout wrapper = new LinearLayout(this);
        wrapper.setPadding(padding, dp(6), padding, 0);
        wrapper.addView(passwordInput, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
        ));
        AlertDialog dialog = new AlertDialog.Builder(this)
                .setTitle("验证下载")
                .setMessage("请输入与主系统登录相同的密码")
                .setView(wrapper)
                .setNegativeButton("取消", null)
                .setPositiveButton("验证并下载", null)
                .create();
        dialog.setOnShowListener(ignored -> dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            String password = passwordInput.getText() == null ? "" : passwordInput.getText().toString();
            if (password.isEmpty()) {
                passwordInput.setError("请输入登录密码");
                return;
            }
            dialog.dismiss();
            authorizeAndDownload(item, password);
        }));
        dialog.show();
    }

    private void authorizeAndDownload(FileListAdapter.FileItem item, String password) {
        Toast.makeText(this, "正在验证下载权限", Toast.LENGTH_SHORT).show();
        Map<String, String> body = new HashMap<>();
        body.put("path", item.path);
        body.put("password", password);
        ApiClient.getApiService(this).authorizeWorkspaceDownload(body)
                .enqueue(new Callback<ResponseBody>() {
                    @Override
                    public void onResponse(Call<ResponseBody> call, Response<ResponseBody> response) {
                        try {
                            String raw = response.body() != null
                                    ? response.body().string()
                                    : (response.errorBody() != null ? response.errorBody().string() : "");
                            JSONObject obj = raw == null || raw.trim().isEmpty() ? new JSONObject() : new JSONObject(raw);
                            String ticket = obj.optString("ticket", "");
                            if (!response.isSuccessful() || ticket.isEmpty()) {
                                String error = firstNonEmpty(obj.optString("error", ""), obj.optString("message", ""), "下载验证失败");
                                Toast.makeText(FileListActivity.this, error, Toast.LENGTH_SHORT).show();
                                return;
                            }
                            performDownload(item, ticket);
                        } catch (Exception error) {
                            Toast.makeText(FileListActivity.this, "下载验证失败", Toast.LENGTH_SHORT).show();
                        }
                    }

                    @Override
                    public void onFailure(Call<ResponseBody> call, Throwable t) {
                        Toast.makeText(FileListActivity.this, "下载验证失败: " + t.getMessage(), Toast.LENGTH_SHORT).show();
                    }
                });
    }

    private void performDownload(FileListAdapter.FileItem item, String ticket) {
        Toast.makeText(this, "正在下载: " + item.name, Toast.LENGTH_SHORT).show();

        ApiClient.getDownloadApiService(this).downloadWorkspaceFile(item.path, ticket)
                .enqueue(new Callback<ResponseBody>() {
                    @Override
                    public void onResponse(Call<ResponseBody> call, Response<ResponseBody> response) {
                        if (!response.isSuccessful() || response.body() == null) {
                            String err = readErrorBody(response);
                            Toast.makeText(
                                    FileListActivity.this,
                                    err.isEmpty() ? ("下载失败: " + response.code()) : err,
                                    Toast.LENGTH_SHORT
                            ).show();
                            return;
                        }
                        final ResponseBody body = response.body();
                        final String mime = response.headers().get("Content-Type");
                        new Thread(() -> {
                            try {
                                String savedPath = saveToDownloads(body, item.name, mime);
                                runOnUiThread(() -> Toast.makeText(
                                        FileListActivity.this,
                                        "已保存到: " + savedPath,
                                        Toast.LENGTH_LONG
                                ).show());
                            } catch (Exception e) {
                                Log.e(TAG, "保存下载文件失败", e);
                                runOnUiThread(() -> Toast.makeText(
                                        FileListActivity.this,
                                        "保存失败: " + e.getMessage(),
                                        Toast.LENGTH_SHORT
                                ).show());
                            } finally {
                                body.close();
                            }
                        }, "warehouse-download").start();
                    }

                    @Override
                    public void onFailure(Call<ResponseBody> call, Throwable t) {
                        Toast.makeText(FileListActivity.this, "下载失败: " + t.getMessage(), Toast.LENGTH_SHORT).show();
                    }
                });
    }

    private String readErrorBody(Response<ResponseBody> response) {
        try {
            ResponseBody errBody = response.errorBody();
            if (errBody == null) {
                return "";
            }
            String raw = errBody.string();
            JSONObject obj = new JSONObject(raw);
            return firstNonEmpty(obj.optString("message", ""), obj.optString("error", ""));
        } catch (Exception ignored) {
            return "";
        }
    }

    private void setupSearchAndDirectoryControls() {
        if (currentDirButton != null) {
            currentDirButton.setOnClickListener(v -> showDirectoryDialog());
        }
        if (searchInput == null) {
            return;
        }
        searchInput.setOnEditorActionListener((v, actionId, event) -> {
            applySearch(v.getText().toString());
            return true;
        });
        searchInput.addTextChangedListener(new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence s, int start, int count, int after) {}

            @Override
            public void onTextChanged(CharSequence s, int start, int before, int count) {}

            @Override
            public void afterTextChanged(Editable s) {
                String next = s == null ? "" : s.toString().trim();
                if (next.isEmpty() && !currentSearch.isEmpty()) {
                    applySearch("");
                }
            }
        });
    }

    private void applySearch(String keyword) {
        String next = keyword == null ? "" : keyword.trim();
        if (next.equals(currentSearch) && !showingSearchResults) {
            return;
        }
        showingSearchResults = false;
        currentSearch = next;
        buildScopeChips();
        loadFiles(currentDir);
    }

    private String saveToDownloads(ResponseBody body, String fileName, String contentType) throws Exception {
        String safeName = (fileName == null || fileName.trim().isEmpty()) ? "download_file" : fileName.trim();
        String mime = resolveMimeType(safeName, contentType);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ContentResolver resolver = getContentResolver();
            ContentValues values = new ContentValues();
            values.put(MediaStore.Downloads.DISPLAY_NAME, safeName);
            values.put(MediaStore.Downloads.MIME_TYPE, mime);
            values.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/Chaco");
            android.net.Uri uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
            if (uri != null) {
                try (InputStream is = body.byteStream(); OutputStream os = resolver.openOutputStream(uri)) {
                    if (os == null) {
                        throw new IllegalStateException("无法打开下载目录输出流");
                    }
                    copyStream(is, os);
                }
                return Environment.DIRECTORY_DOWNLOADS + "/Chaco/" + safeName;
            }
        }

        File downloadDir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
        if (downloadDir == null || (!downloadDir.exists() && !downloadDir.mkdirs())) {
            downloadDir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
        }
        if (downloadDir == null) {
            downloadDir = getFilesDir();
        }
        if (!downloadDir.exists()) {
            downloadDir.mkdirs();
        }
        File target = uniqueFile(downloadDir, safeName);
        try (InputStream is = body.byteStream(); FileOutputStream fos = new FileOutputStream(target)) {
            copyStream(is, fos);
        }
        return target.getAbsolutePath();
    }

    private String resolveMimeType(String fileName, String contentType) {
        if (contentType != null && !contentType.trim().isEmpty()) {
            String base = contentType.split(";")[0].trim();
            if (!base.isEmpty()
                    && !"application/octet-stream".equalsIgnoreCase(base)
                    && !base.toLowerCase().startsWith("text/html")) {
                return base;
            }
        }
        String lower = fileName == null ? "" : fileName.toLowerCase();
        if (lower.endsWith(".zip")) return "application/zip";
        if (lower.endsWith(".rar")) return "application/vnd.rar";
        if (lower.endsWith(".7z")) return "application/x-7z-compressed";
        if (lower.endsWith(".pdf")) return "application/pdf";
        if (lower.endsWith(".png")) return "image/png";
        if (lower.endsWith(".jpg") || lower.endsWith(".jpeg")) return "image/jpeg";
        if (lower.endsWith(".mp4")) return "video/mp4";
        if (lower.endsWith(".mp3")) return "audio/mpeg";
        if (lower.endsWith(".txt") || lower.endsWith(".md")) return "text/plain";
        return "application/octet-stream";
    }

    private File uniqueFile(File directory, String fileName) {
        File target = new File(directory, fileName);
        int counter = 1;
        String stem = fileName.contains(".") ? fileName.substring(0, fileName.lastIndexOf('.')) : fileName;
        String ext = fileName.contains(".") ? fileName.substring(fileName.lastIndexOf('.')) : "";
        while (target.exists()) {
            target = new File(directory, stem + "_" + counter + ext);
            counter++;
        }
        return target;
    }

    private void copyStream(InputStream is, OutputStream os) throws Exception {
        byte[] buf = new byte[8192];
        int len;
        while ((len = is.read(buf)) != -1) {
            os.write(buf, 0, len);
        }
        os.flush();
    }

    private String scopeLabel(String scope) {
        if (SCOPE_CURRENT_WORK.equals(scope)) {
            return "待审核区";
        }
        return "资料库";
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
