package com.example.ai_receiver.service;

import android.app.Notification;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.util.Log;

import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;

import com.example.ai_receiver.MainActivity;
import com.example.ai_receiver.R;
import com.example.ai_receiver.network.ServerEndpoint;
import com.example.ai_receiver.network.ServerSettings;
import com.example.ai_receiver.utils.NotificationHelper;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class NotificationService extends Service {
    private static final int NOTIFICATION_ID = 1000;
    private static final int POPUP_NOTIFICATION_ID = 1001;
    private static final String CHANNEL_ID = "ai_receiver_channel";
    private static final long SSE_RETRY_DELAY_MS = 5000L;
    private static final String TAG = "NotificationService";
    private final String mobileEventsClientId = "notification_" + java.util.UUID.randomUUID();

    private final Handler mainHandler = new Handler(Looper.getMainLooper());

    private ExecutorService executorService;
    private volatile HttpURLConnection sseConnection;
    private final android.content.SharedPreferences.OnSharedPreferenceChangeListener hostListener =
            (preferences, key) -> {
                if (ServerSettings.CONNECT_URL_KEY.equals(key)) disconnectSystemSse();
            };
    private volatile boolean sseWorkerRunning = false;
    private volatile boolean shouldRunSse = true;

    private String currentTitle = "Chaco";
    private String currentMessage = "Chaco...";
    private String currentAffair = "";
    private String currentScheduleId = "";
    private String currentType = "";
    private String currentAgentId = "";
    private String currentConversationId = "";

    @Override
    public void onCreate() {
        super.onCreate();
        Log.d(TAG, "NotificationService onCreate");

        NotificationHelper.createNotificationChannel(this);
        executorService = Executors.newSingleThreadExecutor();
        getSharedPreferences(ServerSettings.PREFERENCES_NAME, MODE_PRIVATE)
                .registerOnSharedPreferenceChangeListener(hostListener);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        Log.d(TAG, "NotificationService onStartCommand");

        startForegroundServiceIfNeeded();
        ensureSystemSseWorker();

        if (intent != null && intent.hasExtra("message")) {
            applyNotificationPayload(
                    intent.getStringExtra("title"),
                    intent.getStringExtra("message"),
                    intent.getStringExtra("affair"),
                    intent.getStringExtra("schedule_id"),
                    false
            );
            updateNotification();
        }

        return START_STICKY;
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public void onDestroy() {
        getSharedPreferences(ServerSettings.PREFERENCES_NAME, MODE_PRIVATE)
                .unregisterOnSharedPreferenceChangeListener(hostListener);
        shouldRunSse = false;
        disconnectSystemSse();
        if (executorService != null) {
            executorService.shutdownNow();
        }
        mainHandler.removeCallbacksAndMessages(null);
        super.onDestroy();
    }

    private void startForegroundServiceIfNeeded() {
        Notification notification = createForegroundNotification();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            startForeground(
                    NOTIFICATION_ID,
                    notification,
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
            );
        } else {
            startForeground(NOTIFICATION_ID, notification);
        }
    }

    private void ensureSystemSseWorker() {
        if (executorService == null || executorService.isShutdown() || sseWorkerRunning) {
            return;
        }

        sseWorkerRunning = true;
        executorService.execute(() -> {
            try {
                while (shouldRunSse) {
                    HttpURLConnection connection = null;
                    try {
                        String sseUrl = buildSystemSseUrl();
                        if (sseUrl.isEmpty()) {
                            sleepBeforeRetry();
                            continue;
                        }

                        connection = (HttpURLConnection) new URL(sseUrl).openConnection();
                        connection.setRequestMethod("GET");
                        connection.setRequestProperty("Accept", "text/event-stream");
                        connection.setDoInput(true);
                        connection.setConnectTimeout(10000);
                        connection.setReadTimeout(0);

                        int responseCode = connection.getResponseCode();
                        if (responseCode != HttpURLConnection.HTTP_OK) {
                            Log.e(TAG, "System SSE connect failed: " + responseCode);
                            sleepBeforeRetry();
                            continue;
                        }

                        sseConnection = connection;
                        if (!shouldRunSse || !sseUrl.equals(buildSystemSseUrl())) continue;
                        try (BufferedReader reader = new BufferedReader(
                                new InputStreamReader(connection.getInputStream()))) {
                            String line;
                            while (shouldRunSse && (line = reader.readLine()) != null) {
                                if (!line.startsWith("data:")) {
                                    continue;
                                }
                                processSystemSseData(line.substring(5).trim());
                            }
                        }
                    } catch (Exception e) {
                        if (shouldRunSse) {
                            Log.e(TAG, "System SSE error", e);
                        }
                    } finally {
                        if (connection != null) {
                            connection.disconnect();
                        }
                        if (sseConnection == connection) {
                            sseConnection = null;
                        }
                    }

                    if (shouldRunSse) {
                        sleepBeforeRetry();
                    }
                }
            } finally {
                sseWorkerRunning = false;
            }
        });
    }

    private void sleepBeforeRetry() {
        try {
            Thread.sleep(SSE_RETRY_DELAY_MS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    private void disconnectSystemSse() {
        HttpURLConnection active = sseConnection;
        if (active != null) {
            active.disconnect();
        }
    }

    private void processSystemSseData(String data) {
        try {
            if (data == null || data.isEmpty() || "Connected".equals(data) || "{}".equals(data)) {
                return;
            }

            JSONObject jsonObject = new JSONObject(data);
            String type = jsonObject.optString("type", "message");
            if ("heartbeat".equals(type)) {
                return;
            }

            String content = jsonObject.optString("data", jsonObject.optString("content", "")).trim();
            if (content.isEmpty()) {
                return;
            }

            String affair = jsonObject.optString("affair", "");
            String scheduleId = jsonObject.optString("schedule_id", "");
            currentType = type;
            currentAgentId = jsonObject.optString("agent_id", "");
            currentConversationId = jsonObject.optString("conversation_id", "");
            boolean keepScheduleContext =
                    "schedule_reminder".equals(type)
                            || "schedule_agent_result".equals(type)
                            || "schedule_proactive".equals(type);

            applyNotificationPayload(
                    resolveNotificationTitle(type),
                    content,
                    affair,
                    scheduleId,
                    keepScheduleContext
            );

            mainHandler.post(() -> {
                updateNotification();
                if (shouldShowPopup(type)) {
                    showPopupNotification(resolveNotificationTitle(type), content, affair, scheduleId);
                }
            });
        } catch (Exception e) {
            Log.e(TAG, "Failed to process system SSE payload", e);
        }
    }

    private void applyNotificationPayload(
            String title,
            String message,
            String affair,
            String scheduleId,
            boolean keepScheduleContext
    ) {
        currentTitle = (title == null || title.trim().isEmpty()) ? "Chaco" : title.trim();
        currentMessage = (message == null || message.trim().isEmpty()) ? "Chaco..." : message.trim();

        if (affair != null && !affair.trim().isEmpty()) {
            currentAffair = affair.trim();
        } else if (!keepScheduleContext) {
            currentAffair = "";
        }

        if (scheduleId != null && !scheduleId.trim().isEmpty()) {
            currentScheduleId = scheduleId.trim();
        } else if (!keepScheduleContext) {
            currentScheduleId = "";
        }
    }

    private String resolveNotificationTitle(String type) {
        if ("schedule_reminder".equals(type)) {
            return "日程提醒";
        }
        if ("schedule_agent_result".equals(type)) {
            return "任务结果";
        }
        if ("schedule_proactive".equals(type)) {
            return "日程通知";
        }
        if ("agent_workbench_result".equals(type)) {
            return "角色任务完成";
        }
        if ("alert".equals(type)) {
            return "系统提示";
        }
        if ("daily_report".equals(type)) {
            return "每日报告";
        }
        return "Chaco";
    }

    private boolean shouldShowPopup(String type) {
        return "schedule_reminder".equals(type)
                || "schedule_agent_result".equals(type)
                || "schedule_proactive".equals(type)
                || "agent_workbench_result".equals(type)
                || "alert".equals(type);
    }

    private String buildSystemSseUrl() {
        try {
            String url = ServerSettings.getConnectUrl(this);
            if (ServerSettings.UNCONFIGURED.equals(url)) return "";
            return ServerEndpoint.mobileEventsUrl(url, mobileEventsClientId);
        } catch (IllegalArgumentException exception) {
            Log.e(TAG, "Invalid server endpoint", exception);
            return "";
        }
    }

    private Notification createForegroundNotification() {
        boolean workbench = "agent_workbench_result".equals(currentType);
        NotificationCompat.Builder builder = new NotificationCompat.Builder(this, CHANNEL_ID)
                .setSmallIcon(R.drawable.ic_notification)
                .setContentTitle(currentTitle)
                .setContentText(getNotificationPreview(currentMessage, 50))
                .setStyle(new NotificationCompat.BigTextStyle().bigText(currentMessage))
                .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                .setContentIntent(workbench
                        ? createWorkbenchPendingIntent(currentAgentId, currentConversationId)
                        : createHomePendingIntent())
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setAutoCancel(false);
        if (!workbench) {
            builder.addAction(R.drawable.ic_action, "速记", createQuickNotePendingIntent())
                    .addAction(
                            R.drawable.ic_schedule,
                            "日程跟踪",
                            createSchedulePendingIntent(currentAffair, currentScheduleId)
                    );
        }
        return builder.build();
    }

    private Notification createPopupNotification(String title, String message, String affair, String scheduleId) {
        boolean workbench = "agent_workbench_result".equals(currentType);
        NotificationCompat.Builder builder = new NotificationCompat.Builder(this, CHANNEL_ID)
                .setSmallIcon(R.drawable.ic_notification)
                .setContentTitle(title)
                .setContentText(getNotificationPreview(message, 60))
                .setStyle(new NotificationCompat.BigTextStyle().bigText(message))
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setCategory(NotificationCompat.CATEGORY_REMINDER)
                .setContentIntent(workbench
                        ? createWorkbenchPendingIntent(currentAgentId, currentConversationId)
                        : createHomePendingIntent())
                .setAutoCancel(true);
        if (!workbench) {
            builder.addAction(R.drawable.ic_action, "速记", createQuickNotePendingIntent())
                    .addAction(
                            R.drawable.ic_schedule,
                            "日程跟踪",
                            createSchedulePendingIntent(affair, scheduleId)
                    );
        }
        return builder.build();
    }

    private PendingIntent createWorkbenchPendingIntent(String agentId, String conversationId) {
        Intent intent = new Intent(this, MainActivity.class);
        intent.putExtra("fragment", "agent_workbench");
        if (agentId != null && !agentId.trim().isEmpty()) {
            intent.putExtra("agent_id", agentId.trim());
        }
        if (conversationId != null && !conversationId.trim().isEmpty()) {
            intent.putExtra("conversation_id", conversationId.trim());
        }
        intent.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        return PendingIntent.getActivity(
                this,
                3,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
    }

    private PendingIntent createHomePendingIntent() {
        Intent intent = new Intent(this, MainActivity.class);
        intent.putExtra("target_fragment", "home");
        intent.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        return PendingIntent.getActivity(
                this,
                0,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
    }

    private PendingIntent createQuickNotePendingIntent() {
        Intent accountIntent = new Intent(this, MainActivity.class);
        accountIntent.putExtra("fragment", "quick_note");
        accountIntent.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        return PendingIntent.getActivity(
                this,
                1,
                accountIntent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
    }

    private PendingIntent createSchedulePendingIntent(String affair, String scheduleId) {
        Intent scheduleIntent = new Intent(this, MainActivity.class);
        scheduleIntent.putExtra("fragment", "schedule_tracker");
        scheduleIntent.putExtra("action", "start_tracking");
        if (affair != null && !affair.trim().isEmpty()) {
            scheduleIntent.putExtra("track_data", affair.trim());
        }
        if (scheduleId != null && !scheduleId.trim().isEmpty()) {
            scheduleIntent.putExtra("schedule_id", scheduleId.trim());
        }
        scheduleIntent.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        return PendingIntent.getActivity(
                this,
                2,
                scheduleIntent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
    }

    private void updateNotification() {
        NotificationManagerCompat notificationManager = NotificationManagerCompat.from(this);
        try {
            notificationManager.notify(NOTIFICATION_ID, createForegroundNotification());
        } catch (SecurityException e) {
            Log.e(TAG, "Failed to update foreground notification", e);
        }
    }

    private void showPopupNotification(String title, String message, String affair, String scheduleId) {
        NotificationManagerCompat notificationManager = NotificationManagerCompat.from(this);
        try {
            notificationManager.notify(
                    POPUP_NOTIFICATION_ID,
                    createPopupNotification(title, message, affair, scheduleId)
            );
        } catch (SecurityException e) {
            Log.e(TAG, "Failed to show popup notification", e);
        }
    }

    private String getNotificationPreview(String message, int maxLength) {
        if (message == null || message.isEmpty()) {
            return "Chaco...";
        }

        String cleanMessage = message;
        if (message.startsWith("Chaco: ")) {
            cleanMessage = message.substring(7);
        }

        if (cleanMessage.length() <= maxLength) {
            return cleanMessage;
        }

        return cleanMessage.substring(0, maxLength) + "...";
    }
}
