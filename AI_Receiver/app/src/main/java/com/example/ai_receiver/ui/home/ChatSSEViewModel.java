package com.example.ai_receiver.ui.home;

import android.util.Log;
import androidx.lifecycle.LiveData;
import androidx.lifecycle.MutableLiveData;
import androidx.lifecycle.ViewModel;

import com.example.ai_receiver.network.ServerEndpoint;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class ChatSSEViewModel extends ViewModel {
    private static final String TAG = "ChatSSEViewModel";
    
    // 聊天SSE连接相关变量
    private volatile HttpURLConnection chatConnection;
    private final android.os.Handler main = new android.os.Handler(android.os.Looper.getMainLooper());
    private double lastTimestamp;
    private volatile boolean stopped;
    private volatile boolean started;

    public boolean hasStarted() {
        return started;
    }
    private volatile boolean isChatConnected = false;
    private ExecutorService executorService;    
    
    // 消息状态
    private final MutableLiveData<String> chatState = new MutableLiveData<>("disconnected");
    private final MutableLiveData<String> latestChatMessage = new MutableLiveData<>("");
    
    // 新增：用于传递解析后的消息数据
    public static class MessageData {
        public String content;
        public String type;
        public long bubbleId;
        public String role;
        public String rawJson;
        public String conversationId = "";
        
        public MessageData(String content, String type, long bubbleId, String role) {
            this(content, type, bubbleId, role, "");
        }

        public MessageData(String content, String type, long bubbleId, String role, String rawJson) {
            this.content = content;
            this.type = type;
            this.bubbleId = bubbleId;
            this.role = role;
            this.rawJson = rawJson;
        }
    }
    
    private final MutableLiveData<MessageData> receivedMessageData = new MutableLiveData<>();
    
    public ChatSSEViewModel() {
        executorService = Executors.newSingleThreadExecutor();
    }

    private static String normalizeServerRootUrl(String baseUrl) {
        return ServerEndpoint.serverRoot(baseUrl);
    }
    
    /**
     * 连接聊天专用SSE服务器
     */
    public synchronized void connectChatSSE(String baseUrl, String clientId) {
        if (stopped || isChatConnected) {
            return; // 已经连接，不需要重复连接
        }
        
        started = true;
        isChatConnected = true;
        executorService.execute(() -> {
            try {
                // 构建聊天SSE URL
                String sseUrl = normalizeServerRootUrl(baseUrl);
                sseUrl += "api/chat/sse?client_id=" + clientId + "&client_type=mobile";
                
                // 创建连接
                URL url = new URL(sseUrl);
                chatConnection = (HttpURLConnection) url.openConnection();
                if (stopped) return;
                chatConnection.setRequestMethod("GET");
                chatConnection.setRequestProperty("Accept", "text/event-stream");
                chatConnection.setDoInput(true);
                chatConnection.setConnectTimeout(10000);
                chatConnection.setReadTimeout(0); // 无限读取超时
                
                // 检查响应码
                int responseCode = chatConnection.getResponseCode();
                if (responseCode == HttpURLConnection.HTTP_OK) {
                    chatState.postValue("connected");
                    
                    // 读取SSE流
                    BufferedReader reader = new BufferedReader(new InputStreamReader(chatConnection.getInputStream()));
                    String line;
                    while (isChatConnected && (line = reader.readLine()) != null) {
                        if (line.startsWith("data:")) {
                            String data = line.substring(5).trim();
                            // 处理聊天SSE数据
                            processChatSSEData(data);
                            // 更新最新消息
                            latestChatMessage.postValue(data);
                        }
                    }
                    reader.close();
                    if (!stopped) chatState.postValue("error");
                } else {
                    Log.e(TAG, "聊天SSE连接失败：" + responseCode);
                    chatState.postValue("error");
                }
            } catch (Exception e) {
                Log.e(TAG, "聊天SSE连接异常：" + e.getMessage());
                chatState.postValue("error");
            } finally {
                isChatConnected = false;
                if (chatConnection != null) {
                    chatConnection.disconnect();
                }
            }
        });
    }
    
    /**
     * 处理聊天SSE数据
     */
    private void processChatSSEData(String data) {
        try {
            if (data.equals("Connected") || data.equals("{}")) {
                return; // 忽略连接确认和空数据
            }
            
            // 解析JSON数据
            JSONObject jsonObject = new JSONObject(data);
            
            // 检查是否为连接确认消息
            if (jsonObject.has("type") && "connected".equals(jsonObject.getString("type"))) {
                return;
            }
            
            // 获取bubbleId，如果没有则使用当前时间戳
            long bubbleId = jsonObject.optLong("bubbleId", System.currentTimeMillis());
            
            // 提取content、type和role字段并发布
            if (jsonObject.has("content") || "file_cards".equals(jsonObject.optString("type"))) {
                double stamp = jsonObject.optDouble("timestamp", 0);
                if (stamp > 0 && stamp <= lastTimestamp) return;
                if (stamp > 0) lastTimestamp = stamp;
                String type = jsonObject.optString("type", "message");
                String role = jsonObject.optString("role", "ai");
                String content = jsonObject.optString("content", "");
                if ("file_cards".equals(type)) {
                    int count = jsonObject.optInt("count", 0);
                    if (count <= 0 && jsonObject.has("cards")) {
                        count = jsonObject.optJSONArray("cards") != null
                                ? jsonObject.optJSONArray("cards").length()
                                : 0;
                    }
                    if (content == null || content.trim().isEmpty()) {
                        content = "已找到 " + count + " 个相关文件，请到文件页查看或下载。";
                    }
                }
                
                // 发布消息数据
                MessageData event = new MessageData(content, type, bubbleId, role, data);
                event.conversationId = jsonObject.optString("conversation_id", "");
                // LiveData.postValue coalesces consecutive SSE events in the same frame.
                main.post(() -> {
                    if (!stopped) {
                        receivedMessageData.setValue(event);
                        receivedMessageData.setValue(null);
                    }
                });
            }
            
        } catch (Exception e) {
            Log.e(TAG, "处理聊天SSE数据错误：" + e.getMessage());
        }
    }
    
    /**
     * 断开聊天SSE连接
     */
    public void disconnectChatSSE() {
        isChatConnected = false;
        if (chatConnection != null) {
            chatConnection.disconnect();
        }
        chatState.postValue("disconnected");
    }
    
    /**
     * 获取聊天连接状态
     */
    public LiveData<String> getChatState() {
        return chatState;
    }
    
    /**
     * 获取最新聊天消息（原始字符串）
     */
    public LiveData<String> getLatestChatMessage() {
        return latestChatMessage;
    }
    
    /**
     * 获取解析后的消息数据
     */
    public LiveData<MessageData> getReceivedMessageData() {
        return receivedMessageData;
    }
    
    @Override
    protected synchronized void onCleared() {
        super.onCleared();
        stopped = true;
        disconnectChatSSE();
        if (executorService != null) {
            executorService.shutdown();
        }
    }
}
