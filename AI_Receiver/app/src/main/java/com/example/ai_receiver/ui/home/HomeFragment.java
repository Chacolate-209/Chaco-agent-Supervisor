package com.example.ai_receiver.ui.home;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.ColorStateList;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.EditText;
import android.widget.TextView;
import android.widget.Toast;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;
import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import android.app.PendingIntent;
import com.example.ai_receiver.MainActivity;
import androidx.fragment.app.Fragment;
import androidx.lifecycle.ViewModelProvider;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;
import com.example.ai_receiver.R;
import com.example.ai_receiver.adapter.ChatAdapter;
import com.example.ai_receiver.service.NotificationService;
import com.example.ai_receiver.api.ApiClient;
import com.example.ai_receiver.api.ApiService;
import com.example.ai_receiver.network.ServerSettings;
import com.example.ai_receiver.network.NetworkError;
import com.example.ai_receiver.message.ChatMessage;
import com.example.ai_receiver.message.ChatRequest;
import com.google.android.material.floatingactionbutton.FloatingActionButton;
import org.json.JSONObject;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.File;
import java.io.FileReader;
import java.io.FileWriter;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Date;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.List;
import java.util.Locale;
import org.json.JSONArray;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;
import retrofit2.Retrofit;
import retrofit2.converter.gson.GsonConverterFactory;

public class HomeFragment extends Fragment {
    private static final String PREF_LAST_FILE_CARDS = "LAST_FILE_CARDS";
    private static final String PREF_CHAT_CLIENT_ID = "CHAT_CLIENT_ID";
    private static final String PREF_CHAT_CONVERSATION_ID = "CHAT_CONVERSATION_ID";
    private static final String PREF_CHAT_CONVERSATION_TITLE = "CHAT_CONVERSATION_TITLE";
    private static final String DEFAULT_CONVERSATION_ID = "single_user_main";
    private static final String DEFAULT_CONVERSATION_TITLE = "主页会话";
    private EditText messageEditText;
    private View sendButton;
    private FloatingActionButton newConversationButton;
    private FloatingActionButton modeToggleButton;
    private FloatingActionButton clearHistoryButton; // 改为Button类型
    private FloatingActionButton historySelectButton; // 改为Button类型
    private RecyclerView chatRecyclerView;
    private ChatAdapter chatAdapter;
    private View loadingIndicator;
    private TextView typingIndicator;
    private View typingIndicatorCard;
    private TextView titleText;
    private TextView connectionStatusText;
    private View connectionStatusDot;
    private int chatMode = 1;
    
    // 添加消息去重的Set
    private Set<String> displayedMessages = new HashSet<>();
    // SSE 相关变量
    private ExecutorService executorService;
    private Handler mainHandler;
    private HttpURLConnection sseConnection;
    private boolean isSSEConnected = false;
    private ScheduledExecutorService scheduledExecutor;
    private static final long REFRESH_INTERVAL = 2 * 60 * 1000; // 2分钟刷新一次
    private long lastMessageTime = 0;  // 记录最后一条消息的时间
    private static final long BUBBLE_TIMEOUT = 3000; // 气泡超时时间，3秒
    private ChatSSEViewModel chatSSEViewModel;
    private boolean chatSseObserversBound = false;
    
    // 客户端ID
    private String clientId;
    private String mobileEventClientId;
    private String currentConversationId = DEFAULT_CONVERSATION_ID;
    private String currentConversationTitle = DEFAULT_CONVERSATION_TITLE;
    
    // 备用LLM管理器
    // 是否使用备用LLM的标志
    
   
    // 获取当前气泡ID
    private long getCurrentBubbleId() {
        long currentTime = System.currentTimeMillis();
        // 如果距离上一条消息超过超时时间，则开始新的气泡
        if (currentTime - lastMessageTime > BUBBLE_TIMEOUT) {
            return currentTime;
        }
        return lastMessageTime;
    }
    
    @Override
    public void onCreate(@Nullable Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        // 初始化ExecutorService和Handler
        executorService = Executors.newFixedThreadPool(3);
        mainHandler = new Handler(Looper.getMainLooper());
        scheduledExecutor = Executors.newSingleThreadScheduledExecutor();
        
        // 同一设备固定客户端 ID，SSE 断线重连后才能补发缓存消息。
        clientId = ensureClientId();
        mobileEventClientId = clientId + "_events";
        SharedPreferences conversationPrefs = requireContext().getSharedPreferences("AppSettings", Context.MODE_PRIVATE);
        currentConversationId = conversationPrefs.getString(PREF_CHAT_CONVERSATION_ID, DEFAULT_CONVERSATION_ID);
        currentConversationTitle = conversationPrefs.getString(PREF_CHAT_CONVERSATION_TITLE, DEFAULT_CONVERSATION_TITLE);
        if (currentConversationId == null || currentConversationId.trim().isEmpty()) {
            currentConversationId = DEFAULT_CONVERSATION_ID;
        }
        if (currentConversationTitle == null || currentConversationTitle.trim().isEmpty()) {
            currentConversationTitle = DEFAULT_CONVERSATION_TITLE;
        }
        
        // 初始化备用LLM管理器
    }

    // 生成客户端ID的方法
    private String generateClientId() {
        // 使用设备信息和时间戳生成唯一ID
        String deviceId = android.provider.Settings.Secure.getString(
            getContext().getContentResolver(), 
            android.provider.Settings.Secure.ANDROID_ID
        );
        return "mobile_" + deviceId + "_" + System.currentTimeMillis();
    }

    private String ensureClientId() {
        SharedPreferences preferences = requireContext().getSharedPreferences("AppSettings", Context.MODE_PRIVATE);
        String saved = preferences.getString(PREF_CHAT_CLIENT_ID, "");
        if (saved != null && !saved.trim().isEmpty()) {
            return saved.trim();
        }
        String stable = generateClientId();
        preferences.edit().putString(PREF_CHAT_CLIENT_ID, stable).apply();
        return stable;
    }

    private void rememberConversation(String conversationId, String title) {
        requireContext().getSharedPreferences("AppSettings", Context.MODE_PRIVATE)
            .edit()
            .putString(PREF_CHAT_CONVERSATION_ID, conversationId)
            .putString(PREF_CHAT_CONVERSATION_TITLE, title)
            .apply();
    }

    public View onCreateView(@NonNull LayoutInflater inflater,
                             ViewGroup container, Bundle savedInstanceState) {
        HomeViewModel homeViewModel =
                new ViewModelProvider(this).get(HomeViewModel.class);
        // 初始化ChatSSEViewModel
        chatSSEViewModel = new ViewModelProvider(this).get(ChatSSEViewModel.class);

        View rootView = inflater.inflate(R.layout.fragment_home, container, false);
        // 初始化视图
        messageEditText = rootView.findViewById(R.id.messageEditText);
        sendButton = rootView.findViewById(R.id.sendButton);
        chatRecyclerView = rootView.findViewById(R.id.chatRecyclerView);
        loadingIndicator = rootView.findViewById(R.id.loadingIndicator);
        typingIndicator = rootView.findViewById(R.id.typingIndicator);
        typingIndicatorCard = rootView.findViewById(R.id.typingIndicatorCard);
        titleText = rootView.findViewById(R.id.titleText);
        connectionStatusText = rootView.findViewById(R.id.connectionStatusText);
        connectionStatusDot = rootView.findViewById(R.id.connectionStatusDot);
        modeToggleButton = rootView.findViewById(R.id.modeToggleButton);
        newConversationButton = rootView.findViewById(R.id.newConversationButton);
        clearHistoryButton = rootView.findViewById(R.id.clearHistoryButton);
        historySelectButton = rootView.findViewById(R.id.historySelectButton);
        setConnectionStatus(R.string.chat_status_connecting, R.color.ai_warning);
        updateModeButtonText();
        modeToggleButton.setOnClickListener(v -> {
            chatMode = (chatMode == 0) ? 1 : 0;
            updateModeButtonText();
            showModeChangedDialog();
        });

        // 会话入口：新建、切换、清空都走服务端，不再维护本地聊天日志。
        newConversationButton.setOnClickListener(v -> createNewConversation());
        clearHistoryButton.setOnClickListener(v -> showClearHistoryDialog());
        historySelectButton.setOnClickListener(v -> showHistorySelectDialog());
        
        // 隐藏加载指示器
        if (typingIndicatorCard != null) {
            typingIndicatorCard.setVisibility(View.GONE);
        }
        loadingIndicator.setVisibility(View.VISIBLE);
        typingIndicator.setVisibility(View.VISIBLE);
        chatAdapter =new ChatAdapter();
        chatRecyclerView.setAdapter(chatAdapter);
        chatRecyclerView.setLayoutManager(new LinearLayoutManager(getContext()));
        sendButton.setEnabled(false);
        messageEditText.addTextChangedListener(new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence text, int start, int count, int after) {
            }

            @Override
            public void onTextChanged(CharSequence text, int start, int before, int count) {
            }

            @Override
            public void afterTextChanged(Editable editable) {
                sendButton.setEnabled(!editable.toString().trim().isEmpty());
            }
        });
        titleText.setText(currentConversationTitle);
        loadServerHistory();
        loadConversations(true);
        //按钮绑定
        sendButton.setOnClickListener(v->{
            String message=messageEditText.getText().toString().trim();
            if(!message.isEmpty()){
                chatAdapter.addMessage(new ChatMessage(message, "user"));
                messageEditText.setText("");
                
                // 滚动到底部
                chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
                
                // 显示加载指示器
                if (typingIndicatorCard != null) {
                    typingIndicatorCard.setVisibility(View.VISIBLE);
                }
                
                // 检查是否应该使用备用LLM
                checkAndSendMessage(message);
            }
        });
        
        // 启动SSE连接和定时刷新
        connectSSE();
        startPeriodicRefresh();

        return rootView;
    }

    @Override
    public void onResume() {
        super.onResume();
        if (chatAdapter != null) {
            chatAdapter.notifyDataSetChanged();
        }
    }
    
    /**
     * 检查连接状态并发送消息
     * @param message 用户消息
     */
    private void checkAndSendMessage(String message) {
        // 先尝试检查本地API是否可用
        checkLocalAPIAvailability(isAvailable -> {
            if (isAvailable) {
                setConnectionStatus(R.string.chat_status_connected, R.color.ai_success);
                sendMessageToServer(message);
                connectChatSSE(); // 确保SSE连接
            } else {
                setConnectionStatus(R.string.chat_status_waiting, R.color.ai_muted);
                mainHandler.post(() -> {
                    showError("无法连接到电脑端服务，请检查网络和服务器地址");
                    hideLoadingIndicator();
                });
            }
        });
    }
    
    /**
     * 检查本地API是否可用
     * @param callback 回调函数
     */
    private void checkLocalAPIAvailability(AvailabilityCallback callback) {
        new Thread(() -> {
            try {
                String baseUrl = getBaseUrlFromPreferences(getContext());
                
                // 构建健康检查URL
                String healthUrl = baseUrl;
                if (!healthUrl.endsWith("/")) {
                    healthUrl += "/";
                }
                // BASE_URL is stored as `/api/connect/` in settings; use it directly for reachability check.
                
                URL url = new URL(healthUrl);
                HttpURLConnection connection = (HttpURLConnection) url.openConnection();
                connection.setRequestMethod("GET");
                connection.setConnectTimeout(5000); // 5秒连接超时
                connection.setReadTimeout(5000); // 5秒读取超时
                
                int responseCode = connection.getResponseCode();
                connection.disconnect();
                
                // 如果能成功连接，则认为本地API可用
                // 接受200(OK)和405(Method Not Allowed)作为连接成功的标志
                // 因为/api/chat端点可能不支持GET方法，但能连接上说明服务是正常的
                mainHandler.post(() -> callback.onResult(responseCode == 200 || responseCode == 405));
            } catch (Exception e) {
                // 连接异常，认为本地API不可用
                mainHandler.post(() -> callback.onResult(false));
            }
        }).start();
    }
    
    // 可用性检查回调接口
    private interface AvailabilityCallback {
        void onResult(boolean isAvailable);
    }

    private void showClearHistoryDialog() {
        new AlertDialog.Builder(getContext())
            .setTitle("清空当前会话")
            .setMessage("确定清空服务端当前会话的上下文吗？记忆和日程会保留。")
            .setPositiveButton("清空", (dialog, which) -> clearServerConversation())
            .setNegativeButton("取消", null)
            .show();
    }
    private final List<ScheduleButtonTask> buttonQueue = new ArrayList<>();
    private final Handler buttonHandler = new Handler(Looper.getMainLooper());
    private Runnable buttonCheckRunnable;
    private boolean buttonSchedulerRunning = false;

// 队列项数据结构
private static class ScheduleButtonTask {
        final long showTime;
        final String affair;
        final String scheduleId;
    
        ScheduleButtonTask(long showTime, String affair, String scheduleId) {
            this.showTime = showTime;
            this.affair = affair;
            this.scheduleId = scheduleId;
        }
    }

// 添加到队列的方法
    private void addToButtonQueue(long buttonTime, String affair, String scheduleId) {
        if (affair == null || affair.trim().isEmpty()) {
            return;
        }
        if (buttonTime <= 0 || buttonTime <= System.currentTimeMillis()) {
            showScheduleButtons(affair, scheduleId);
            return;
        }
        buttonQueue.add(new ScheduleButtonTask(buttonTime, affair, scheduleId));
        startButtonScheduler();
    }
/*

// 启动按钮调度器
/*
    private void startButtonScheduler() {
private void startButtonScheduler() {
    if (buttonQueue.isEmpty()) {
        buttonSchedulerRunning = false;
        return;
    }
    if (buttonCheckRunnable == null) {
        buttonCheckRunnable = new Runnable() {
            @Override
            public void run() {
                checkAndShowButtons();
                if (!buttonQueue.isEmpty()) {
                    buttonHandler.postDelayed(this, 5000); // 每5秒检查一次
                }
            }
        };
    }
    if (!buttonSchedulerRunning) {
        buttonSchedulerRunning = true;
        buttonHandler.post(buttonCheckRunnable);
    }
}

// 检查并显示按钮的方法
private void checkAndShowButtons() {
private void checkAndShowButtons() {
    long currentTime = System.currentTimeMillis();
    Iterator<ScheduleButtonTask> iterator = buttonQueue.iterator();
    
    while (iterator.hasNext()) {
        ScheduleButtonTask task = iterator.next();
        if (currentTime >= task.showTime) {
            showScheduleButtons(task.affair, task.scheduleId);
            iterator.remove();
        }
    }
    if (buttonQueue.isEmpty()) {
        buttonSchedulerRunning = false;
    }
}

// 显示日程按钮的方法（使用现有代码）
private void showScheduleButtons(String affair, String scheduleId) {
private void showScheduleButtons(String affair, String scheduleId) {
    if (affair == null || affair.trim().isEmpty() || hasVisibleScheduleButtons(affair, scheduleId)) {
        return;
    }
    // 显示通知
    showNotification("日程提醒", affair + " 即将开始，请做好准备",1001);
    
    // 在聊天界面添加按钮
    if (getActivity() != null) {
        getActivity().runOnUiThread(() -> {
            if (!affair.isEmpty()) {
                // 添加日程跟踪按钮
                ChatMessage trackButton = new ChatMessage(affair, "track_button");
                trackButton.setTrackData(affair);
                trackButton.setScheduleId(scheduleId);
                chatAdapter.addMessage(trackButton);
                
                // 添加已知晓按钮
                ChatMessage acknowledgeButton = new ChatMessage(affair, "acknowledge_button");
                acknowledgeButton.setTrackData(affair);
                acknowledgeButton.setScheduleId(scheduleId);
                chatAdapter.addMessage(acknowledgeButton);

                chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
            }
        });
    }
}
/*
                
                // 滚动到底部
                chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
            }
        });
    }
}    // 新增：清除当天历史记录
legacy block

*/
    private void startButtonScheduler() {
        if (buttonQueue.isEmpty()) {
            buttonSchedulerRunning = false;
            return;
        }
        if (buttonCheckRunnable == null) {
            buttonCheckRunnable = new Runnable() {
                @Override
                public void run() {
                    checkAndShowButtons();
                    if (!buttonQueue.isEmpty()) {
                        buttonHandler.postDelayed(this, 5000);
                    }
                }
            };
        }
        if (!buttonSchedulerRunning) {
            buttonSchedulerRunning = true;
            buttonHandler.post(buttonCheckRunnable);
        }
    }

    private void checkAndShowButtons() {
        long currentTime = System.currentTimeMillis();
        Iterator<ScheduleButtonTask> iterator = buttonQueue.iterator();
        while (iterator.hasNext()) {
            ScheduleButtonTask task = iterator.next();
            if (currentTime >= task.showTime) {
                showScheduleButtons(task.affair, task.scheduleId);
                iterator.remove();
            }
        }
        if (buttonQueue.isEmpty()) {
            buttonSchedulerRunning = false;
        }
    }

/*
    private void showScheduleButtons(String affair, String scheduleId) {
        if (affair == null || affair.trim().isEmpty() || hasVisibleScheduleButtons(affair, scheduleId)) {
            return;
        }
/*
        showNotification("鏃ョ▼鎻愰啋", affair + " 鍗冲皢寮€濮嬶紝璇峰仛濂藉噯澶?, 1001);
*/
/*

        if (getActivity() == null) {
            return;
        }

        getActivity().runOnUiThread(() -> {
            if (chatAdapter == null) {
                return;
            }

            ChatMessage trackButton = new ChatMessage(affair, "track_button");
            trackButton.setTrackData(affair);
            trackButton.setScheduleId(scheduleId);
            chatAdapter.addMessage(trackButton);

            ChatMessage acknowledgeButton = new ChatMessage(affair, "acknowledge_button");
            acknowledgeButton.setTrackData(affair);
            acknowledgeButton.setScheduleId(scheduleId);
            chatAdapter.addMessage(acknowledgeButton);

            if (chatAdapter.getItemCount() > 0) {
                chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
            }
        });
*/

/*
    private void showScheduleButtons(String affair, String scheduleId) {
        if (affair == null || affair.trim().isEmpty() || hasVisibleScheduleButtons(affair, scheduleId)) {
            return;
        }
        showNotification("日程提醒", affair + " 即将开始，请做好准备", 1001);

        if (getActivity() == null) {
            return;
        }

        getActivity().runOnUiThread(() -> {
            if (chatAdapter == null) {
                return;
            }

            ChatMessage trackButton = new ChatMessage(affair, "track_button");
            trackButton.setTrackData(affair);
            trackButton.setScheduleId(scheduleId);
            chatAdapter.addMessage(trackButton);

            ChatMessage acknowledgeButton = new ChatMessage(affair, "acknowledge_button");
            acknowledgeButton.setTrackData(affair);
            acknowledgeButton.setScheduleId(scheduleId);
            chatAdapter.addMessage(acknowledgeButton);

            if (chatAdapter.getItemCount() > 0) {
                chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
            }
        });
    }

*/
    private void showScheduleButtons(String affair, String scheduleId) {
        if (affair == null || affair.trim().isEmpty() || hasVisibleScheduleButtons(affair, scheduleId)) {
            return;
        }
        showNotification("\u65e5\u7a0b\u63d0\u9192", affair + " \u5373\u5c06\u5f00\u59cb\uff0c\u8bf7\u505a\u597d\u51c6\u5907", 1001);

        if (getActivity() == null) {
            return;
        }

        getActivity().runOnUiThread(() -> {
            if (chatAdapter == null) {
                return;
            }

            ChatMessage trackButton = new ChatMessage(affair, "track_button");
            trackButton.setTrackData(affair);
            trackButton.setScheduleId(scheduleId);
            chatAdapter.addMessage(trackButton);

            ChatMessage acknowledgeButton = new ChatMessage(affair, "acknowledge_button");
            acknowledgeButton.setTrackData(affair);
            acknowledgeButton.setScheduleId(scheduleId);
            chatAdapter.addMessage(acknowledgeButton);

            if (chatAdapter.getItemCount() > 0) {
                chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
            }
        });
    }

    private boolean hasVisibleScheduleButtons(String affair, String scheduleId) {
    if (chatAdapter == null) {
        return false;
    }
    for (int i = 0; i < chatAdapter.getItemCount(); i++) {
        ChatMessage message = chatAdapter.getMessage(i);
        if (message == null || message.isHidden()) {
            continue;
        }
        String role = message.getRole();
        if (!"track_button".equals(role) && !"acknowledge_button".equals(role)) {
            continue;
        }
        boolean sameSchedule = scheduleId != null && !scheduleId.isEmpty() && scheduleId.equals(message.getScheduleId());
        boolean sameAffair = affair != null && affair.equals(message.getTrackData());
        boolean sameText = affair != null && !message.getTexts().isEmpty() && affair.equals(message.getTexts().get(0));
        if (sameSchedule || sameAffair || sameText) {
            return true;
        }
    }
    return false;
}

private void clearTodayHistory() {
        executorService.execute(() -> {
            try {
                SimpleDateFormat dateFormat = new SimpleDateFormat("yyyy-MM-dd", Locale.getDefault());
                String today = dateFormat.format(new Date());
                
                File historyDir = new File(getContext().getFilesDir(), "chat_history");
                File historyFile = new File(historyDir, today + ".json");
                
                if (historyFile.exists()) {
                    historyFile.delete();
                }
                
                displayedMessages.clear();
                
                mainHandler.post(() -> {
                    chatAdapter.clearMessages();
                    chatAdapter.addMessage(new ChatMessage(getString(R.string.chat_welcome), "ai"));
                    Toast.makeText(getContext(), "今天的聊天记录已清除", Toast.LENGTH_SHORT).show();
                });
            } catch (Exception e) {
                e.printStackTrace();
                mainHandler.post(() -> 
                    Toast.makeText(getContext(), "清除失败：" + e.getMessage(), Toast.LENGTH_SHORT).show()
                );
            }
        });
    }

    // 新增：历史记录选择对话框
    private void showHistorySelectDialog() {
        loadConversations(false);
    }

    private void loadConversations(boolean autoSelect) {
        ApiService service = ApiClient.getApiService(requireContext());
        service.getChatConversations("all", 100).enqueue(new Callback<ResponseBody>() {
            @Override
            public void onResponse(Call<ResponseBody> call, Response<ResponseBody> response) {
                if (!response.isSuccessful() || response.body() == null) {
                    if (autoSelect) mainHandler.post(() -> addWelcomeIfEmpty());
                    return;
                }
                try {
                    String raw = response.body().string();
                    JSONObject root = new JSONObject(raw);
                    JSONArray items = root.optJSONArray("conversations");
                    List<String> ids = new ArrayList<>();
                    List<String> labels = new ArrayList<>();
                    if (items != null) {
                        for (int i = 0; i < items.length(); i++) {
                            JSONObject item = items.optJSONObject(i);
                            if (item == null) continue;
                            String id = item.optString("conversation_id", "").trim();
                            if (id.isEmpty()) continue;
                            String title = item.optString("title", id).trim();
                            String workspace = item.optString("workspace_name", "").trim();
                            ids.add(id);
                            labels.add(workspace.isEmpty() ? title : title + " · " + workspace);
                        }
                    }
                    if (autoSelect && currentConversationId != null
                            && !currentConversationId.trim().isEmpty()
                            && !ids.contains(currentConversationId)) {
                        // The current conversation is still valid even if it has no
                        // records yet; don't overwrite it just because the list is empty.
                    } else if (autoSelect && (currentConversationId == null || currentConversationId.trim().isEmpty())
                            && !ids.isEmpty()) {
                        currentConversationId = ids.get(0);
                        currentConversationTitle = labels.get(0);
                        rememberConversation(currentConversationId, currentConversationTitle);
                        mainHandler.post(() -> {
                            titleText.setText(currentConversationTitle);
                            loadServerHistory();
                        });
                    }
                    if (!ids.isEmpty()) {
                        if (!autoSelect) {
                            mainHandler.post(() -> {
                                new AlertDialog.Builder(requireContext())
                                    .setTitle("选择会话")
                                    .setItems(labels.toArray(new String[0]), (dialog, which) -> {
                                        currentConversationId = ids.get(which);
                                        currentConversationTitle = labels.get(which);
                                        titleText.setText(currentConversationTitle);
                                        rememberConversation(currentConversationId, currentConversationTitle);
                                        loadServerHistory();
                                    })
                                    .setNegativeButton("取消", null)
                                    .show();
                            });
                        }
                    } else if (autoSelect) {
                        mainHandler.post(() -> addWelcomeIfEmpty());
                    }
                } catch (Exception ignored) {
                    if (autoSelect) mainHandler.post(() -> addWelcomeIfEmpty());
                }
            }

            @Override
            public void onFailure(Call<ResponseBody> call, Throwable t) {
                if (autoSelect) mainHandler.post(() -> addWelcomeIfEmpty());
            }
        });
    }

    private void loadServerHistory() {
        String cid = currentConversationId == null ? "" : currentConversationId.trim();
        if (cid.isEmpty()) cid = DEFAULT_CONVERSATION_ID;
        final String conversationId = cid;
        ApiService service = ApiClient.getApiService(requireContext());
        service.getChatHistory(conversationId).enqueue(new Callback<ResponseBody>() {
            @Override
            public void onResponse(Call<ResponseBody> call, Response<ResponseBody> response) {
                if (!response.isSuccessful() || response.body() == null) {
                    mainHandler.post(HomeFragment.this::addWelcomeIfEmpty);
                    return;
                }
                try {
                    JSONObject root = new JSONObject(response.body().string());
                    JSONArray history = root.optJSONArray("history");
                    List<ChatMessage> messages = new ArrayList<>();
                    if (history != null) {
                        for (int i = 0; i < history.length(); i++) {
                            JSONObject row = history.optJSONObject(i);
                            if (row == null) continue;
                            String user = row.optString("user", "").trim();
                            String assistant = row.optString("assistant", "").trim();
                            if (!user.isEmpty()) messages.add(new ChatMessage(user, "user"));
                            if (!assistant.isEmpty()) messages.add(new ChatMessage(assistant, "ai"));
                        }
                    }
                    mainHandler.post(() -> {
                        chatAdapter.clearMessages();
                        if (messages.isEmpty()) {
                            chatAdapter.addMessage(new ChatMessage(getString(R.string.chat_welcome), "ai"));
                        } else {
                            for (ChatMessage message : messages) chatAdapter.addMessage(message);
                            chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
                        }
                    });
                } catch (Exception e) {
                    mainHandler.post(HomeFragment.this::addWelcomeIfEmpty);
                }
            }

            @Override
            public void onFailure(Call<ResponseBody> call, Throwable t) {
                mainHandler.post(HomeFragment.this::addWelcomeIfEmpty);
            }
        });
    }

    private void addWelcomeIfEmpty() {
        if (chatAdapter.getItemCount() == 0) {
            chatAdapter.addMessage(new ChatMessage(getString(R.string.chat_welcome), "ai"));
        }
    }

    private void clearServerConversation() {
        String cid = currentConversationId == null ? "" : currentConversationId.trim();
        if (cid.isEmpty()) cid = DEFAULT_CONVERSATION_ID;
        ApiService service = ApiClient.getApiService(requireContext());
        service.clearChatConversation(cid).enqueue(new Callback<ResponseBody>() {
            @Override
            public void onResponse(Call<ResponseBody> call, Response<ResponseBody> response) {
                mainHandler.post(() -> {
                    if (!response.isSuccessful()) {
                        Toast.makeText(getContext(), NetworkError.fromResponse(response), Toast.LENGTH_SHORT).show();
                        return;
                    }
                    chatAdapter.clearMessages();
                    chatAdapter.addMessage(new ChatMessage(getString(R.string.chat_welcome), "ai"));
                    Toast.makeText(getContext(), "当前会话已清空", Toast.LENGTH_SHORT).show();
                });
            }

            @Override
            public void onFailure(Call<ResponseBody> call, Throwable t) {
                mainHandler.post(() -> Toast.makeText(getContext(), NetworkError.fromThrowable(t), Toast.LENGTH_SHORT).show());
            }
        });
    }

    private void createNewConversation() {
        String cid = "topic-" + UUID.randomUUID().toString().replace("-", "");
        browseWorkspaceFor(cid, "");
    }

    private void browseWorkspaceFor(String conversationId, String path) {
        ApiService service = ApiClient.getApiService(requireContext());
        service.browseWorkspaceDirectories(path).enqueue(new Callback<ResponseBody>() {
            @Override
            public void onResponse(Call<ResponseBody> call, Response<ResponseBody> response) {
                if (!response.isSuccessful() || response.body() == null) {
                    mainHandler.post(() -> activateNewConversation(conversationId, "", "新会话"));
                    return;
                }
                try {
                    JSONObject root = new JSONObject(response.body().string());
                    String current = root.optString("path", "").trim();
                    String parent = root.optString("parent", "").trim();
                    JSONArray dirs = root.optJSONArray("directories");
                    List<String> names = new ArrayList<>();
                    List<String> paths = new ArrayList<>();
                    if (dirs != null) {
                        for (int i = 0; i < dirs.length(); i++) {
                            JSONObject dir = dirs.optJSONObject(i);
                            if (dir == null) continue;
                            names.add(dir.optString("name", ""));
                            paths.add(dir.optString("path", ""));
                        }
                    }
                    mainHandler.post(() -> new AlertDialog.Builder(requireContext())
                        .setTitle(current.isEmpty() ? "选择工作区" : current)
                        .setItems(names.toArray(new String[0]), (dialog, which) -> browseWorkspaceFor(conversationId, paths.get(which)))
                        .setPositiveButton("用当前目录", (dialog, which) -> activateNewConversation(conversationId, current, "新会话"))
                        .setNeutralButton("上一级", (dialog, which) -> {
                            if (!parent.isEmpty()) browseWorkspaceFor(conversationId, parent);
                        })
                        .setNegativeButton("默认目录", (dialog, which) -> activateNewConversation(conversationId, "", "新会话"))
                        .show());
                } catch (Exception e) {
                    mainHandler.post(() -> activateNewConversation(conversationId, "", "新会话"));
                }
            }

            @Override
            public void onFailure(Call<ResponseBody> call, Throwable t) {
                mainHandler.post(() -> activateNewConversation(conversationId, "", "新会话"));
            }
        });
    }

    private void activateNewConversation(String conversationId, String workspaceDir, String title) {
        currentConversationId = conversationId;
        currentConversationTitle = title;
        rememberConversation(conversationId, title);
        titleText.setText(title);
        chatAdapter.clearMessages();
        chatAdapter.addMessage(new ChatMessage(getString(R.string.chat_welcome), "ai"));
        if (workspaceDir == null || workspaceDir.trim().isEmpty()) {
            return;
        }
        Map<String, String> body = new HashMap<>();
        body.put("workspace_dir", workspaceDir);
        ApiService service = ApiClient.getApiService(requireContext());
        service.setConversationWorkspace(conversationId, body).enqueue(new Callback<ResponseBody>() {
            @Override
            public void onResponse(Call<ResponseBody> call, Response<ResponseBody> response) {
                if (!response.isSuccessful()) {
                    mainHandler.post(() -> Toast.makeText(getContext(), "工作区设置失败，将使用默认目录", Toast.LENGTH_SHORT).show());
                }
            }

            @Override
            public void onFailure(Call<ResponseBody> call, Throwable t) {
                mainHandler.post(() -> Toast.makeText(getContext(), "工作区设置失败，将使用默认目录", Toast.LENGTH_SHORT).show());
            }
        });
    }

    private void loadHistoryByDate(String date) {
        executorService.execute(() -> {
            try {
                File historyDir = new File(getContext().getFilesDir(), "chat_history");
                File historyFile = new File(historyDir, date + ".json");
                
                if (!historyFile.exists()) {
                    mainHandler.post(() -> 
                        Toast.makeText(getContext(), "历史记录文件不存在", Toast.LENGTH_SHORT).show()
                    );
                    return;
                }
                
                JSONArray historyArray = new JSONArray();
                try (FileReader reader = new FileReader(historyFile)) {
                    StringBuilder content = new StringBuilder();
                    char[] buffer = new char[1024];
                    int read;
                    while ((read = reader.read(buffer)) != -1) {
                        content.append(buffer, 0, read);
                    }
                    if (content.length() > 0) {
                        historyArray = new JSONArray(content.toString());
                    }
                }
                
                if (historyArray.length() > 0) {
                    List<ChatMessage> messages = new ArrayList<>();
                    
                    for (int i = 0; i < historyArray.length(); i++) {
                        JSONObject messageJson = historyArray.getJSONObject(i);
                        String role = messageJson.getString("role");
                        JSONArray textsArray = messageJson.getJSONArray("texts");
                        JSONArray messageTypesArray = messageJson.getJSONArray("messageTypes");
                        
                        List<String> texts = new ArrayList<>();
                        List<String> messageTypes = new ArrayList<>();
                        
                        for (int j = 0; j < textsArray.length(); j++) {
                            texts.add(textsArray.getString(j));
                        }
                        
                        for (int j = 0; j < messageTypesArray.length(); j++) {
                            messageTypes.add(messageTypesArray.getString(j));
                        }
                        
                        // 检查JSON中是否包含bubbleId，如果不存在则使用当前时间
                        long bubbleId = System.currentTimeMillis();
                        if (messageJson.has("bubbleId")) {
                            bubbleId = messageJson.getLong("bubbleId");
                        }
                        
                        ChatMessage message = new ChatMessage(texts, messageTypes, role, bubbleId);
                        if (messageJson.has("trackData")) {
                            message.setTrackData(messageJson.optString("trackData", null));
                        }
                        if (messageJson.has("scheduleId")) {
                            message.setScheduleId(messageJson.optString("scheduleId", null));
                        }
                        if (messageJson.has("hidden")) {
                            message.setHidden(messageJson.optBoolean("hidden", false));
                        }
                        messages.add(message);
                    }
                    
                    mainHandler.post(() -> {
                        chatAdapter.clearMessages();
                        chatAdapter.addMessage(new ChatMessage("系统: 已加载 " + date + " 的聊天记录", "system"));
                        for (ChatMessage message : messages) {
                            chatAdapter.addMessage(message);
                        }
                        chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
                        Toast.makeText(getContext(), "已加载 " + date + " 的聊天记录", Toast.LENGTH_SHORT).show();
                    });
                }
            } catch (Exception e) {
                e.printStackTrace();
                mainHandler.post(() -> 
                    Toast.makeText(getContext(), "加载历史记录失败", Toast.LENGTH_SHORT).show()
                );
            }
        });
    }
    private void updateModeButtonText() {
        Context context = requireContext();
        if (chatMode == 0) {
            // 聊天模式 - 使用聊天图标
            titleText.setText(R.string.chat_mode_standard);
            messageEditText.setHint(R.string.chat_input_hint_standard);
            modeToggleButton.setImageResource(android.R.drawable.ic_menu_edit);
            modeToggleButton.setBackgroundTintList(ColorStateList.valueOf(
                    ContextCompat.getColor(context, R.color.ai_primary_container)
            ));
            modeToggleButton.setImageTintList(ColorStateList.valueOf(
                    ContextCompat.getColor(context, R.color.ai_primary)
            ));
        } else {
            // 任务模式 - 使用任务图标
            titleText.setText(R.string.chat_mode_task);
            messageEditText.setHint(R.string.chat_input_hint_task);
            modeToggleButton.setImageResource(android.R.drawable.ic_menu_agenda);
            modeToggleButton.setBackgroundTintList(ColorStateList.valueOf(
                    ContextCompat.getColor(context, R.color.ai_secondary_container)
            ));
            modeToggleButton.setImageTintList(ColorStateList.valueOf(
                    ContextCompat.getColor(context, R.color.ai_secondary_variant)
            ));
        }
    }

    private void setConnectionStatus(int textRes, int colorRes) {
        if (!isAdded() || connectionStatusText == null || connectionStatusDot == null) {
            return;
        }
        int color = ContextCompat.getColor(requireContext(), colorRes);
        connectionStatusText.setText(textRes);
        connectionStatusDot.setBackgroundTintList(ColorStateList.valueOf(color));
    }

    private void showModeChangedDialog() {
        boolean taskMode = chatMode == 1;
        new AlertDialog.Builder(requireContext())
                .setTitle(taskMode
                        ? R.string.chat_mode_dialog_task_title
                        : R.string.chat_mode_dialog_chat_title)
                .setMessage(taskMode
                        ? R.string.chat_mode_dialog_task_message
                        : R.string.chat_mode_dialog_chat_message)
                .setPositiveButton(R.string.chat_mode_dialog_confirm, null)
                .show();
    }

  // 修改后的加载今天历史记录的方法，带回调避免重复欢迎消息
private void loadTodayHistoryWithCallback() {
    executorService.execute(() -> {
        try {
            // 获取今天的日期
            SimpleDateFormat dateFormat = new SimpleDateFormat("yyyy-MM-dd", Locale.getDefault());
            String today = dateFormat.format(new Date());
            // 构建历史记录文件路径
            File historyDir = new File(getContext().getFilesDir(), "chat_history");
            File historyFile = new File(historyDir, today + ".json");
            
            boolean hasHistory = false;
            
            if (historyFile.exists()) {
                // 读取历史记录
                JSONArray historyArray = new JSONArray();
                try (FileReader reader = new FileReader(historyFile)) {
                    StringBuilder content = new StringBuilder();
                    char[] buffer = new char[1024];
                    int read;
                    while ((read = reader.read(buffer)) != -1) {
                        content.append(buffer, 0, read);
                    }
                    if (content.length() > 0) {
                        historyArray = new JSONArray(content.toString());
                    }
                }
                
                // 将历史记录添加到聊天适配器
                if (historyArray.length() > 0) {
                    List<ChatMessage> messages = new ArrayList<>();
                    
                    for (int i = 0; i < historyArray.length(); i++) {
                        JSONObject messageJson = historyArray.getJSONObject(i);
                        String role = messageJson.getString("role");
                        
                        // 检查JSON中是否包含bubbleId，如果不存在则使用当前时间
                        long bubbleId = System.currentTimeMillis();
                        if (messageJson.has("bubbleId")) {
                            bubbleId = messageJson.getLong("bubbleId");
                        }
                        
                        // 处理texts数组
                        JSONArray textsArray = messageJson.getJSONArray("texts");
                        List<String> texts = new ArrayList<>();
                        for (int j = 0; j < textsArray.length(); j++) {
                            texts.add(textsArray.getString(j));
                        }
                        
                        // 处理messageTypes数组
                        JSONArray messageTypesArray = messageJson.getJSONArray("messageTypes");
                        List<String> messageTypes = new ArrayList<>();
                        for (int j = 0; j < messageTypesArray.length(); j++) {
                            messageTypes.add(messageTypesArray.getString(j));
                        }
                        
                        ChatMessage message = new ChatMessage(texts, messageTypes, role, bubbleId);
                        if (messageJson.has("trackData")) {
                            message.setTrackData(messageJson.optString("trackData", null));
                        }
                        if (messageJson.has("scheduleId")) {
                            message.setScheduleId(messageJson.optString("scheduleId", null));
                        }
                        if (messageJson.has("hidden")) {
                            message.setHidden(messageJson.optBoolean("hidden", false));
                        }
                        messages.add(message);
                    }
                    
                    hasHistory = true;
                    
                    // 在UI线程更新适配器
                    mainHandler.post(() -> {
                        for (ChatMessage message : messages) {
                            chatAdapter.addMessage(message);
                        }
                        // 滚动到最新消息
                        if (!messages.isEmpty()) {
                            chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
                        }
                    });
                }
            }
            // 如果没有历史记录，添加欢迎消息
            final boolean finalHasHistory = hasHistory;
            mainHandler.post(() -> {
                if (!finalHasHistory) {
                    ChatMessage welcomeMessage = new ChatMessage(getString(R.string.chat_welcome),  "ai");
                    chatAdapter.addMessage(welcomeMessage);
                    // 保存欢迎消息到历史记录
                }
            });

        } catch (Exception e) {
            e.printStackTrace();
            // 出错时也添加欢迎消息
            mainHandler.post(() -> {
                if (chatAdapter.getItemCount() == 0) {
                    ChatMessage welcomeMessage = new ChatMessage(getString(R.string.chat_welcome), "ai");
                    chatAdapter.addMessage(welcomeMessage);
                }
            });
        }
    });
}
    private void sendMessageToServer(String message) {
        new Thread(() -> {
            try {
                ApiService service = ApiClient.getApiService(requireContext());
                
                // 会话由服务端保存；手机只负责显示。
                service.sendMessage(new ChatRequest(message, chatMode, clientId, currentConversationId)).enqueue(new Callback<ResponseBody>() {
                    @Override
                    public void onResponse(Call<ResponseBody> call, Response<ResponseBody> response) {
                        // Chat response is delivered via SSE, so keep the indicator until we receive `type=message`.
                        if (!response.isSuccessful()) {
                            getActivity().runOnUiThread(() -> {
                                showError(NetworkError.fromResponse(response));
                                hideLoadingIndicator();
                            });
                        }
                    }

                    @Override
                    public void onFailure(Call<ResponseBody> call, Throwable t) {
                        // 请求失败时隐藏加载指示器并显示错误
                        getActivity().runOnUiThread(() -> {
                            showError(NetworkError.fromThrowable(t));
                            hideLoadingIndicator();
                        });
                    }
                });
            } catch (Exception e) {
                getActivity().runOnUiThread(() -> {
                    showError("请求失败：" + e.getMessage());
                    hideLoadingIndicator();
                });
            }
        }).start();
    }
    
    // 连接SSE服务器
    private void connectSSE() {
        if (isSSEConnected) {
            return; // 已经连接，不需要重复连接
        }
        
        executorService.execute(() -> {
            try {
                // 获取已保存的 BASE_URL
                String baseUrl = getBaseUrlFromPreferences(getContext());
                
                // 构建SSE URL
                String sseUrl = baseUrl;
                if (!sseUrl.endsWith("/")) {
                    sseUrl += "/";
                }
                sseUrl += "mobile-events?client_id=" + mobileEventClientId; // 使用移动端专用接口
                // 创建连接
                URL url = new URL(sseUrl);
                sseConnection = (HttpURLConnection) url.openConnection();
                sseConnection.setRequestMethod("GET");
                sseConnection.setRequestProperty("Accept", "text/event-stream");
                sseConnection.setDoInput(true);
                sseConnection.setConnectTimeout(10000);
                sseConnection.setReadTimeout(0); // 无限读取超时
                // 检查响应码
                int responseCode = sseConnection.getResponseCode();
                if (responseCode == HttpURLConnection.HTTP_OK) {
                    isSSEConnected = true;
                    mainHandler.post(() ->
                            setConnectionStatus(R.string.chat_status_connected, R.color.ai_success));
                    // 读取SSE流
                    BufferedReader reader = new BufferedReader(new InputStreamReader(sseConnection.getInputStream()));
                    String line;
                    while (isSSEConnected && (line = reader.readLine()) != null) {
                        if (line.startsWith("data:")) {
                            String data = line.substring(5).trim();
                            // 处理SSE数据
                            processSSEData(data);
                        }
                    }
                    reader.close();
                } else {
                    mainHandler.post(() ->
                            setConnectionStatus(R.string.chat_status_waiting, R.color.ai_muted));
                }
            } catch (Exception e) {
                mainHandler.post(() ->
                        setConnectionStatus(R.string.chat_status_waiting, R.color.ai_muted));
            } finally {
                isSSEConnected = false;
                if (sseConnection != null) {
                    sseConnection.disconnect();
                }
            }
        });
    }
    
    // 连接聊天专用SSE服务器
    private void connectChatSSE() {
        // 获取已保存的 BASE_URL
        String baseUrl = getBaseUrlFromPreferences(getContext());
        
        // 使用ChatSSEViewModel连接聊天SSE
        chatSSEViewModel.connectChatSSE(baseUrl, clientId);

        // Only bind LiveData observers once; otherwise we'd duplicate UI updates on every send.
        if (!chatSseObserversBound) {
            chatSseObserversBound = true;

            // 观察聊天连接状态变化
            chatSSEViewModel.getChatState().observe(getViewLifecycleOwner(), state -> {
                if ("connected".equals(state)) {
                    setConnectionStatus(R.string.chat_status_connected, R.color.ai_success);
                } else if ("error".equals(state)) {
                    setConnectionStatus(R.string.chat_status_waiting, R.color.ai_muted);
                }
            });

            // 观察接收到的消息数据
            chatSSEViewModel.getReceivedMessageData().observe(getViewLifecycleOwner(), messageData -> {
                if (messageData != null) {
                    mainHandler.post(() -> {
                        boolean isFileCards = "file_cards".equals(messageData.type);
                        String displayContent = messageData.content;
                        String displayType = messageData.type;
                        if (isFileCards) {
                            storeLastFileCards(messageData.rawJson);
                            displayType = "system";
                            if (displayContent == null || displayContent.trim().isEmpty()) {
                                displayContent = "已找到相关文件，请到文件页查看或下载。";
                            }
                        }

                        if ("message".equals(messageData.type) || "error".equals(messageData.type) || isFileCards) {
                            hideLoadingIndicator();
                        }

                        // 检查ChatAdapter中是否已存在相同bubbleId且role为ai的消息
                        int existingPosition = -1;
                        ChatMessage existingMessage = null;
                        for (int i = 0; i < chatAdapter.getItemCount(); i++) {
                            ChatMessage msg = chatAdapter.getMessage(i);
                            if ("ai".equals(msg.getRole()) &&
                                msg.getBubbleId() == messageData.bubbleId) {
                                existingPosition = i;
                                existingMessage = msg;
                                break;
                            }
                        }

                        if (existingPosition != -1 && existingMessage != null) {
                            // 更新现有消息 - 添加新的content到texts列表，type到messageTypes列表
                            existingMessage.addMessage(displayContent, displayType);
                            chatAdapter.updateMessage(existingPosition, existingMessage);
                        } else {
                            // 创建新消息
                            ChatMessage newMessage = new ChatMessage(messageData.bubbleId);
                            newMessage.addMessage(displayContent, displayType);
                            newMessage.setRole(messageData.role);
                            chatAdapter.addMessage(newMessage);
                        }

                        // 滚动到底部
                        chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);

                    });
                }
            });
        }
    }
    // 处理SSE数据
    // 在类中添加新的工具方法
    private String getNotificationPreview(String message, int maxLength) {
        if (message == null || message.isEmpty()) {
            return message;
        }
        
        // 移除"Chaco: "前缀（如果存在）
        String cleanMessage = message;
        if (message.startsWith("Chaco: ")) {
            cleanMessage = message.substring(7);
        }
        
        // 如果消息长度超过限制，截取并添加省略号
        if (cleanMessage.length() > maxLength) {
            return cleanMessage.substring(0, maxLength) + "...";
        }
        
        return cleanMessage;
    }
    
    // 修改processSSEData方法中的通知显示逻辑
    private void processSSEData(String data) {
        try {
            if (data.equals("Connected") || data.equals("{}")) {
                return; // 忽略连接确认和空数据
            }
            JSONObject jsonObject = new JSONObject(data);
            if (jsonObject.has("type")) {
                String type = jsonObject.getString("type");
                
                if (type.equals("heartbeat")) {
                    // 心跳包，不需要处理
                    return;
                } else if (type.equals("schedule_reminder") && jsonObject.has("data")) {
                    String reminderText = jsonObject.getString("data");
                    String affair = "";
                    String scheduleId = "";
                    try {
                        // 尝试获取affair字段
                        if (jsonObject.has("affair")) {
                            affair = jsonObject.getString("affair");
                        }
                        if (jsonObject.has("schedule_id")) {
                            scheduleId = jsonObject.getString("schedule_id");
                        }
                    } catch (Exception e) {
                        e.printStackTrace();
                    }
                    long buttonTime = jsonObject.optLong("button_time", 0);
                    // 使用final变量以便在lambda表达式中使用
                    final String finalAffair = affair;
                    final String finalScheduleId = scheduleId;


                    mainHandler.post(() -> {
                        // 添加AI提醒消息
                        ChatMessage message = new ChatMessage(reminderText, "ai");
                        chatAdapter.addMessage(message);

                        // // 添加两个按钮消息：日程跟踪和已知晓
                        // if (!finalAffair.isEmpty()) {
                        //     // 添加日程跟踪按钮
                        //     ChatMessage trackButton = new ChatMessage("", "track_button");
                        //     trackButton.setTrackData(finalAffair);
                        //     chatAdapter.addMessage(trackButton);

                        //     // 添加已知晓按钮
                        //     ChatMessage acknowledgeButton = new ChatMessage("", "acknowledge_button");
                        //     acknowledgeButton.setTrackData(finalAffair);
                        //     chatAdapter.addMessage(acknowledgeButton);
                        // }

                        chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
                        
                        // 显示通知 - 使用截取的内容
                        String notificationText = getNotificationPreview(reminderText, 50);
                        showNotification("日程报告", notificationText, 1001);
                        if (!finalAffair.isEmpty()) {
                            addToButtonQueue(buttonTime, finalAffair, finalScheduleId);
                        }
                    });
                } else if (type.equals("daily_report") && jsonObject.has("data")) {
                    String reportText = jsonObject.getString("data");
                    mainHandler.post(() -> {
                        ChatMessage message = new ChatMessage(reportText, "ai");
                        chatAdapter.addMessage(message);
                        chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
                        // 日报不显示通知，按照需求
                    });
                } else if (type.equals("proactive") && jsonObject.has("data")) {
                    // 处理提醒消息
                    String messageText = jsonObject.getString("data");
                    mainHandler.post(() -> {
                        ChatMessage message = new ChatMessage(messageText, "ai");
                        chatAdapter.addMessage(message);
                        chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
                        
                        // 显示通知 - 使用截取的内容
                        String notificationText = getNotificationPreview(messageText, 50);
                        showNotification("消息", notificationText, 1001);
                    });
                } else if (type.equals("alert") && jsonObject.has("data")) {
                    // 处理提醒消息
                    String messageText = jsonObject.getString("data");
                    mainHandler.post(() -> {
                        ChatMessage message = new ChatMessage(messageText, "ai");
                        chatAdapter.addMessage(message);
                        chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
                        
                        // 显示通知 - 使用截取的内容
                        String notificationText = getNotificationPreview(messageText, 50);
                        showNotification("提示", notificationText, 1001);
                    });
                } 
                else if (jsonObject.has("data")) {
                    // 处理其他类型的消息，只要有data字段
                    String messageText = jsonObject.getString("data");
                    mainHandler.post(() -> {
                        ChatMessage message = new ChatMessage(messageText, "ai");
                        chatAdapter.addMessage(message);
                        chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
                        
                       
                        
                        // 显示通知（除了日报外的其他类型消息）
                        if (!type.equals("daily_report")) {
                            showNotification(type, messageText, 1003);
                        }
                    });
                }
            } else if (jsonObject.has("response")) {
                // 处理直接包含response字段的消息（可能是sendMessage接口的响应格式）
                String responseText = jsonObject.getString("response");
                mainHandler.post(() -> {
                    ChatMessage message = new ChatMessage(responseText, "ai");
                    chatAdapter.addMessage(message);
                    chatRecyclerView.smoothScrollToPosition(chatAdapter.getItemCount() - 1);
                    
                    // 显示通知
                    // showNotification("AI回复", responseText, 1004);
                });
            }
            
            // 在处理完消息后，更新通知服务
            if (jsonObject.has("data")) {
                String messageText = jsonObject.getString("data");
                updateNotificationService(messageText);
            } else if (jsonObject.has("response")) {
                String responseText = jsonObject.getString("response");
                updateNotificationService(responseText);
            }
            
        } catch (Exception e) {
            // 记录错误但继续监听
            e.printStackTrace();
        }
    }
    
    // 更新通知服务的方法
    private void updateNotificationService(String message) {
        if (getContext() == null) return;
        
        Intent intent = new Intent(getContext(), NotificationService.class);
        intent.putExtra("message", message);
        getContext().startService(intent);
    }
    
    // 启动定期刷新
    private void startPeriodicRefresh() {
        scheduledExecutor.scheduleWithFixedDelay(() -> {
            if (!isSSEConnected) {
                connectSSE(); // 如果SSE断开，尝试重新连接
            }
        }, REFRESH_INTERVAL, REFRESH_INTERVAL, TimeUnit.MILLISECONDS);
    }
    
    private void hideLoadingIndicator() {
        if (getActivity() != null) {
            getActivity().runOnUiThread(() -> {
                if (typingIndicatorCard != null) {
                    typingIndicatorCard.setVisibility(View.GONE);
                }
            });
        }
    }
    
    // 获取 BASE_URL 的方法
    private String getBaseUrlFromPreferences(Context context) {
        return ServerSettings.getConnectUrl(context);
    }

    private void storeLastFileCards(String rawJson) {
        Context context = getContext();
        if (context == null || rawJson == null || rawJson.trim().isEmpty()) {
            return;
        }
        SharedPreferences preferences = context.getSharedPreferences("AppSettings", Context.MODE_PRIVATE);
        preferences.edit().putString(PREF_LAST_FILE_CARDS, rawJson).apply();
    }
    
    // 错误处理方法
    private void showError(String message) {
        if (getActivity() != null) {
            getActivity().runOnUiThread(() -> {
                Toast.makeText(getContext(), message, Toast.LENGTH_SHORT).show();
                hideLoadingIndicator();
            });
        }
    }
    
    @Override
    public void onDestroy() {
        super.onDestroy();
        // 关闭SSE连接
        isSSEConnected = false;
        if (sseConnection != null) {
            sseConnection.disconnect();
        }
        if (buttonHandler != null && buttonCheckRunnable != null) {
        buttonHandler.removeCallbacks(buttonCheckRunnable);
    }
        // 关闭线程池
        executorService.shutdown();
        scheduledExecutor.shutdown();
    }
    
    // 显示通知的方法
    private void showNotification(String title, String message, int notificationId) {
        if (getContext() == null) return;
        // 确保通知渠道已创建
        com.example.ai_receiver.utils.NotificationHelper.createNotificationChannel(getContext());
        // 创建点击通知时的Intent
        Intent intent = new Intent(getContext(), MainActivity.class);
        intent.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
        PendingIntent pendingIntent = PendingIntent.getActivity(
                getContext(), 0, intent, PendingIntent.FLAG_IMMUTABLE);

        // 创建"记一笔"按钮的Intent
        Intent accountIntent = new Intent(getContext(), MainActivity.class);
        accountIntent.putExtra("fragment", "account");
        accountIntent.putExtra("action", "add_expense");
// Intent.FLAG_ACTIVITY_CLEAR_TOP：
// 如果目标活动已在任务栈中存在，则清除它上面的所有活动，并将目标活动置于栈顶。
// 例如，如果栈中活动顺序是 A → B → C → D，且启动 A 活动时带有此标志，那么 B、C、D 活动将被清除，A 活动被置于栈顶。
// Intent.FLAG_ACTIVITY_SINGLE_TOP：
// 如果目标活动已在栈顶，则不会创建新的实例，而是重用已有的实例。
// 这可以避免不必要的重复实例创建，提高性能。
        accountIntent.setFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        // 使用不同的请求码，确保PendingIntent是唯一的
        PendingIntent accountPendingIntent = PendingIntent.getActivity(
                getContext(), 1, accountIntent, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        // 构建通知
        NotificationCompat.Builder builder = new NotificationCompat.Builder(getContext(), "ai_receiver_channel")
                .setSmallIcon(R.drawable.ic_notification)
                .setContentTitle("慧知agent")
                .setContentText(message)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(message))
                .setPriority(NotificationCompat.PRIORITY_DEFAULT)
                .setContentIntent(pendingIntent)
                .setOngoing(true)  // 设置为持久通知
                .setAutoCancel(false);  // 点击后不自动取消
        
        // 添加"记一笔"按钮
        builder.addAction(R.drawable.ic_action, "记一笔", accountPendingIntent);
        
        // 显示通知
        NotificationManagerCompat notificationManager = NotificationManagerCompat.from(getContext());
        try {
            // 使用固定的通知ID，这样新消息会更新同一个通知而不是创建新通知
            notificationManager.notify(1000, builder.build());
        } catch (SecurityException e) {
            // 处理Android 13及以上版本可能的权限问题
            Toast.makeText(getContext(), "通知权限未授予，请在设置中启用通知权限", Toast.LENGTH_SHORT).show();
        }
    }

}
