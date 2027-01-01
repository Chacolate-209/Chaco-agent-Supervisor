package com.example.ai_receiver.ui;


import android.content.SharedPreferences;

import android.os.Bundle;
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

    private Boolean loadedTrigger;
    private String loadedExpense = "";
    private int loadGeneration;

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
        SharedPreferences preferences = getSharedPreferences(ServerSettings.PREFERENCES_NAME, MODE_PRIVATE);
        String savedBaseUrl = ServerSettings.getConnectUrl(this);
        boolean configured = !ServerSettings.UNCONFIGURED.equals(savedBaseUrl);
        editTextBaseUrl.setText(configured ? savedBaseUrl : "");
        textViewExplanation.setText(BuildConfig.DEBUG
                ? "填写主机地址，未指定端口时使用 7000"
                : "填写 HTTPS 地址，未指定端口时使用 7000");
        switchTimeTrigger.setChecked(preferences.getBoolean("TIME_TRIGGER_ENABLED", true));
        String initialToken = ServerSettings.getLifeIngestToken(this, savedBaseUrl);
        etLifeIngestToken.setText(initialToken);
        if (configured) loadThresholdSettings();
        else {
            switchTimeTrigger.setEnabled(false);
            etDailyExpense.setEnabled(false);
        }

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
            
            if (ServerSettings.LEGACY_DEFAULT_CONNECT_URL.equals(finalBaseUrl)
                    || ServerSettings.UNCONFIGURED.equals(finalBaseUrl)) {
                editTextBaseUrl.setError("请填写实际主机地址");
                return;
            }
            boolean switching = !finalBaseUrl.equals(ServerSettings.getConnectUrl(this));
            Map<String, Object> updates = new HashMap<>();
            String expense = String.valueOf(etDailyExpense.getText()).trim();
            if (!switching && !expense.isEmpty() && !expense.equals(loadedExpense)) {
                try {
                    double amount = Double.parseDouble(expense);
                    if (!Double.isFinite(amount) || amount < 0) throw new NumberFormatException();
                    updates.put("daily_expense", amount);
                } catch (NumberFormatException e) {
                    etDailyExpense.setError("请填入有效的非负金额");
                    return;
                }
            }
            boolean trigger = switchTimeTrigger.isChecked();
            if (!switching && loadedTrigger != null && loadedTrigger != trigger) {
                updates.put("time_trigger_enabled", trigger);
            }
            String enteredToken = String.valueOf(etLifeIngestToken.getText()).trim();
            if (switching && enteredToken.equals(ServerSettings.getLifeIngestToken(this,
                    ServerSettings.getConnectUrl(this)))) {
                enteredToken = ServerSettings.tokenForHost(this, finalBaseUrl);
                etLifeIngestToken.setText(enteredToken);
            }
            if (!ServerSettings.saveLifeIngestToken(this, finalBaseUrl, enteredToken)) {
                notifyUser("生活数据访问令牌保存失败");
                return;
            }
            SharedPreferences.Editor editor = preferences.edit();
            ServerSettings.saveConnectUrl(editor, finalBaseUrl);
            if (switching) {
                editor.remove("CHAT_CONVERSATION_ID").remove("CHAT_CONVERSATION_TITLE").remove("LAST_FILE_CARDS");
            }
            editor.putBoolean("TIME_TRIGGER_ENABLED", trigger);
            editor.apply();

            if (switching) {
                // Never write the previous host's thresholds to a new server.
                loadedExpense = "";
                loadedTrigger = null;
                etDailyExpense.setText("");
                notifyUser("主机地址已保存，正在读取新主机设置");
                loadThresholdSettings();
            } else if (updates.isEmpty()) {
                notifyUser("本机设置已保存");
                if (loadedTrigger == null) loadThresholdSettings();
            } else {
                syncThresholds(ApiClient.getApiService(this).saveThresholds(updates), true);
            }
        });
    }

    private void loadThresholdSettings() {
        syncThresholds(ApiClient.getApiService(this).getThresholds(), false);
    }

    private void syncThresholds(Call<Map<String, Object>> call, boolean saving) {
        int generation = ++loadGeneration;
        etDailyExpense.setEnabled(false);
        switchTimeTrigger.setEnabled(false);
        if (saving) saveButton.setEnabled(false);
        call.enqueue(new Callback<Map<String, Object>>() {
            @Override
            public void onResponse(Call<Map<String, Object>> call, Response<Map<String, Object>> response) {
                if (generation != loadGeneration || isDestroyed()) return;
                Map<String, Object> body = response.body();
                if (!response.isSuccessful() || body == null || !"success".equals(body.get("status"))
                        || !(body.get("data") instanceof Map)) {
                    failed();
                    return;
                }
                Map<?, ?> data = (Map<?, ?>) body.get("data");
                if (data.get("daily_expense") instanceof Number) {
                    loadedExpense = String.valueOf(data.get("daily_expense"));
                    etDailyExpense.setText(loadedExpense);
                }
                Object enabled = data.get("time_trigger_enabled");
                loadedTrigger = enabled instanceof Boolean ? (Boolean) enabled : null;
                if (loadedTrigger != null) switchTimeTrigger.setChecked(loadedTrigger);
                finishSync();
                if (saving) notifyUser("主机设置已同步");
            }

            @Override
            public void onFailure(Call<Map<String, Object>> call, Throwable error) {
                if (generation == loadGeneration && !isDestroyed()) failed();
            }

            private void failed() {
                finishSync();
                notifyUser(saving ? "本机设置已保存，主机同步失败" : "未读取到主机设置，请检查地址和网络");
            }
        });
    }

    private void finishSync() {
        saveButton.setEnabled(true);
        etDailyExpense.setEnabled(true);
        switchTimeTrigger.setEnabled(loadedTrigger != null);
    }

    private void notifyUser(String message) {
        Toast.makeText(this, message, Toast.LENGTH_SHORT).show();
    }
}



