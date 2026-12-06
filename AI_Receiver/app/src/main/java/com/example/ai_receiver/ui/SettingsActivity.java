package com.example.ai_receiver.ui;


import android.content.SharedPreferences;

import android.os.Bundle;
import android.provider.Settings;
import android.util.Log;
import android.webkit.WebView;
import android.widget.Button;
import android.net.Uri;

import android.widget.EditText;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.appcompat.app.AppCompatActivity;

import com.example.ai_receiver.BuildConfig;
import com.example.ai_receiver.R;
import com.example.ai_receiver.api.ApiClient;
import com.example.ai_receiver.api.ApiService;
import com.example.ai_receiver.network.ServerSettings;
import com.example.ai_receiver.utils.AvatarStore;
import com.google.android.material.textfield.TextInputEditText;
import com.google.android.material.imageview.ShapeableImageView;
import com.google.android.material.button.MaterialButton;

import java.util.HashMap;
import java.util.Map;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;


public class SettingsActivity extends AppCompatActivity {

    private EditText editTextBaseUrl;
    private Button saveButton;
    private Switch switchTimeTrigger;
    private TextInputEditText etDailyExpense;
    private TextInputEditText etLifeIngestToken;
    private TextView textViewExplanation;

    private ShapeableImageView assistantAvatarPreview;
    private MaterialButton pickAvatarButton;
    private MaterialButton clearAvatarButton;
    private ActivityResultLauncher<String[]> pickAvatarLauncher;

    private static final int REQUEST_CODE_SCREEN_CAPTURE = 100;
    private static final int REQUEST_CODE_OVERLAY_PERMISSION = 101;

    private void refreshAvatarPreview() {
        if (assistantAvatarPreview != null) {
            AvatarStore.applyAssistantAvatar(assistantAvatarPreview, R.drawable.ic_ai_assistant, 10);
        }
        if (clearAvatarButton != null) {
            clearAvatarButton.setEnabled(AvatarStore.hasAssistantAvatar(this));
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_settings);
        findViewById(R.id.settingsBackButton).setOnClickListener(v -> finish());

        assistantAvatarPreview = findViewById(R.id.assistantAvatarPreview);
        pickAvatarButton = findViewById(R.id.pickAvatarButton);
        clearAvatarButton = findViewById(R.id.clearAvatarButton);

        pickAvatarLauncher = registerForActivityResult(new ActivityResultContracts.OpenDocument(), (Uri uri) -> {
            if (uri == null) {
                return;
            }

            pickAvatarButton.setEnabled(false);
            clearAvatarButton.setEnabled(false);

            new Thread(() -> {
                boolean ok = AvatarStore.saveAssistantAvatarFromUri(this, uri);
                runOnUiThread(() -> {
                    pickAvatarButton.setEnabled(true);
                    refreshAvatarPreview();
                    Toast.makeText(getApplicationContext(), ok ? "头像已更新" : "头像更新失败", Toast.LENGTH_SHORT).show();
                });
            }).start();
        });

        pickAvatarButton.setOnClickListener(v -> pickAvatarLauncher.launch(new String[]{"image/*"}));
        clearAvatarButton.setOnClickListener(v -> {
            AvatarStore.clearAssistantAvatar(this);
            refreshAvatarPreview();
            Toast.makeText(getApplicationContext(), "已恢复默认头像", Toast.LENGTH_SHORT).show();
        });
        refreshAvatarPreview();

        editTextBaseUrl = findViewById(R.id.editTextBaseUrl);
        saveButton = findViewById(R.id.saveButton);
        switchTimeTrigger = findViewById(R.id.switch_time_trigger);
        etDailyExpense = findViewById(R.id.etDailyExpense);
        etLifeIngestToken = findViewById(R.id.etLifeIngestToken);
        textViewExplanation = findViewById(R.id.textViewExplanation);
        // 读取已保存的 BASE_URL 和 时间触发开关状态
        SharedPreferences preferences = getSharedPreferences("AppSettings", MODE_PRIVATE);
        String savedBaseUrl = ServerSettings.getConnectUrl(this);
        boolean isTimeTriggerEnabled = preferences.getBoolean("TIME_TRIGGER_ENABLED", true);
        
        editTextBaseUrl.setText(savedBaseUrl);
        switchTimeTrigger.setChecked(isTimeTriggerEnabled);
        textViewExplanation.setText("填入电脑的 IP 地址（例如：192.168.1.100）");

        etLifeIngestToken.setText(ServerSettings.getLifeIngestToken(this));
        
        // 加载阈值设置
        loadThresholdSettings();

        saveButton.setOnClickListener(v -> {
            String baseUrl = editTextBaseUrl.getText().toString().trim();
            
            final String finalBaseUrl;
            try {
                finalBaseUrl = com.example.ai_receiver.network.ServerEndpoint.normalizeConnectUrl(baseUrl);
            } catch (IllegalArgumentException exception) {
                editTextBaseUrl.setError(exception.getMessage());
                return;
            }
            if (!BuildConfig.DEBUG && finalBaseUrl.startsWith("http://")) {
                editTextBaseUrl.setError("发布版仅支持 HTTPS 服务器地址");
                return;
            }
            
            Log.d("BaseUrl", "Final URL: " + finalBaseUrl);
            // 保存 BASE_URL 到 SharedPreferences
            SharedPreferences.Editor editor = preferences.edit();
            ServerSettings.saveConnectUrl(editor, finalBaseUrl);
            editor.putBoolean("TIME_TRIGGER_ENABLED", switchTimeTrigger.isChecked());
            
            if (!ServerSettings.saveLifeIngestToken(
                    this,
                    etLifeIngestToken.getText() == null ? "" : etLifeIngestToken.getText().toString()
            )) {
                Toast.makeText(this, "生活数据访问令牌保存失败", Toast.LENGTH_LONG).show();
                return;
            }
            
            editor.apply();  // 异步保存

            // 保存阈值设置
            saveThresholdSettings();

            Toast.makeText(getApplicationContext(), "设置保存成功", Toast.LENGTH_SHORT).show();
        });
    }

    /**
     * 加载阈值设置
     */
    private void loadThresholdSettings() {
        ApiService apiService = ApiClient.getApiService(this);
        if (apiService != null) {
            Call<Map<String, Object>> call = apiService.getThresholds();
            call.enqueue(new Callback<Map<String, Object>>() {
                @Override
                public void onResponse(Call<Map<String, Object>> call, Response<Map<String, Object>> response) {
                    if (response.isSuccessful() && response.body() != null) {
                        try {
                            Map<String, Object> body = response.body();
                            Object payload = body.get("data");
                            Map<String, Object> data = payload instanceof Map
                                    ? (Map<String, Object>) payload
                                    : body;
                            // 设置当前值
                            if (data.containsKey("daily_expense")) {
                                etDailyExpense.setText(String.valueOf(data.get("daily_expense")));
                            }
                        } catch (Exception e) {
                            e.printStackTrace();
                            Toast.makeText(SettingsActivity.this, "解析阈值数据失败", Toast.LENGTH_SHORT).show();
                        }
                    }
                }

                @Override
                public void onFailure(Call<Map<String, Object>> call, Throwable t) {
                    Toast.makeText(SettingsActivity.this, "获取阈值设置失败: " + t.getMessage(), Toast.LENGTH_SHORT).show();
                }
            });
        }
    }
    /**
     * 保存阈值设置
     */
    private void saveThresholdSettings() {
        ApiService apiService = ApiClient.getApiService(this);
        if (apiService != null) {
            String dailyExpense = etDailyExpense.getText().toString();
            // 验证输入
            if (dailyExpense.isEmpty()) {
                Toast.makeText(this, "请填写每日消费阈值", Toast.LENGTH_SHORT).show();
                return;
            }

            // 创建新的阈值对象
            Map<String, Object> newThresholds = new HashMap<>();
            newThresholds.put("daily_expense", Float.parseFloat(dailyExpense));

            Call<Map<String, Object>> call = apiService.saveThresholds(newThresholds);
            call.enqueue(new Callback<Map<String, Object>>() {
                @Override
                public void onResponse(Call<Map<String, Object>> call, Response<Map<String, Object>> response) {
                    if (response.isSuccessful() && response.body() != null) {
                        try {
                            Map<String, Object> data = response.body();
                            if ("success".equals(data.get("status"))) {
                                Log.d("SettingsActivity", "阈值设置已保存");
                            } else {
                                Log.e("SettingsActivity", "保存阈值设置失败: " + data.get("message"));
                            }
                        } catch (Exception e) {
                            e.printStackTrace();
                            Log.e("SettingsActivity", "解析响应数据失败");
                        }
                    } else {
                        Log.e("SettingsActivity", "保存阈值设置失败");
                    }
                }

                @Override
                public void onFailure(Call<Map<String, Object>> call, Throwable t) {
                    Log.e("SettingsActivity", "保存阈值设置失败: " + t.getMessage());
                }
            });
        }
    }

//    private void checkOverlayPermissionAndStartCapture() {
//        // 检查悬浮窗权限
//        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && !Settings.canDrawOverlays(this)) {
//            Intent intent = new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
//                    Uri.parse("package:" + getPackageName()));
//            startActivityForResult(intent, REQUEST_CODE_OVERLAY_PERMISSION);
//            Toast.makeText(this, "请授予悬浮窗权限", Toast.LENGTH_LONG).show();
//        } else {
//            // 请求屏幕捕获权限
//            MediaProjectionManager projectionManager = (MediaProjectionManager)
//                    getSystemService(Context.MEDIA_PROJECTION_SERVICE);
//            startActivityForResult(projectionManager.createScreenCaptureIntent(), REQUEST_CODE_SCREEN_CAPTURE);
//        }
//    }
//
//    @Override
//    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
//        super.onActivityResult(requestCode, resultCode, data);
//
//        if (requestCode == REQUEST_CODE_OVERLAY_PERMISSION) {
//            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && Settings.canDrawOverlays(this)) {
//                checkOverlayPermissionAndStartCapture();
//            } else {
//                Toast.makeText(this, "需要悬浮窗权限才能使用此功能", Toast.LENGTH_SHORT).show();
//            }
//        } else if (requestCode == REQUEST_CODE_SCREEN_CAPTURE && resultCode == RESULT_OK && data != null) {
//            // 启动悬浮窗服务
//            Intent intent = new Intent(this, FloatingWindowService.class);
//            intent.putExtra("resultCode", resultCode);
//            intent.putExtra("data", data);
//            startService(intent);
//
//            // 提示用户悬浮窗已启动
//            Toast.makeText(this, "悬浮窗已启动，可以返回桌面使用", Toast.LENGTH_LONG).show();
//        }
//    }

    private void showUrlWithRequest(String url) {
        Toast.makeText(this, url, Toast.LENGTH_LONG).show();
    }
    
    /**
     * 向服务器发送时间触发开关状态
     * @param isEnabled 开关状态
     */
    private void updateTimeTriggerSetting(boolean isEnabled) {
        ApiService apiService = ApiClient.getApiService(this);
        if (apiService != null) {
            // 构造请求数据
            Map<String, Object> requestData = new HashMap<>();
            requestData.put("time_trigger_enabled", isEnabled);
            
            // 发送请求
            requestData.putAll(getCurrentThresholdValues());
            Call<Map<String, Object>> call = apiService.saveThresholds(requestData);
            call.enqueue(new Callback<Map<String, Object>>() {
                @Override
                public void onResponse(Call<Map<String, Object>> call, Response<Map<String, Object>> response) {
                    if (response.isSuccessful()) {
                        Log.d("SettingsActivity", "时间触发开关状态更新成功: " + isEnabled);
                    } else {
                        Log.e("SettingsActivity", "时间触发开关状态更新失败: " + response.message());
                    }
                }

                @Override
                public void onFailure(Call<Map<String, Object>> call, Throwable t) {
                    Log.e("SettingsActivity", "时间触发开关状态更新失败: " + t.getMessage());
                }
            });
        }
    }

    /**
     * 获取当前界面中的阈值数值
     */
    private Map<String, Object> getCurrentThresholdValues() {
        Map<String, Object> values = new HashMap<>();
        try {
            String dailyExpense = etDailyExpense.getText().toString();
            if (!dailyExpense.isEmpty()) {
                values.put("daily_expense", Float.parseFloat(dailyExpense));
            }
        } catch (NumberFormatException e) {
            e.printStackTrace();
        }
        return values;
    }
}



